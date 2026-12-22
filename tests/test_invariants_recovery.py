from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from knowledgecenter.actions import invoke
from knowledgecenter.common import Actor
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import Posting, SecretVersion, Todo, TodoList


def test_concurrent_same_key_has_one_result(user):
    with transaction() as db:
        list_id = db.scalar(select(TodoList.id))
    key = str(uuid4())

    def write():
        with transaction() as db:
            return invoke(
                db,
                Actor(user, user),
                "todo_create_item",
                {"list_id": list_id, "title": "同一命令并发重试"},
                key,
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: write(), range(2)))
    assert results[0]["id"] == results[1]["id"]
    with transaction() as db:
        assert len(db.scalars(select(Todo)).all()) == 1


def test_database_rejects_unbalanced_commit(call, read):
    book = read("finance_list_books")["items"][0]["id"]
    account = call(
        "finance_create_account",
        {"book_id": book, "name": "校验账户", "opening_date": "2026-01-01", "opening_balance": "100"},
    ).json()["id"]
    with pytest.raises(DBAPIError):
        with transaction() as db:
            row = db.scalar(select(Posting).where(Posting.account_id == account))
            row.amount += Decimal("0.01")
    assert read("finance_list_accounts")["items"][0]["balance"] == "100.00"


def test_vault_aad_tamper_rotation_and_independent_recovery(call, read, user, tmp_path):
    from knowledgecenter.vault_ops import restore_machine, retire_machine_slots, rotate_vault_key

    first = call(
        "secrets_create",
        {"name": "恢复测试", "username": "alice", "password": "  synthetic secret with spaces  "},
    ).json()
    assert read("secrets_view", {"secret_id": first["id"]})["password"].startswith("  ")
    with transaction() as db:
        result = rotate_vault_key(db, user, tmp_path / "recovery.json")
        assert result["versions_rewrapped"] == 1
    assert read("secrets_view", {"secret_id": first["id"]})["password"].endswith("  ")
    replacement = tmp_path / "new-machine.json"
    with pytest.raises(RuntimeError, match="simulated interruption"):
        with transaction() as db:
            restore_machine(db, tmp_path / "recovery.json", replacement)
            raise RuntimeError("simulated interruption before SQL commit")
    created_file = replacement.read_bytes()
    with transaction() as db:
        restored = restore_machine(db, tmp_path / "recovery.json", replacement)
        assert restored["slots"] >= 1 and restored["resumed"] and restored["slots_added"] >= 1
    assert replacement.read_bytes() == created_file
    with transaction() as db:
        assert restore_machine(db, tmp_path / "recovery.json", replacement)["slots_added"] == 0
    old = settings().vault_machine_key_file
    settings().vault_machine_key_file = replacement
    try:
        assert read("secrets_view", {"secret_id": first["id"]})["username"] == "alice"
        with transaction() as db:
            assert retire_machine_slots(db, user)["retired_slots"] >= 1
        with transaction() as db:
            row = db.scalar(select(SecretVersion).where(SecretVersion.secret_id == first["id"]))
            row.ciphertext = bytes([row.ciphertext[0] ^ 1]) + row.ciphertext[1:]
        from knowledgecenter.common import Problem
        from knowledgecenter.vault import SecretID, view

        with pytest.raises(Problem) as caught:
            with transaction() as db:
                view(db, Actor(user, user), SecretID(secret_id=first["id"]))
        assert caught.value.code == "vault_integrity_error"
    finally:
        settings().vault_machine_key_file = old


def test_unknown_external_outcome_requires_takeover_and_late_note(call, read, user):
    from knowledgecenter.common import Problem

    lists = read("todo_list_lists")["items"]
    item = call(
        "todo_create_item", {"list_id": lists[0]["id"], "title": "核对外部结果", "assignee_type": "ai"}
    ).json()
    ai = Actor(
        user,
        "test-client",
        kind="ai",
        scopes={"todo:read": ["*"], "todo:write": ["*"], "todo:execute": ["*"]},
    )
    with transaction() as db:
        run = invoke(
            db,
            ai,
            "todo_claim_item",
            {"item_id": item["id"], "expected_version": item["version"]},
            str(uuid4()),
        )
    with transaction() as db:
        outcome = invoke(
            db,
            ai,
            "todo_report_progress",
            {
                "item_id": item["id"],
                "run_id": run["run_id"],
                "generation": run["generation"],
                "outcome": "unknown",
                "text": "外部发送请求超时，请先核对收件记录",
            },
            str(uuid4()),
        )
    assert outcome["requires_human_review"] and outcome["status"] == "blocked"
    with pytest.raises(Problem):
        with transaction() as db:
            invoke(
                db,
                ai,
                "todo_claim_item",
                {"item_id": item["id"], "expected_version": outcome["version"]},
                str(uuid4()),
            )
    taken = call(
        "todo_set_status",
        {
            "item_id": item["id"],
            "expected_version": outcome["version"],
            "status": "in_progress",
            "take_over": True,
        },
    ).json()
    with transaction() as db:
        late = invoke(
            db,
            ai,
            "todo_report_progress",
            {
                "item_id": item["id"],
                "run_id": run["run_id"],
                "generation": run["generation"],
                "outcome": "late_result",
                "text": "随后查询确认外部动作已经发生",
            },
            str(uuid4()),
        )
    assert (
        late["accepted_as_note"] and late["version"] == taken["version"] and late["status"] == "in_progress"
    )


def test_edit_draft_and_multiple_currency_transfers(call, read):
    book = read("finance_list_books")["items"][0]["id"]
    cny = call(
        "finance_create_account",
        {
            "book_id": book,
            "name": "人民币",
            "currency": "CNY",
            "opening_balance": "1000",
            "opening_date": "2026-01-01",
        },
    ).json()["id"]
    usd = call(
        "finance_create_account",
        {"book_id": book, "name": "美元", "currency": "USD", "opening_date": "2026-01-01"},
    ).json()["id"]
    payload = {
        "book_id": book,
        "business_date": "2026-10-11",
        "kind": "expense",
        "account_id": cny,
        "amount": "1.00",
        "currency": "CNY",
    }
    draft = call("finance_prepare_entry", payload).json()
    edited = call(
        "finance_update_draft",
        {**payload, "amount": "20.10", "transaction_id": draft["id"], "expected_version": draft["version"]},
    ).json()
    call("finance_commit_draft", {"transaction_id": edited["id"], "expected_version": edited["version"]})
    call(
        "finance_create_entry",
        {
            **payload,
            "kind": "transfer",
            "amount": "700.00",
            "counter_account_id": usd,
            "target_amount": "100.00",
            "fee": "1.00",
        },
    )
    balances = {x["name"]: x["balance"] for x in read("finance_list_accounts")["items"]}
    assert balances == {"人民币": "278.90", "美元": "100.00"}
    summary = read("finance_summarize")
    assert summary["totals"] == [{"currency": "CNY", "income": "0.00", "expense": "21.10", "net": "-21.10"}]


def test_incomplete_financial_candidate_has_no_postings_until_review(call, read):
    book = read("finance_list_books")["items"][0]["id"]
    candidate = call(
        "finance_prepare_entry", {"book_id": book, "note": "收到一张票据，金额与日期待核对"}
    ).json()
    assert candidate["is_candidate"] and "amount" in candidate["missing_fields"]
    assert read("finance_summarize")["record_count"] == 0
    assert read("finance_summarize")["draft_count"] == 1
    assert read("finance_list_transactions")["items"][0]["id"] == candidate["id"]
    assert (
        call(
            "finance_commit_draft", {"transaction_id": candidate["id"], "expected_version": 1}, ok=False
        ).status_code
        == 409
    )
    account = call(
        "finance_create_account", {"book_id": book, "name": "现金", "opening_date": "2026-01-01"}
    ).json()["id"]
    updated = call(
        "finance_update_draft",
        {
            "transaction_id": candidate["id"],
            "expected_version": 1,
            "book_id": book,
            "business_date": "2026-10-11",
            "kind": "expense",
            "amount": "16.20",
            "currency": "CNY",
            "account_id": account,
        },
    ).json()
    call("finance_commit_draft", {"transaction_id": updated["id"], "expected_version": updated["version"]})
    assert read("finance_summarize")["totals"][0]["expense"] == "16.20"
    assert read("finance_summarize")["draft_count"] == 0
