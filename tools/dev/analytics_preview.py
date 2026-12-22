"""Dedicated synthetic ledger statistics preview; never uses an existing preview or production DB."""

import os
from calendar import monthrange
from decimal import Decimal
from pathlib import Path
from random import Random

os.environ.update(
    {
        "KB_DATABASE_URL": "postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/kc_analytics_preview_20261013",
        "KB_ENVIRONMENT": "development",
        "KB_PUBLIC_BASE_URL": "http://127.0.0.1:18047",
        "KB_DATA_ROOT": ".local/analytics-preview",
        "KB_SOURCE_ROOT": ".local/analytics-preview/source",
        "KB_VAULT_MACHINE_KEY_FILE": ".local/analytics-preview/vault-machine.json",
        "KB_SCHEDULER_ENABLED": "false",
    }
)


def initialize():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select

    from knowledgecenter.actions import invoke
    from knowledgecenter.app import app  # noqa: F401 -- Register the web actions.
    from knowledgecenter.cli import create_user
    from knowledgecenter.common import Actor
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import Account, Book, User

    assert engine().url.database == "kc_analytics_preview_20261013" and engine().url.port == 15440
    Path(os.environ["KB_SOURCE_ROOT"]).mkdir(parents=True, exist_ok=True)
    command.upgrade(Config("alembic.ini"), "head")
    with transaction() as db:
        user_id = db.scalar(select(User.id).where(User.username == "analytics-preview"))
        if user_id and db.scalar(select(Account.id).limit(1)):
            return
    user_id = user_id or create_user("analytics-preview", "synthetic-analytics-password")
    random = Random(20261013)
    with transaction() as db:
        user = db.get(User, user_id)
        user.display_name, user.avatar_icon = "林间 · 合成演示", "leaf"
        book = db.scalar(select(Book).where(Book.owner_id == user_id))
        book.name = "生活账本 · 合成演示"
        actor, sequence = Actor(user_id, "user:" + user_id), 0

        def action(name, payload):
            nonlocal sequence
            sequence += 1
            return invoke(db, actor, name, payload, f"analytics-preview-{sequence}")

        def account(name, balance, **extra):
            return action(
                "finance_create_account",
                {
                    "book_id": book.id,
                    "name": name,
                    "opening_balance": balance,
                    "opening_date": "2026-01-01",
                    **extra,
                },
            )["id"]

        cash = account("日常生活 · 工资卡", "26800")
        savings = account("未来计划 · 储蓄账户", "56000")
        credit = account("信用卡", "1860", kind="liability")
        account("旅行备用 · 美元账户", "1200", currency="USD")
        benefits = {
            kind: account(name, amount, benefit_kind=kind)
            for kind, name, amount in (
                ("provident", "公积金个人账户", "46500"),
                ("pension", "养老个人账户", "21000"),
                ("medical", "医保个人账户", "3560"),
            )
        }
        config = {
            "book_id": book.id,
            "account_id": cash,
            "base_salary": "18500",
            "tax": "780",
            "allowances": [{"name": "餐饮补贴", "amount": "600"}, {"name": "交通补贴", "amount": "300"}],
            "benefits": [
                {
                    "kind": kind,
                    "employee_base": "14000",
                    "employer_base": "14000",
                    "employee_rate": employee,
                    "employer_rate": employer,
                    "employee_credit_rate": "100",
                    "employer_credit_rate": "100" if kind == "provident" else "0",
                    "credit_account_id": benefits[kind],
                }
                for kind, employee, employer in [
                    ("provident", "12", "12"),
                    ("pension", "8", "16"),
                    ("medical", "2", "8"),
                ]
            ],
        }

        def entry(day, kind, amount, **extra):
            return action(
                "finance_create_entry",
                {
                    "book_id": book.id,
                    "account_id": cash,
                    "business_date": str(day),
                    "kind": kind,
                    "amount": str(amount),
                    **extra,
                },
            )

        shops = [
            ("餐饮", "街角食堂", 20, 85),
            ("交通", "城市交通", 6, 42),
            ("购物", "日常好物", 90, 460),
            ("健康", "运动与健康", 60, 180),
            ("学习", "纸间书店", 35, 130),
            ("娱乐", "周末计划", 60, 260),
        ]
        refund_source = None
        for month in range(1, 11):
            period = f"2026-{month:02d}"
            payload = {
                "title": "月度工资 · 合成",
                "period": period,
                "pay_date": f"{period}-08",
                "config": config,
            }
            salary = action("finance_save_salary", payload)
            action(
                "finance_confirm_salary",
                {**payload, "salary_id": salary["id"], "expected_version": salary["version"]},
            )
            entry(f"{period}-01", "expense", "2800", category="居家", merchant="温暖的家")
            entry(
                f"{period}-09", "transfer", "4000", counter_account_id=savings, fee="2", merchant="账户划转"
            )
            entry(f"{period}-10", "transfer", "500", counter_account_id=credit)
            for day in range(1, (13 if month == 10 else monthrange(2026, month)[1]) + 1):
                for _ in range(1 + (day % 3 == 0)):
                    category, merchant, lower, upper = random.choice(shops)
                    amount = Decimal(random.randrange(lower * 100, upper * 100)) / 100
                    row = entry(
                        f"{period}-{day:02d}", "expense", amount, category=category, merchant=merchant
                    )
                    if month == 8 and day == 29:
                        refund_source = row
                if day == 26:
                    entry(f"{period}-26", "income", "1800", category="自由职业", merchant="设计项目 · 合成")
            if month == 9 and refund_source:
                entry(
                    "2026-09-03",
                    "refund",
                    refund_source["amount"],
                    original_id=refund_source["id"],
                    merchant="售后退款",
                )
        action(
            "finance_save_salary",
            {
                "title": "项目奖金 · 待核对",
                "period": "2026-09",
                "pay_date": "2026-09-28",
                "config": {"book_id": book.id, "account_id": cash, "base_salary": "2000"},
            },
        )
        action("finance_create_book", {"name": "空白账本 · 边界验收"})
    print("Dedicated synthetic statistics preview initialized.")


if __name__ == "__main__":
    initialize()
    import uvicorn

    Path(".local/qa/analytics").mkdir(parents=True, exist_ok=True)
    Path(".local/qa/analytics/preview.pid").write_text(str(os.getpid()))
    uvicorn.run("knowledgecenter.app:app", host="127.0.0.1", port=18047, access_log=False)
