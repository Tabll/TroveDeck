import json
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from knowledgecenter import ledger
from knowledgecenter.actions import invoke
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import Account, Book

SPAN = {"start_date": "2026-10-01", "end_date": "2026-10-04", "currency": "CNY"}


def setup(call, read):
    book = read("finance_list_books")["items"][0]["id"]
    account = call(
        "finance_create_account",
        {
            "book_id": book,
            "name": "合成现金",
            "opening_date": "2026-09-01",
            "opening_balance": "1000",
        },
    ).json()["id"]

    def entry(day, kind, amount, **other):
        return call(
            "finance_create_entry",
            {
                "book_id": book,
                "account_id": account,
                "business_date": day,
                "kind": kind,
                "amount": amount,
                "category": "餐饮",
                "merchant": "合成商家",
                **other,
            },
        ).json()

    return book, account, entry


def test_posting_statistics_refunds_reversals_transfers_and_historical_balances(call, read):
    book, account, entry = setup(call, read)
    debt = call(
        "finance_create_account",
        {
            "book_id": book,
            "name": "合成信用卡",
            "kind": "liability",
            "opening_balance": "200",
            "opening_date": "2026-09-01",
        },
    ).json()["id"]
    usd = call(
        "finance_create_account",
        {"book_id": book, "name": "美元", "currency": "USD", "opening_date": "2026-09-01"},
    ).json()["id"]
    entry("2026-09-28", "income", "300")
    original = entry("2026-09-30", "expense", "60")
    entry("2026-10-01", "income", "100")
    expense = entry("2026-10-02", "expense", "100")
    entry("2026-10-02", "transfer", "50", counter_account_id=debt, fee="2", category="还款")
    entry("2026-10-03", "refund", "10", original_id=original["id"])
    entry("2026-10-03", "transfer", "10", counter_account_id=usd, target_amount="1.40")
    call(
        "finance_reverse_entry",
        {
            "transaction_id": expense["id"],
            "expected_version": 1,
            "reason": "合成冲销",
            "business_date": "2026-10-05",
        },
    )
    call(
        "finance_prepare_entry",
        {
            "book_id": book,
            "account_id": account,
            "business_date": "2026-10-02",
            "kind": "expense",
            "amount": "999",
            "currency": "CNY",
        },
    )
    result = read("finance_statistics", {**SPAN, "book_id": book})
    assert result["totals"] == {
        "income": "100.00",
        "expense": "92.00",
        "net": "8.00",
        "spending": "102.00",
        "credits": "10.00",
    }
    assert result["previous"]["net"] == "240.00"
    assert result["previous_start_date"] == "2026-09-28"
    assert result["assets"] == {
        "total": "1188.00",
        "liabilities": "150.00",
        "net_worth": "1038.00",
        "opening_net_worth": "1040.00",
        "benefits": "0.00",
    }
    assert result["record_count"] == 4 and result["active_days"] == 1
    assert result["daily_average"] == "30.67" and result["saving_rate"] == "8.0"
    assert result["daily"][-1]["net_worth"] == result["assets"]["net_worth"]
    assert result["monthly"][0]["expense"] == "92.00"
    assert sum(Decimal(r["amount"]) for r in result["composition"]["expense"]["items"]) == Decimal("102.00")
    assert next(r for r in result["categories"] if r["name"] == "手续费")["amount"] == "2.00"
    assert result["merchants"][0]["amount"] == "102.00"
    result_usd = read("finance_statistics", {**SPAN, "currency": "USD"})
    assert result_usd["assets"]["net_worth"] == "1.40" and result_usd["totals"]["income"] == "0.00"
    later = read("finance_statistics", {**SPAN, "start_date": "2026-10-04", "end_date": "2026-10-06"})
    assert later["totals"]["expense"] == "-100.00" and later["totals"]["spending"] == "0.00"
    assert later["saving_rate"] is None


def test_complete_aggregation_decimal_precision_and_small_category_tail(call, read, user):
    book, account, _ = setup(call, read)
    with transaction() as db:
        actor = Actor(user, user)
        for i in range(251):
            ledger.build_entry(
                db,
                actor,
                ledger.Entry(
                    book_id=book,
                    account_id=account,
                    business_date=date(2026, 10, 2),
                    kind="expense",
                    amount="0.01",
                    category=f"分类{i % 10}",
                ),
            )
    result = read("finance_statistics", {**SPAN, "book_id": book})
    assert result["totals"]["expense"] == "2.51" and result["record_count"] == 251
    assert len(result["categories"]) == 10 and len(result["composition"]["expense"]["items"]) == 6
    assert sum(Decimal(r["amount"]) for r in result["composition"]["expense"]["items"]) == Decimal("2.51")
    assert result["assets"]["net_worth"] == "997.49"


def test_full_refund_is_not_counted_twice_during_validation(call, read):
    book, account, entry = setup(call, read)
    original = entry("2026-10-01", "expense", "100")
    entry("2026-10-02", "refund", "100", original_id=original["id"])
    result = read("finance_statistics", SPAN)
    assert result["totals"]["expense"] == "0.00" and result["totals"]["credits"] == "100.00"
    excess = call(
        "finance_create_entry",
        {
            "book_id": book,
            "account_id": account,
            "business_date": "2026-10-03",
            "kind": "refund",
            "amount": "0.01",
            "original_id": original["id"],
        },
        ok=False,
    )
    assert excess.json()["error"]["code"] == "refund_exceeds_original"


def test_statistics_empty_leap_range_and_negative_account(call, read):
    empty = read("finance_statistics", {"start_date": "2024-02-28", "end_date": "2024-03-02"})
    assert [r["date"] for r in empty["daily"]] == ["2024-02-28", "2024-02-29", "2024-03-01"]
    assert empty["record_count"] == 0 and empty["assets"]["net_worth"] == "0.00"
    assert empty["salary"]["count"] == 0 and empty["salary"]["contributions"] == []
    assert empty["composition"]["expense"] == {"total": "0.00", "items": []}
    book = read("finance_list_books")["items"][0]["id"]
    call(
        "finance_create_account",
        {"book_id": book, "name": "透支账户", "opening_balance": "-100", "opening_date": "2024-02-29"},
    )
    result = read("finance_statistics", {"start_date": "2024-02-28", "end_date": "2024-03-02"})
    assert result["assets"]["net_worth"] == "-100.00"
    assert result["daily"][0]["net_worth"] == "0.00" and result["daily"][1]["net_worth"] == "-100.00"
    assert result["totals"]["income"] == "0.00"


def test_salary_analysis_only_confirmed_and_no_double_counted_contributions(call, read):
    book, account, _ = setup(call, read)
    benefit = call(
        "finance_create_account",
        {
            "book_id": book,
            "name": "公积金",
            "benefit_kind": "provident",
            "opening_balance": "50000",
            "opening_date": "2026-01-01",
        },
    ).json()["id"]
    config = {
        "book_id": book,
        "account_id": account,
        "base_salary": "10000",
        "tax": "300",
        "allowances": [{"name": "餐补", "amount": "500"}],
        "net_override": "9150",
        "adjustment_note": "实际差额",
        "benefits": [
            {
                "kind": "provident",
                "employee_base": "10000",
                "employer_base": "10000",
                "employee_rate": "10",
                "employer_rate": "10",
                "employee_credit_rate": "100",
                "employer_credit_rate": "100",
                "credit_account_id": benefit,
            }
        ],
    }
    payload = {"title": "合成工资", "period": "2026-09", "pay_date": "2026-10-02", "config": config}
    salary = call("finance_save_salary", payload).json()
    assert read("finance_statistics", SPAN)["salary"]["pending_count"] == 1
    salary = call(
        "finance_confirm_salary", {**payload, "salary_id": salary["id"], "expected_version": 1}
    ).json()
    result = read("finance_statistics", SPAN)
    assert result["salary"]["net_amount"] == "9150.00" and result["salary"]["adjustment"] == "-50.00"
    assert result["salary"]["credited_amount"] == "2000.00"
    assert result["salary"]["contributions"] == [
        {"kind": "provident", "employee": "1000.00", "employer": "1000.00", "credited": "2000.00"}
    ]
    assert result["totals"]["income"] == "11150.00" and result["totals"]["expense"] == "0.00"
    assert result["assets"]["benefits"] == "52000.00"
    call(
        "finance_change_salary",
        {
            "salary_id": salary["id"],
            "expected_version": salary["version"],
            "operation": "reverse",
            "reason": "合成整单冲销",
            "business_date": "2026-10-03",
        },
    )
    reversed_result = read("finance_statistics", SPAN)
    assert reversed_result["salary"]["count"] == 0 and reversed_result["salary"]["contributions"] == []
    assert reversed_result["totals"]["income"] == "0.00" and reversed_result["record_count"] == 2


def test_statistics_user_book_and_web_only_boundary(call, read, client, user):
    book, _, entry = setup(call, read)
    entry("2026-10-02", "income", "25")
    second = call("finance_create_book", {"name": "第二账本"}).json()["id"]
    call(
        "finance_create_account",
        {"book_id": second, "name": "其他现金", "opening_balance": "42", "opening_date": "2026-01-01"},
    )
    stranger = create_user("analytics-stranger", "synthetic-stranger-password")
    with transaction() as db:
        foreign = db.scalar(select(Book).where(Book.owner_id == stranger))
        foreign_id = foreign.id
        ledger.create_account(
            db,
            Actor(stranger, stranger),
            ledger.AccountCreate(
                book_id=foreign_id, name="无权账户", opening_balance="9999999", opening_date=date(2026, 1, 1)
            ),
        )
    assert read("finance_statistics", SPAN)["assets"]["net_worth"] == "1067.00"
    assert read("finance_statistics", {**SPAN, "book_id": book})["assets"]["net_worth"] == "1025.00"
    denied = client.get(
        "/api/v1/query/finance_statistics", params={"params": json.dumps({**SPAN, "book_id": foreign_id})}
    )
    assert denied.status_code == 404
    with transaction() as db, pytest.raises(Problem) as denied_ai:
        invoke(
            db,
            Actor(user, "synthetic-ai", kind="ai", scopes={"finance:read": ["*"]}),
            "finance_statistics",
            SPAN,
        )
    assert denied_ai.value.status == 403
    assert client.post("/api/v1/query/finance_statistics", json=SPAN).json() == read(
        "finance_statistics", SPAN
    )
    client.cookies.clear()
    assert (
        client.get("/api/v1/query/finance_statistics", params={"params": json.dumps(SPAN)}).status_code == 401
    )


@pytest.mark.parametrize(
    "update",
    [
        {"end_date": "2026-10-01"},
        {"end_date": "2026-09-01"},
        {"end_date": "2028-01-01"},
        {"start_date": "0001-01-01"},
        {"currency": "BAD"},
        {"start_date": "2026-02-30"},
        {"limit": 20},
    ],
)
def test_statistics_reject_invalid_ranges_and_pagination(client, user, update):
    result = client.get("/api/v1/query/finance_statistics", params={"params": json.dumps(SPAN | update)})
    assert result.status_code == 422


def test_repeatable_read_dashboard_snapshot_does_not_mix_concurrent_writes(call, read):
    book, account, _ = setup(call, read)
    with transaction(repeatable_read=True) as snapshot:
        assert snapshot.scalar(text("SHOW transaction_isolation")) == "repeatable read"
        assert snapshot.scalar(select(Account.name).where(Account.id == account)) == "合成现金"
        with transaction() as writer:
            writer.get(Account, account).name = "并发改名"
        assert snapshot.scalar(select(Account.name).where(Account.id == account)) == "合成现金"
    with transaction() as current:
        assert current.scalar(text("SHOW transaction_isolation")) == "read committed"
        assert current.scalar(select(Account.name).where(Account.id == account)) == "并发改名"
