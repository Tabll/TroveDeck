from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select, text

from knowledgecenter.actions import invoke
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import Audit, SecretVersion, now


def test_todo_roundtrip_conflict_and_idempotency(call, read):
    list_id = read("todo_list_lists")["items"][0]["id"]
    payload = {"title": "准确保存", "list_id": list_id, "due_date": "2099-01-01"}
    item = call("todo_create_item", payload, key="retry-me").json()
    assert call("todo_create_item", payload, key="retry-me").json() == item
    assert (
        call("todo_create_item", {**payload, "title": "different"}, key="retry-me", ok=False).status_code
        == 409
    )
    result = call("todo_set_status", {"item_id": item["id"], "expected_version": 1, "status": "done"}).json()
    assert result["version"] == 2 and result["completed_at"]
    assert (
        call(
            "todo_set_status", {"item_id": item["id"], "expected_version": 1, "status": "canceled"}, ok=False
        ).status_code
        == 409
    )
    assert read("todo_get_item", {"item_id": item["id"]})["status"] == "done"
    assert read("todo_summary")["completed"] == 1


def test_date_only_not_overdue_until_tomorrow(call, read):
    from zoneinfo import ZoneInfo

    today = now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    list_id = read("todo_list_lists")["items"][0]["id"]
    for day in [today, today - timedelta(days=1)]:
        call("todo_create_item", {"title": str(day), "list_id": list_id, "due_date": str(day)})
    result = read("todo_summary")
    assert result["today"] == 1 and result["overdue"] == 1


def test_scope_and_cached_results_still_require_permission(call, read, user):
    list_id = read("todo_list_lists")["items"][0]["id"]
    second = call("todo_create_list", {"name": "private"}).json()["id"]
    private = call("todo_create_item", {"title": "not public", "list_id": second}).json()
    ai = Actor(user, "client:test", kind="ai", scopes={"todo:read": [list_id], "todo:write": [list_id]})
    with transaction() as db:
        assert invoke(db, ai, "todo_list_items", {})["total"] == 0
        try:
            invoke(db, ai, "todo_get_item", {"item_id": private["id"]})
            assert False
        except Problem as e:
            assert e.status == 403
        data = {"title": "allowed", "list_id": list_id}
        invoke(db, ai, "todo_create_item", data, "same")
    ai.scopes["todo:write"] = [second]
    with transaction() as db:
        try:
            invoke(db, ai, "todo_create_item", data, "same")
            assert False
        except Problem as e:
            assert e.status == 403


def test_execution_lease_and_human_takeover(call, read, user):
    list_id = read("todo_list_lists")["items"][0]["id"]
    item = call("todo_create_item", {"title": "execute", "list_id": list_id}).json()
    ai = Actor(user, "client:test", kind="ai", scopes={"todo:execute": [list_id], "todo:write": [list_id]})
    with transaction() as db:
        run = invoke(db, ai, "todo_claim_item", {"item_id": item["id"], "expected_version": 1}, "claim")
    call(
        "todo_set_status",
        {"item_id": item["id"], "expected_version": run["version"], "status": "canceled", "take_over": True},
    )
    with transaction() as db:
        try:
            invoke(
                db,
                ai,
                "todo_report_progress",
                {
                    "item_id": item["id"],
                    "run_id": run["run_id"],
                    "generation": run["generation"],
                    "text": "late result",
                },
                "late",
            )
            assert False
        except Problem as e:
            assert e.code == "stale_execution"


def test_ledger_decimal_refund_transfer_and_reversal(call, read):
    book = read("finance_list_books")["items"][0]["id"]
    account = call(
        "finance_create_account",
        {"book_id": book, "name": "现金", "opening_balance": "1000.00", "opening_date": "2026-10-01"},
    ).json()["id"]
    second = call(
        "finance_create_account", {"book_id": book, "name": "银行卡", "opening_date": "2026-10-01"}
    ).json()["id"]
    base = {"book_id": book, "account_id": account, "business_date": "2026-10-11", "currency": "CNY"}
    original = call(
        "finance_create_entry", {**base, "kind": "expense", "amount": "32.10", "category": "餐饮"}
    ).json()
    call("finance_create_entry", {**base, "kind": "refund", "amount": "12.10", "original_id": original["id"]})
    call(
        "finance_create_entry",
        {**base, "kind": "transfer", "amount": "100.00", "counter_account_id": second, "fee": "0.10"},
    )
    totals = read("finance_summarize")["totals"][0]
    assert totals["expense"] == "20.10"
    balances = {a["name"]: a["balance"] for a in read("finance_list_accounts")["items"]}
    assert balances == {"现金": "879.90", "银行卡": "100.00"}
    assert (
        call("finance_create_entry", {**base, "kind": "expense", "amount": "0.001"}, ok=False).status_code
        == 400
    )
    assert (
        call(
            "finance_create_entry",
            {**base, "kind": "refund", "amount": "30.00", "original_id": original["id"]},
            ok=False,
        ).status_code
        == 400
    )
    with transaction() as db:
        assert (
            db.execute(
                text(
                    "SELECT transaction_id, currency FROM postings GROUP BY transaction_id,currency HAVING sum(amount) <> 0"
                )
            ).all()
            == []
        )


def test_vault_encryption_pause_and_metadata(call, read, client):
    marker = "SYNTHETIC_SECRET_MARKER_" + str(uuid4())
    item = call(
        "secrets_create", {"name": "测试凭据", "username": "synthetic-user", "password": marker}
    ).json()
    assert marker not in str(item)
    assert marker not in str(read("secrets_find_entries"))
    assert read("secrets_view", {"secret_id": item["id"]})["password"] == marker
    with transaction() as db:
        version = db.scalar(select(SecretVersion).where(SecretVersion.secret_id == item["id"]))
        assert marker.encode() not in version.ciphertext
        assert marker not in str([row.details for row in db.scalars(select(Audit))])
    call("secrets_suspend", {"suspended": True})
    response = client.get(
        "/api/v1/query/secrets_view", params={"params": '{"secret_id":"' + item["id"] + '"}'}
    )
    assert response.status_code == 423
    assert read("secrets_status")["suspended"] is True
    call("secrets_suspend", {"suspended": False})
    assert read("secrets_view", {"secret_id": item["id"]})["password"] == marker


def test_csrf_and_origin(client, user):
    response = client.post(
        "/api/v1/commands/todo_create_list",
        json={"name": "blocked"},
        headers={"X-CSRF-Token": "wrong", "Idempotency-Key": "csrf"},
    )
    assert response.status_code == 403
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "owner", "password": "synthetic-login-password"},
        headers={"Origin": "https://evil.invalid"},
    )
    assert response.status_code == 403


def test_mcp_protocol_and_scope_filtered_discovery(client, user):
    token = client.post("/api/v1/clients", json={"name": "test-mcp", "scopes": {"todo:read": ["*"]}}).json()[
        "token"
    ]
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-11-25",
    }
    initialize = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        },
    )
    assert initialize.status_code == 200, initialize.text
    assert initialize.json()["result"]["serverInfo"]["name"] == "TroveDeck"
    listing = client.post(
        "/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    )
    assert listing.status_code == 200, listing.text
    names = {t["name"] for t in listing.json()["result"]["tools"]}
    assert names == {"todo_list_lists", "todo_list_items", "todo_get_item", "todo_summary"}
    response = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "todo_summary", "arguments": {}},
        },
    )
    assert response.json()["result"]["isError"] is False, response.text
