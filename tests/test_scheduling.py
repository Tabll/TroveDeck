from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from knowledgecenter import scheduling
from knowledgecenter.actions import invoke
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import Account, Book, ScheduleRun, Todo
from knowledgecenter.recurrence import occurrences
from knowledgecenter.scheduling import Definition, run_due


@pytest.fixture(autouse=True)
def stable_schedule_clock(monkeypatch):
    monkeypatch.setattr(scheduling, "now", lambda: datetime(2026, 10, 13, tzinfo=UTC))


def definition(**updates):
    return {"title": "合成计划", "start_at": "2026-10-13T09:00:00", "timezone": "Asia/Shanghai", **updates}


def funds(call, read):
    book = read("finance_list_books")["items"][0]["id"]
    source = call(
        "finance_create_account",
        {"book_id": book, "name": "合成工资卡", "opening_date": "2026-01-01", "opening_balance": "10000.00"},
    ).json()["id"]
    target = call(
        "finance_create_account", {"book_id": book, "name": "合成个人账户", "opening_date": "2026-01-01"}
    ).json()["id"]
    return {"book_id": book, "account_id": source, "currency": "CNY"}, target


def detail(read, row):
    return read("calendar_get_schedule", {"schedule_id": row["id"]})


def test_recurrence_month_anchor_leap_year_and_dst():
    d = Definition(**definition(start_at="2028-01-31T09:00:00", repeat="monthly"))
    dates = occurrences(d, datetime(2028, 1, 1, tzinfo=UTC), datetime(2028, 5, 1, tzinfo=UTC))
    assert [v.day for v in dates] == [31, 29, 31, 30]
    d = Definition(**definition(start_at="2026-03-07T02:30:00", repeat="daily", timezone="America/New_York"))
    values = occurrences(d, datetime(2026, 3, 7, tzinfo=UTC), datetime(2026, 3, 10, tzinfo=UTC))
    assert [v.hour for v in values] == [7, 7, 6]  # gap moves to 03:30 once, then back to 02:30
    d = Definition(
        **definition(
            start_at="2026-11-01T01:30:00",
            repeat="daily",
            timezone="America/New_York",
            until_date="2026-11-01",
        )
    )
    assert occurrences(d, datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 3, tzinfo=UTC)) == [
        datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    ]


def test_parallel_ticks_create_only_one_todo_per_occurrence(call, read):
    todo_list = read("todo_list_lists")["items"][0]["id"]
    row = call(
        "calendar_save_schedule",
        {
            "definition": definition(
                action_kind="todo", list_id=todo_list, repeat="daily", until_date="2026-10-15"
            )
        },
    ).json()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: run_due(datetime(2026, 10, 16, tzinfo=UTC)), range(4)))
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(ScheduleRun)) == 3
        assert db.scalar(select(func.count()).select_from(Todo)) == 3
    assert detail(read, row)["next_run_at"] is None


def test_latest_policy_records_skipped_occurrences(call, read):
    todo_list = read("todo_list_lists")["items"][0]["id"]
    row = call(
        "calendar_save_schedule",
        {
            "definition": definition(
                action_kind="todo", list_id=todo_list, repeat="daily", missed_policy="latest"
            )
        },
    ).json()
    run_due(datetime(2026, 10, 15, 2, tzinfo=UTC))
    assert [r["state"] for r in detail(read, row)["runs"]] == ["success", "skipped", "skipped"]


def test_permissions_foreign_ids_and_ai_management_rejected(call, read, user):
    entry, target = funds(call, read)
    other = create_user("other", "synthetic-other-password")
    with transaction() as db:
        db.get(Account, target).book_id = db.scalar(select(Book.id).where(Book.owner_id == other))
    payload = definition(
        action_kind="entry", entry={**entry, "amount": "10", "kind": "transfer", "counter_account_id": target}
    )
    assert call("calendar_save_schedule", {"definition": payload}, ok=False).status_code == 400
    row = call("calendar_save_schedule", {"definition": definition()}).json()
    with transaction() as db:
        with pytest.raises(Problem):
            invoke(db, Actor(other, other), "calendar_get_schedule", {"schedule_id": row["id"]})
        with pytest.raises(Problem):
            invoke(
                db,
                Actor(user, "client:test", kind="ai", scopes={"calendar:write": ["*"]}),
                "calendar_save_schedule",
                {"definition": definition()},
                "test",
            )


def test_calendar_sources_forecast_actual_no_duplicate_and_date_only(call, read):
    entry, _ = funds(call, read)
    row = call(
        "calendar_save_schedule",
        {"definition": definition(action_kind="entry", entry={**entry, "amount": "10.50"})},
    ).json()
    query = {"start_date": "2026-10-01", "end_date": "2026-11-01"}
    before = read("calendar_events", query)["items"]
    assert len(before) == 1 and before[0]["state"] == "planned"
    run_due(datetime(2026, 10, 13, 1, tzinfo=UTC))
    after = read("calendar_events", query)["items"]
    assert len(after) == 1 and after[0]["source"] == "finance"
    todo_list = read("todo_list_lists")["items"][0]["id"]
    call("todo_create_item", {"list_id": todo_list, "title": "日期型", "due_date": "2026-10-13"})
    events = read("calendar_events", {**query, "timezone": "America/Los_Angeles", "sources": ["todo"]})[
        "items"
    ]
    assert events[0]["day"] == "2026-10-13" and events[0]["start_at"] is None
    call(
        "calendar_set_state",
        {"schedule_id": row["id"], "expected_version": detail(read, row)["version"], "state": "archived"},
    )
    assert read("calendar_list_schedules")["items"] == []
    assert len(read("calendar_events", query)["items"]) == 2  # Actual records remain.


def test_execution_revalidates_archived_accounts_and_skipping_is_versioned(call, read):
    entry, target = funds(call, read)
    row = call(
        "calendar_save_schedule",
        {"definition": definition(action_kind="entry", entry={**entry, "amount": "9.99"})},
    ).json()
    with transaction() as db:
        db.get(Account, entry["account_id"]).archived = True
    run_due(datetime(2026, 10, 13, 2, tzinfo=UTC))
    result = detail(read, row)
    assert result["paused"]
    run = result["runs"][0]
    assert run["state"] == "failed" and "账户不可用" in run["error"]
    payload = {"run_id": run["id"], "expected_version": run["version"], "operation": "skip"}
    assert call("calendar_change_run", payload).json()["state"] == "skipped"
    assert call("calendar_change_run", payload, ok=False).status_code == 409


def test_all_day_events_keep_civil_date_across_timezone_range_edges(call, read):
    call(
        "calendar_save_schedule",
        {
            "definition": definition(
                start_at="2026-10-31T00:00:00", all_day=True, timezone="America/Los_Angeles"
            )
        },
    )
    events = read(
        "calendar_events",
        {"start_date": "2026-10-31", "end_date": "2026-11-01", "timezone": "Pacific/Kiritimati"},
    )["items"]
    assert len(events) == 1 and events[0]["day"] == "2026-10-31"
