"""Initialize a dedicated, synthetic calendar and payroll preview. Never targets the existing preview DB."""

import os
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.update(
    {
        "KB_DATABASE_URL": "postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/kc_payroll_preview_20261013",
        "KB_ENVIRONMENT": "development",
        "KB_PUBLIC_BASE_URL": "http://127.0.0.1:18045",
        "KB_DATA_ROOT": ".local/payroll-preview",
        "KB_SOURCE_ROOT": ".local/payroll-preview/source",
        "KB_VAULT_MACHINE_KEY_FILE": ".local/payroll-preview/vault-machine.json",
        "KB_SCHEDULER_ENABLED": "true",
    }
)


def initialize():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select

    from knowledgecenter.actions import invoke
    from knowledgecenter.app import app  # noqa: F401 -- Register actions.
    from knowledgecenter.cli import create_user
    from knowledgecenter.common import Actor
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import Book, TodoList, User, now
    from knowledgecenter.scheduling import run_due

    assert engine().url.database == "kc_payroll_preview_20261013" and engine().url.port == 15440
    command.upgrade(Config("alembic.ini"), "head")
    with transaction() as db:
        if db.scalar(select(User.id).limit(1)):
            return
    user = create_user("calendar-preview", "synthetic-calendar-password")
    actor = Actor(user, "user:" + user)
    local = now().astimezone(ZoneInfo("Asia/Shanghai"))
    month = local.strftime("%Y-%m")
    sequence = 0
    with transaction() as db:

        def action(name, payload):
            nonlocal sequence
            sequence += 1
            return invoke(db, actor, name, payload, "calendar-preview-" + str(sequence))

        book = db.scalar(select(Book).where(Book.owner_id == user))
        book.name = "日历验收 · 合成账本"
        todo_list = db.scalar(select(TodoList).where(TodoList.owner_id == user))
        todo_list.name = "日常安排 · 合成数据"

        def account(name, opening="0", benefit_kind=None):
            return action(
                "finance_create_account",
                {
                    "book_id": book.id,
                    "name": name,
                    "opening_date": month + "-01",
                    "opening_balance": opening,
                    "benefit_kind": benefit_kind,
                },
            )["id"]

        source = account("工资卡 · 合成", "20000.00")
        targets = {
            kind: account(label + " · 合成", amount, kind)
            for kind, label, amount in (
                ("provident", "公积金", "56000.00"),
                ("pension", "养老个人账户", "24000.00"),
                ("medical", "医保个人账户", "3200.00"),
            )
        }
        salary = {
            "book_id": book.id,
            "account_id": source,
            "base_salary": "18000.00",
            "allowances": [
                {"name": "餐饮补贴", "amount": "600.00"},
                {"name": "交通补贴", "amount": "300.00"},
            ],
            "deductions": [],
            "tax": "850.00",
            "benefits": [
                {
                    "kind": kind,
                    "employee_base": "12000.00",
                    "employer_base": "12000.00",
                    "employee_rate": employee,
                    "employer_rate": employer,
                    "employee_credit_rate": "100",
                    "employer_credit_rate": "100" if kind == "provident" else "0",
                    "credit_account_id": targets[kind],
                }
                for kind, employee, employer in (
                    ("provident", "12", "12"),
                    ("pension", "8", "16"),
                    ("medical", "2", "8"),
                )
            ],
        }
        action(
            "calendar_save_schedule",
            {
                "definition": {
                    "title": "公司月薪 · 合成",
                    "start_at": month + "-15T09:00:00",
                    "repeat": "monthly",
                    "action_kind": "salary",
                    "salary": salary,
                    "salary_advance_days": 7,
                    "color": "sage",
                }
            },
        )
        previous_month = (local.date().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        previous = action(
            "finance_save_salary",
            {
                "title": "公司月薪 · 合成",
                "period": previous_month,
                "pay_date": month + "-01",
                "config": salary,
            },
        )
        action(
            "finance_confirm_salary",
            {
                "salary_id": previous["id"],
                "expected_version": previous["version"],
                "title": previous["title"],
                "period": previous["period"],
                "pay_date": previous["pay_date"],
                "config": salary,
            },
        )
        for day, title, color, repeat in [
            (3, "城市漫步", "sage", "none"),
            (6, "整理秋季书单", "blue", "none"),
            (13, "留给阅读的一小时", "sage", "weekly"),
            (15, "设计灵感整理", "blue", "none"),
            (18, "周末山间徒步", "sage", "none"),
            (23, "月度复盘", "rose", "none"),
            (26, "朋友小聚", "amber", "none"),
        ]:
            action(
                "calendar_save_schedule",
                {
                    "definition": {
                        "title": title,
                        "description": "仅用于日历界面验收的合成安排。",
                        "start_at": f"{month}-{day:02d}T15:00:00",
                        "repeat": repeat,
                        "color": color,
                        "location": "个人时间",
                    }
                },
            )
        action(
            "calendar_save_schedule",
            {
                "definition": {
                    "title": "每月房租",
                    "start_at": month + "-20T09:00:00",
                    "repeat": "monthly",
                    "action_kind": "entry",
                    "color": "amber",
                    "entry": {
                        "book_id": book.id,
                        "account_id": source,
                        "amount": "2800.00",
                        "category": "居家",
                    },
                }
            },
        )
        action(
            "calendar_save_schedule",
            {
                "definition": {
                    "title": "每周整理收集箱",
                    "start_at": month + "-16T18:00:00",
                    "repeat": "weekly",
                    "action_kind": "todo",
                    "list_id": todo_list.id,
                    "color": "blue",
                }
            },
        )
        for day, title in [
            (8, "整理知识库笔记"),
            (13, "确认本月学习计划"),
            (14, "准备阅读清单"),
            (21, "检查家庭预算"),
        ]:
            action(
                "todo_create_item",
                {"list_id": todo_list.id, "title": title, "due_date": f"{month}-{day:02d}"},
            )
        for day, title, amount in [
            (5, "秋日咖啡", "28.00"),
            (12, "买一本新书", "58.00"),
            (13, "午后咖啡", "32.00"),
        ]:
            action(
                "finance_create_entry",
                {
                    "book_id": book.id,
                    "account_id": source,
                    "kind": "expense",
                    "amount": amount,
                    "business_date": f"{month}-{day:02d}",
                    "merchant": title,
                    "category": "生活",
                },
            )
        # A one-off actual lifecycle probe is due shortly after server startup.
        probe = (local + timedelta(seconds=45)).replace(tzinfo=None, microsecond=0)
        action(
            "calendar_save_schedule",
            {
                "definition": {
                    "title": "定时引擎验收 · 合成待办",
                    "start_at": probe.isoformat(),
                    "action_kind": "todo",
                    "list_id": todo_list.id,
                    "color": "blue",
                }
            },
        )
    run_due(now())
    print("Synthetic calendar preview initialized; lifecycle probe scheduled.")


if __name__ == "__main__":
    initialize()
    import uvicorn

    Path(".local/qa").mkdir(parents=True, exist_ok=True)
    Path(".local/qa/payroll-preview.pid").write_text(str(os.getpid()))
    uvicorn.run("knowledgecenter.app:app", host="127.0.0.1", port=18045, access_log=False)
