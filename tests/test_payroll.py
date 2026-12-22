from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from knowledgecenter import ledger, payroll, scheduling
from knowledgecenter.actions import invoke
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import Account, Book, LedgerTransaction, Salary, SalaryContribution


def setup_salary(call, read):
    book = read("finance_list_books")["items"][0]["id"]
    accounts = {}
    for kind, balance in ((None, "10000"), ("provident", "50000"), ("pension", "20000"), ("medical", "2000")):
        accounts[kind] = call(
            "finance_create_account",
            {
                "book_id": book,
                "name": kind or "合成工资卡",
                "benefit_kind": kind,
                "opening_balance": balance,
                "opening_date": "2026-01-01",
            },
        ).json()["id"]
    config = {
        "book_id": book,
        "account_id": accounts[None],
        "base_salary": "10000.00",
        "allowances": [{"name": "餐补", "amount": "500"}, {"name": "交通补贴", "amount": "200"}],
        "deductions": [{"name": "请假扣款", "amount": "100"}],
        "tax": "300",
        "benefits": [
            {
                "kind": kind,
                "employee_base": "10000",
                "employer_base": "10000",
                "employee_rate": personal,
                "employer_rate": employer,
                "employee_credit_rate": "100",
                "employer_credit_rate": credit,
                "credit_account_id": accounts[kind],
            }
            for kind, personal, employer, credit in (
                ("provident", "10", "10", "100"),
                ("pension", "8", "16", "0"),
                ("medical", "2", "8", "25"),
            )
        ],
    }
    return {"title": "合成工资", "period": "2026-09", "pay_date": "2026-10-15", "config": config}, accounts


def balances(read):
    return {x["id"]: x["balance"] for x in read("finance_list_accounts")["items"]}


def confirm_payload(salary, config=None):
    return {key: salary[key] for key in ("title", "period", "pay_date")} | {
        "salary_id": salary["id"],
        "expected_version": salary["version"],
        "config": config or salary["config"],
    }


def test_prefill_confirm_single_allocation_existing_balances_and_whole_reversal(call, read):
    payload, accounts = setup_salary(call, read)
    initial = balances(read)
    salary = call("finance_save_salary", payload, key="draft").json()
    assert call("finance_save_salary", payload, key="draft").json() == salary
    assert salary["state"] == "pending" and salary["transactions"] == []
    assert salary["totals"]["calculated_net"] == "8300.00"
    assert balances(read) == initial
    span = {"book_id": payload["config"]["book_id"], "start_date": "2026-10-01", "end_date": "2026-11-01"}
    assert read("finance_contributions", span)["totals"] == []
    actual = {**payload["config"], "net_override": "8200.00", "adjustment_note": "核对工资条差额"}
    request = confirm_payload(salary, actual)
    confirmed = call("finance_confirm_salary", request, key="confirm").json()
    assert call("finance_confirm_salary", request, key="confirm").json() == confirmed
    assert call("finance_confirm_salary", request, ok=False).status_code == 409
    assert confirmed["state"] == "confirmed" and confirmed["totals"]["adjustment"] == "-100.00"
    assert len(confirmed["transactions"]) == 1
    account_balances = balances(read)
    assert account_balances == {
        accounts[None]: "18200.00",
        accounts["provident"]: "52000.00",
        accounts["pension"]: "20800.00",
        accounts["medical"]: "2400.00",
    }
    totals = read("finance_contributions", span)["totals"]
    assert sum(Decimal(x["employee_amount"]) for x in totals) == Decimal("2000.00")
    assert sum(Decimal(x["employer_amount"]) for x in totals) == Decimal("3400.00")
    summary = read("finance_summarize", span)["totals"][0]
    assert summary["income"] == "11400.00" and summary["expense"] == "0.00"
    tx = confirmed["transactions"][0]
    detail = read("finance_get_transaction", {"transaction_id": tx["id"]})
    assert detail["salary_id"] == salary["id"]
    assert len(detail["postings"]) == 5
    assert sum(Decimal(p["amount"]) for p in detail["postings"]) == 0
    assert (
        call(
            "finance_reverse_entry",
            {
                "transaction_id": tx["id"],
                "expected_version": tx["version"],
                "reason": "单独冲销被拒绝",
                "business_date": "2026-10-16",
            },
            ok=False,
        ).json()["error"]["code"]
        == "salary_batch"
    )
    assert (
        call(
            "finance_save_salary", {**request, "expected_version": confirmed["version"]}, ok=False
        ).status_code
        == 409
    )
    reversed_salary = call(
        "finance_change_salary",
        {
            "salary_id": salary["id"],
            "expected_version": confirmed["version"],
            "operation": "reverse",
            "reason": "核对后整单重记",
            "business_date": "2026-10-16",
        },
    ).json()
    assert reversed_salary["state"] == "reversed" and len(reversed_salary["transactions"]) == 2
    assert balances(read) == initial
    assert read("finance_contributions", span)["totals"] == []


def test_salary_confirmation_rolls_back_all_postings_and_is_retryable(call, read, monkeypatch):
    payload, _ = setup_salary(call, read)
    salary = call("finance_save_salary", payload).json()
    initial = balances(read)
    original = ledger.make_postings

    def partial_failure(db, row, lines):
        original(db, row, lines)
        db.flush()
        raise Problem("synthetic_failure", "合成失败")

    monkeypatch.setattr(ledger, "make_postings", partial_failure)
    request = confirm_payload(salary)
    assert call("finance_confirm_salary", request, key="atomic", ok=False).status_code == 400
    assert balances(read) == initial
    current = read("finance_get_salary", {"salary_id": salary["id"]})
    assert current["state"] == "pending" and current["version"] == salary["version"]
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(SalaryContribution)) == 0
    monkeypatch.setattr(ledger, "make_postings", original)
    assert call("finance_confirm_salary", request, key="atomic").json()["state"] == "confirmed"


def test_parallel_confirmation_posts_once(call, read, user):
    payload, _ = setup_salary(call, read)
    salary = call("finance_save_salary", payload).json()
    request = confirm_payload(salary)

    def confirm(_):
        try:
            with transaction() as db:
                invoke(db, Actor(user, user), "finance_confirm_salary", request, str(uuid4()))
            return "ok"
        except Problem as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(confirm, range(4)))
    assert results.count("ok") == 1 and results.count("version_conflict") == 3
    with transaction() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(LedgerTransaction)
                .where(LedgerTransaction.salary_id == salary["id"])
            )
            == 1
        )


@pytest.mark.parametrize("rate", ["NaN", "Infinity", "-1", "100.1", "0.0000001", "junk"])
def test_reject_invalid_rates(rate):
    with pytest.raises(Problem):
        payroll.rate(rate)


def test_salary_money_rounding_actual_amount_overrides_and_validation():
    b = payroll.BenefitConfig(
        kind="medical",
        employee_base="100.05",
        employer_base="200.05",
        employee_rate="10",
        employer_rate="10",
        employee_credit_rate="50",
    )
    values = payroll.benefit_amounts(b, "CNY")
    assert values["employee_amount"] == Decimal("10.01")
    assert values["employer_amount"] == Decimal("20.01")
    assert values["employee_credit"] == Decimal("5.01")
    b.employee_amount_override = "10.03"
    assert payroll.benefit_amounts(b, "CNY")["employee_credit"] == Decimal("5.02")
    c = payroll.SalaryConfig(book_id="book", account_id="cash", base_salary="100", net_override="90")
    with pytest.raises(Problem, match="差额说明"):
        payroll.calculate(c)
    c.adjustment_note = "少发"
    assert payroll.calculate(c)["adjustment"] == "-10.00"
    c.tax = "101"
    with pytest.raises(Problem, match="不能超过"):
        payroll.calculate(c)
    c.tax, c.base_salary = "0", "NaN"
    with pytest.raises(Problem):
        payroll.calculate(c)


def test_cancel_version_validation_cross_book_and_no_machine_confirmation(call, read, user):
    payload, accounts = setup_salary(call, read)
    salary = call("finance_save_salary", payload).json()
    initial = balances(read)
    bad = {**payload, "config": {**payload["config"], "account_id": accounts["provident"]}}
    assert call("finance_save_salary", bad, ok=False).json()["error"]["code"] == "invalid_salary_account"
    foreign = create_user("foreign", "synthetic-other-password")
    with transaction() as db:
        for actor in (
            Actor(foreign, foreign),
            Actor(user, "client:test", kind="ai", scopes={"finance:write": ["*"]}),
        ):
            with pytest.raises(Problem):
                invoke(db, actor, "finance_confirm_salary", confirm_payload(salary), str(uuid4()))
    with transaction() as db:
        db.get(Account, accounts["medical"]).book_id = db.scalar(
            select(Book.id).where(Book.owner_id == foreign)
        )
    assert call("finance_confirm_salary", confirm_payload(salary), ok=False).status_code == 400
    with transaction() as db:
        db.get(Account, accounts["medical"]).book_id = payload["config"]["book_id"]
    result = call(
        "finance_change_salary",
        {
            "salary_id": salary["id"],
            "expected_version": salary["version"],
            "operation": "cancel",
            "reason": "本月不发薪",
        },
    ).json()
    assert result["state"] == "canceled" and balances(read) == initial
    assert (
        call(
            "finance_confirm_salary",
            {**confirm_payload(salary), "expected_version": result["version"]},
            ok=False,
        ).status_code
        == 409
    )


def test_schedule_prefills_early_never_confirms_and_calendar_does_not_duplicate(call, read, monkeypatch):
    monkeypatch.setattr(scheduling, "now", lambda: datetime(2026, 10, 1, tzinfo=UTC))
    payload, _ = setup_salary(call, read)
    initial = balances(read)
    definition = {
        "title": "合成工资计划",
        "start_at": "2026-10-15T09:00:00",
        "timezone": "Asia/Shanghai",
        "repeat": "monthly",
        "action_kind": "salary",
        "salary": payload["config"],
        "salary_advance_days": 7,
    }
    plan = call("calendar_save_schedule", {"definition": definition}).json()
    span = {"start_date": "2026-10-01", "end_date": "2026-11-01", "sources": ["salary", "finance"]}
    assert len([e for e in read("calendar_events", span)["items"] if e["source"] == "salary"]) == 1
    assert scheduling.run_due(datetime(2026, 10, 8, 0, 59, 59, tzinfo=UTC)) == 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert (
            sum(pool.map(lambda _: scheduling.run_due(datetime(2026, 10, 8, 1, tzinfo=UTC)), range(4))) == 1
        )
    assert scheduling.run_due(datetime(2026, 10, 16, tzinfo=UTC)) == 0
    assert balances(read) == initial
    salary = read("finance_list_salaries")["items"][0]
    assert (
        salary["period"] == "2026-09" and salary["pay_date"] == "2026-10-15" and salary["state"] == "pending"
    )
    events = [e for e in read("calendar_events", span)["items"] if e["source"] == "salary"]
    assert len(events) == 1 and events[0]["salary_id"] == salary["id"] and events[0]["state"] == "pending"
    d = read("calendar_get_schedule", {"schedule_id": plan["id"]})
    assert d["runs"][0]["result"]["salary_id"] == salary["id"]
    changed = {**definition, "salary": {**payload["config"], "base_salary": "20000"}}
    call(
        "calendar_save_schedule",
        {"schedule_id": plan["id"], "expected_version": d["version"], "definition": changed},
    )
    salary = read("finance_get_salary", {"salary_id": salary["id"]})
    assert salary["config"]["base_salary"] == "10000.00"
    call("finance_confirm_salary", confirm_payload(salary))
    events = [
        e for e in read("calendar_events", span)["items"] if e.get("salary_id") or e["source"] == "salary"
    ]
    assert len(events) == 1 and events[0]["state"] == "confirmed"
    # Ordinary opening entries stay in the finance calendar; the salary allocation is not duplicated there.
    assert not any(e["source"] == "finance" for e in read("calendar_events", span)["items"])


def test_prefill_failure_pauses_and_retries_snapshot_once(call, read, monkeypatch):
    monkeypatch.setattr(scheduling, "now", lambda: datetime(2026, 10, 1, tzinfo=UTC))
    payload, accounts = setup_salary(call, read)
    d = {
        "title": "合成工资计划",
        "start_at": "2026-10-15T09:00:00",
        "repeat": "monthly",
        "action_kind": "salary",
        "salary": payload["config"],
    }
    plan = call("calendar_save_schedule", {"definition": d}).json()
    with transaction() as db:
        db.get(Account, accounts[None]).archived = True
    assert scheduling.run_due(datetime(2026, 10, 9, tzinfo=UTC)) == 1
    detail = read("calendar_get_schedule", {"schedule_id": plan["id"]})
    assert detail["paused"] and detail["runs"][0]["state"] == "failed"
    assert read("finance_list_salaries")["total"] == 0
    with transaction() as db:
        db.get(Account, accounts[None]).archived = False
    run = detail["runs"][0]
    request = {"run_id": run["id"], "expected_version": run["version"], "operation": "retry"}
    result = call("calendar_change_run", request, key="retry").json()
    assert result["state"] == "success"
    assert call("calendar_change_run", request, key="retry").json() == result
    assert read("calendar_get_schedule", {"schedule_id": plan["id"]})["paused"]
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(Salary)) == 1


def test_zero_salary_and_currency_precision(call, read):
    payload, accounts = setup_salary(call, read)
    payload["config"] = {
        "book_id": payload["config"]["book_id"],
        "account_id": accounts[None],
        "base_salary": "0",
    }
    salary = call("finance_save_salary", payload).json()
    confirmed = call("finance_confirm_salary", confirm_payload(salary)).json()
    assert confirmed["state"] == "confirmed" and confirmed["transactions"] == []
    bad = {**payload, "config": {**payload["config"], "base_salary": "10.001"}}
    assert call("finance_save_salary", bad, ok=False).json()["error"]["code"] == "amount_precision"


def test_salary_preview_accepts_long_json_without_writing_and_requires_csrf(call, read, client):
    payload, _ = setup_salary(call, read)
    config = {**payload["config"], "note": "工资说明" * 1000}
    response = client.post("/api/v1/query/finance_preview_salary", json=config)
    assert response.status_code == 200 and response.json()["net_amount"] == "8300.00"
    assert read("finance_list_salaries")["total"] == 0
    response = client.post("/api/v1/query/finance_save_salary", json=payload)
    assert response.status_code == 404
    response = client.post(
        "/api/v1/query/finance_preview_salary", json=config, headers={"X-CSRF-Token": "incorrect"}
    )
    assert response.status_code == 403
