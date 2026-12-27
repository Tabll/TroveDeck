import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select
from test_assistant import begin, connection, post, response, scripted, wait_run

from knowledgecenter import assistant_config as catalog
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter import assistant_web as web
from knowledgecenter import membership
from knowledgecenter import web_metering as meter
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    AssistantConnection,
    MembershipPlan,
    User,
    WebToolCharge,
    now,
)


@pytest.fixture(autouse=True)
def shutdown(client):
    yield
    client.portal.call(runtime.shutdown)
    runtime.stopping = False


def setup(client, user, **config):
    with transaction() as db:
        db.get(User, user).legacy_access = False
        membership.defaults(db)
        plan = db.get(MembershipPlan, membership.FREE_ID)
        plan.limits = {**plan.limits, "token_limit": None, "web_search_limit": 5, "web_fetch_limit": 2}
    public = connection(client, kind="web", protocol="deepseek_tools", name="Synthetic web", endpoint="https://web.example/v1", **config)
    return public, catalog.get_connection(public["id"])


def reserve(owner, conn, operation="search", **extra):
    with transaction() as db:
        return meter.reserve(db, owner, conn, operation, str(uuid4()), **extra)


def mock_http(monkeypatch, body=None, status=200, *, error=None):
    seen = []
    async def resolve(*_):
        return "93.184.216.34"
    def handle(request):
        seen.append(request)
        if error:
            raise error
        return httpx.Response(status, json=body)
    monkeypatch.setattr(web, "resolve_endpoint", resolve)
    monkeypatch.setattr(web, "pinned_transport", lambda *_a, **_k: httpx.MockTransport(handle))
    return seen


def search_result():
    return {"results": [{"url": "https://example.com/article", "title": "合成网页", "snippet": "简短摘要", "summary": "合成可核对片段。", "content": ""}]}


def test_long_result_urls_preserve_structured_citations_budget():
    from knowledgecenter.assistant_tools import bounded_result
    raw = {"results": [{"url": "https://example.com/" + "a" * 8100, "title": "T" * 300,
        "snippet": "", "summary": "quoted \"text\" " * 400} for _ in range(8)]}
    charged, items = web.normalized("search", raw, {"count": 8})
    assert charged == 1 and 0 < len(items) < 8
    for item in items:
        item.update(source_id=str(uuid4()), citation="[[source:" + str(uuid4()) + "]]", recorded_at=now().isoformat())
    assert "items" in bounded_result({"items": items, "charged_count": charged})
    charged, items = web.normalized("fetch", {"title": "Long page", "content": "\"" * 12000},
        {"url": "https://example.com/" + "a" * 8100})
    assert charged == 1 and items[0]["truncated"] and items[0]["text"]
    assert "items" in bounded_result({"items": items, "charged_count": charged})


def test_web_config_is_admin_only_singleton_encrypted_and_default_quota_zero(client, user):
    assert client.get("/api/v1/membership").json()["entitlement"]["limits"]["web_search_limit"] == 0
    public, conn = setup(client, user)
    listed = client.get("/api/v1/assistant/connections").json()["items"][0]
    assert listed["kind"] == "web" and listed["search_enabled"] and listed["visibility"] == "shared"
    assert "api_key" not in listed and "endpoint" not in listed and "config" not in listed
    with transaction(vault=True) as db:
        assert b"synthetic-provider-key" not in db.get(AssistantConnection, public["id"]).ciphertext
    payload = {"kind": "web", "name": "Duplicate", "protocol": "deepseek_tools", "endpoint": "https://web.example"}
    assert client.post("/api/v1/assistant/connections", json=payload, headers={"Idempotency-Key": str(uuid4())}).status_code == 409
    assert client.post("/api/v1/assistant/connections", json={**payload, "kind": "mcp"}).status_code == 422
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.post("/api/v1/assistant/connections", json=payload).status_code == 403
    assert client.get("/api/v1/admin/web-tools/usage").status_code == 403
    assert client.post("/api/v1/admin/web-tools/test", json={"connection_id": conn["id"], "expected_version": 1, "operation": "search"}).status_code == 403


def test_concurrent_reservations_limits_and_nonempty_billing(client, user):
    _, conn = setup(client, user)
    with transaction() as db:
        plan = db.get(MembershipPlan, membership.FREE_ID)
        plan.limits = {**plan.limits, "web_search_limit": 1}
    def call():
        try:
            return reserve(user, conn)
        except Problem as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: call(), range(2)))
    assert results.count("web_quota_exceeded") == 1
    charge = next(value for value in results if value != "web_quota_exceeded")
    meter.settlement(charge, None, error="result_unknown")
    assert call() == "web_quota_exceeded"
    meter.settlement(charge, 0, status=200, result_count=0)
    second = call()
    assert second != "web_quota_exceeded"
    meter.settlement(second, 1, status=200, result_count=5)
    fetched = reserve(user, conn, "fetch")
    meter.settlement(fetched, 1, status=200, result_count=1)
    summary = client.get("/api/v1/membership").json()
    assert summary["web"]["search"]["used"] == 1 and summary["web"]["fetch"]["used"] == 1
    assert summary["web"]["search"]["calls"] == 2 and summary["tokens"]["used"] == 0


@pytest.mark.parametrize("operation,body,status,charge_count,expected_state", [
    ("search", search_result(), 200, 1, "settled"),
    ("search", {"results": []}, 200, 0, "settled"),
    ("fetch", {"title": "页面", "content": "正文" * 8000}, 200, 1, "settled"),
    ("fetch", {"title": "空页面", "content": ""}, 200, 0, "settled"),
    ("search", {"error": "secret-provider-body"}, 429, 0, "settled"),
    ("search", {"error": "secret-provider-body"}, 200, 0, "unknown"),
])
def test_bounded_http_contract_and_settlement(client, user, monkeypatch, operation, body, status, charge_count, expected_state):
    _, conn = setup(client, user)
    seen = mock_http(monkeypatch, body, status)
    charge = reserve(user, conn, operation)
    args = {"query": "synthetic-query", "count": 5} if operation == "search" else {"url": "https://example.com/article"}
    async def invoke():
        if expected_state == "unknown":
            with pytest.raises(Problem) as error:
                await web.request(conn, operation, args, charge)
            assert error.value.code == "web_result_unknown" and "secret-provider-body" not in error.value.message
        else:
            result = await web.request(conn, operation, args, charge)
            assert result["charged_count"] == charge_count
            assert all(len(item["text"]) <= 12000 for item in result.get("items", []))
    asyncio.run(invoke())
    assert len(seen) == 1 and str(seen[0].url) == "https://web.example/v1/tools/" + operation
    assert seen[0].headers["Authorization"] == "Bearer synthetic-provider-key"
    payload = json.loads(seen[0].content)
    assert "ori_question" not in payload and "localization" not in payload
    if operation == "search":
        assert payload["need_content"] is False
    with transaction() as db:
        row = db.get(WebToolCharge, charge)
        assert row.state == expected_state and row.charged_count == charge_count and row.dispatched_at
    admin = client.get("/api/v1/admin/web-tools/usage").text
    assert "synthetic-query" not in admin and "example.com/article" not in admin and "secret-provider-body" not in admin


def test_timeout_unknown_reconcile_and_no_replay(client, user, monkeypatch):
    _, conn = setup(client, user)
    seen = mock_http(monkeypatch, error=httpx.ReadTimeout("hidden-provider-error"))
    charge = reserve(user, conn)
    with pytest.raises(Problem, match="结果未知"):
        asyncio.run(web.request(conn, "search", {"query": "Q", "count": 1}, charge))
    with transaction() as db:
        row = db.get(WebToolCharge, charge)
        assert row.state == "unknown"
        version = row.version
    with pytest.raises(Problem, match="未发送"):
        asyncio.run(web.request(conn, "search", {"query": "Q", "count": 1}, charge))
    assert len(seen) == 1
    # A duplicate dispatch failure must not release a previous unknown reservation.
    with transaction() as db:
        assert db.get(WebToolCharge, charge).state == "unknown"
    data = {"expected_version": version, "charged_count": 1, "reason": "核对合成供应商记录"}
    key = str(uuid4())
    result = client.post("/api/v1/admin/web-tools/charges/" + charge + "/reconcile", json=data, headers={"Idempotency-Key": key})
    assert result.status_code == 200, result.text
    assert result.json()["state"] == "adjusted"
    repeat = client.post("/api/v1/admin/web-tools/charges/" + charge + "/reconcile", json=data, headers={"Idempotency-Key": key})
    assert repeat.json() == result.json()
    meter.settlement(charge, 0)
    with transaction() as db:
        assert db.get(WebToolCharge, charge).charged_count == 1


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://127.0.0.1/a", "http://localhost/a", "https://10.2.3.4/", "http://[::1]/", "https://u:p@example.com", "https://example.com:8443/", "https://x.local/", "https://example.com\\@127.0.0.1"])
def test_private_and_credential_urls_rejected(url):
    with pytest.raises((Problem, ValueError)):
        web.FetchInput(url=url)


def test_approval_stream_sources_and_denial(client, user, monkeypatch):
    setup(client, user)
    seen = mock_http(monkeypatch, search_result())
    model = connection(client)
    scripted(monkeypatch, [response(calls=[("web_search", {"query": "合成查询", "count": 2})]), response("已经整理。")])
    run = begin(client, model, modules=["web"], use_memory=False)
    pending = wait_run(client, run["id"])
    assert pending["state"] == "awaiting_approval" and not seen
    call = next(block for block in pending["blocks"] if block["kind"] == "tool")
    assert "联网服务" in call["preview"]["risk"]
    post(client, "approvals/" + call["id"], {"allow": True, "fingerprint": call["fingerprint"]})
    done = wait_run(client, run["id"], runtime.TERMINAL)
    assert done["state"] == "completed", done
    assert len(seen) == 1 and len(done["sources"]) == 1
    source_id = done["sources"][0]["id"]
    source = client.get("/api/v1/assistant/sources/" + source_id).json()
    assert source["kind"] == "web" and source["text"] == "合成可核对片段。" and source["url"].startswith("https://")
    replay = client.get(f"/api/v1/assistant/runs/{run['id']}/events").text
    assert '"kind": "sources"' in replay and source_id in replay
    with transaction() as db:
        other = create_user("web-other", "synthetic-other-password")
        from knowledgecenter.assistant_sources import read_source
        with pytest.raises(Problem):
            read_source(db, Actor(other, "other", admin=True), source_id)
    scripted(monkeypatch, [response(calls=[("web_fetch", {"url": "https://example.com/article"})]), response("已尊重拒绝。")])
    denied = begin(client, model, modules=["web"], use_memory=False)
    pending = wait_run(client, denied["id"])
    call = next(block for block in pending["blocks"] if block["kind"] == "tool")
    post(client, "approvals/" + call["id"], {"allow": False, "fingerprint": call["fingerprint"]})
    wait_run(client, denied["id"], runtime.TERMINAL)
    assert len(seen) == 1
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(WebToolCharge)) == 1


def test_day_limit_cycle_reset_and_private_usage(client, user):
    _, conn = setup(client, user, daily_search_limit=1)
    charge = reserve(user, conn)
    other = create_user("web-other", "synthetic-other-password")
    with transaction() as db:
        db.get(User, other).legacy_access = False
    with pytest.raises(Problem) as limited:
        reserve(other, conn)
    assert limited.value.code == "web_daily_limit"
    with transaction() as db:
        row = db.get(WebToolCharge, charge)
        row.created_at = now() - timedelta(days=31)
    second = reserve(other, conn)
    meter.settlement(second, 1)
    assert client.get("/api/v1/membership").json()["web"]["search"]["used"] == 0
    mine = client.get("/api/v1/membership/web-usage?owner_id=" + other).json()
    assert {row["owner_id"] for row in mine["items"]} == {user}
    filtered = client.get("/api/v1/admin/web-tools/usage?owner_id=" + other + "&operation=search").json()
    assert filtered["total"] == 1 and filtered["totals"]["search"]["confirmed"] == 1


def test_config_change_disabled_account_and_restart_fence_before_dispatch(client, user, monkeypatch):
    _, conn = setup(client, user)
    seen = mock_http(monkeypatch, search_result())
    first = reserve(user, conn)
    with transaction(vault=True) as db:
        db.get(AssistantConnection, conn["id"]).version += 1
    with pytest.raises(Problem):
        asyncio.run(web.request(conn, "search", {"query": "Q", "count": 1}, first))
    assert not seen
    with transaction() as db:
        assert db.get(WebToolCharge, first).state == "settled"
    conn = catalog.get_connection(conn["id"])
    second = reserve(user, conn)
    third = reserve(user, conn)
    web.dispatch(third)
    runtime.fence_running()
    with transaction() as db:
        assert db.get(WebToolCharge, second).state == "settled"
        assert db.get(WebToolCharge, third).state == "unknown"
    fourth = reserve(user, conn)
    with transaction() as db:
        db.get(User, user).disabled_at = now()
    with pytest.raises(Problem):
        asyncio.run(web.request(conn, "search", {"query": "Q", "count": 1}, fourth))
    assert not seen


def test_admin_test_is_bounded_idempotent_and_separate_from_member_quota(client, user, monkeypatch):
    public, _ = setup(client, user)
    with transaction() as db:
        plan = db.get(MembershipPlan, membership.FREE_ID)
        plan.limits = {**plan.limits, "web_search_limit": 0}
    seen = mock_http(monkeypatch, search_result())
    data = {"connection_id": public["id"], "expected_version": 1, "operation": "search"}
    key = str(uuid4())
    def send():
        return client.post("/api/v1/admin/web-tools/test", json=data, headers={"Idempotency-Key": key})
    first, second = send(), send()
    assert first.status_code == second.status_code == 200, first.text
    assert first.json() == second.json() and first.json()["charged_count"] == 1
    assert len(seen) == 1 and json.loads(seen[0].content)["query"] == "DeepSeek API 官方文档"
    assert client.get("/api/v1/membership").json()["web"]["search"]["used"] == 0
    assert client.get("/api/v1/admin/web-tools/usage").json()["daily"]["search"]["used"] == 1


def test_vip_snapshot_expiry_and_zero_limit_block_dispatch(client, user, monkeypatch):
    from test_membership import post as member_post
    _, conn = setup(client, user)
    plan = member_post(client, "admin/membership/plans", {"name": "Web VIP", "limits": {"web_search_limit": 1, "web_fetch_limit": 0, "cycle_days": 7}}).json()
    assert member_post(client, "admin/membership/users/" + user, {"action": "grant", "expected_version": 1,
        "reason": "合成开通", "plan_id": plan["id"], "days": 30}).status_code == 200
    changed = member_post(client, "admin/membership/plans/" + plan["id"], {"name": "New VIP",
        "limits": {"web_search_limit": 50, "web_fetch_limit": 50}, "expected_version": 1}, method="put")
    assert changed.status_code == 200
    assert client.get("/api/v1/membership").json()["entitlement"]["limits"]["web_search_limit"] == 1
    with pytest.raises(Problem) as error:
        reserve(user, conn, "fetch")
    assert error.value.code == "web_quota_exceeded"
    charge = reserve(user, conn)
    with transaction() as db:
        membership.current_grant(db, user).expires_at = now() - timedelta(seconds=1)
        free = db.get(MembershipPlan, membership.FREE_ID)
        free.limits = {**free.limits, "web_search_limit": 0}
    seen = mock_http(monkeypatch, search_result())
    with pytest.raises(Problem):
        asyncio.run(web.request(conn, "search", {"query": "Q", "count": 1}, charge))
    assert not seen
    assert client.get("/api/v1/membership").json()["web"]["search"]["used"] == 0


def test_source_scope_and_run_limit_stop_billed_calls(client, user, monkeypatch):
    from knowledgecenter.models import Library
    setup(client, user, web_max_calls_per_run=1)
    model = connection(client)
    monkeypatch.setattr(runtime, "launch", lambda *_: None)
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == user))
        library_id = library.id
    # HTTP path validates the selected scope and rejects any networking before model dispatch.
    conv = post(client, "conversations", {"id": str(uuid4())})
    rejected = client.post("/api/v1/assistant/runs", json={"conversation_id": conv["id"], "connection_id": model["id"],
        "prompt": "Q", "modules": ["web"], "source_scope": {"mode": "libraries", "library_ids": [library_id]}},
        headers={"Idempotency-Key": str(uuid4())})
    assert rejected.status_code == 422 and rejected.json()["error"]["code"] == "source_scope_external"
    run = begin(client, model, modules=["web"], use_memory=False)
    conn = web.current_connection(user)
    first = reserve(user, conn, run_id=run["id"])
    meter.settlement(first, 0)
    with pytest.raises(Problem) as limited:
        reserve(user, conn, "fetch", run_id=run["id"])
    assert limited.value.code == "web_run_limit"


def test_web_snapshots_survive_adoption_not_chat_deletion_and_usage_is_retained(client, user, monkeypatch):
    from test_assistant_results import decision, tool

    from knowledgecenter import assistant_history
    from knowledgecenter.assistant_sources import capture_web, read_source
    from knowledgecenter.models import AssistantConversation, AssistantRun, AssistantSource, Library
    setup(client, user)
    model = connection(client)
    monkeypatch.setattr(runtime, "launch", lambda *_: None)
    run = begin(client, model, modules=["knowledge", "web"], use_memory=False)
    with transaction() as db:
        row = db.get(AssistantRun, run["id"])
        result = capture_web(db, row, {"items": [{"kind": "fetch", "url": "https://example.com/a", "title": "Web", "text": "Immutable snapshot", "truncated": False},
            {"kind": "search", "url": "https://example.com/b", "title": "Unused", "text": "Unused snapshot", "truncated": False}]})
        source_id, unused_id = (item["source_id"] for item in result["items"])
        library_id = db.scalar(select(Library.id).where(Library.owner_id == user))
    proposal = tool(run["id"], "assistant_propose_document", {"title": "Web result", "body": "Note [[source:" + source_id + "]]",
        "format": "markdown", "source_ids": [source_id]})
    artifact = client.get("/api/v1/assistant/artifacts/" + proposal["artifact_id"]).json()
    adopted = decision(client, artifact, "draft", library_id=library_id)
    assert adopted.status_code == 200, adopted.text
    charge = reserve(user, web.current_connection(user), run_id=run["id"])
    meter.settlement(charge, 1)
    runtime.finish_run(run["id"], "completed")
    for operation in ["archive", "delete"]:
        with transaction() as db:
            version = db.get(AssistantConversation, run["conversation_id"]).version
        assistant_history.change_conversations(Actor(user, "user:" + user), assistant_history.ConversationBatch(
            operation=operation, confirm_delete=operation == "delete", items=[{"id": run["conversation_id"], "expected_version": version}]), str(uuid4()))
    with transaction() as db:
        assert db.get(WebToolCharge, charge).charged_count == 1
        assert not db.get(AssistantSource, unused_id)
        assert read_source(db, Actor(user, "user:" + user), source_id)["text"] == "Immutable snapshot"
        row = db.get(AssistantSource, source_id)
        row.reference = {**row.reference, "text": "tampered"}
    assert client.get("/api/v1/assistant/sources/" + source_id).status_code == 409


def test_nonempty_0025_migration_preserves_sources_secrets_and_role_boundary(client, user, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from test_assistant_results import article, tool

    from knowledgecenter.models import AssistantSource, Document
    model = connection(client)
    document = article(user)
    monkeypatch.setattr(runtime, "launch", lambda *_: None)
    run = begin(client, model, modules=["knowledge"], use_memory=False)
    source_id = tool(run["id"], "kb_read_article", {"document_id": document["id"]})["source_id"]
    with transaction() as db:
        password_before = db.get(User, user).password_hash
        source_before = db.get(AssistantSource, source_id).reference
        # Model the pre-0029 fixture. No caller could have retained a stable ID
        # for this synthetic pre-0025 article. Keep the real downgrade guard.
        db.execute(text("UPDATE document_versions SET block_map = NULL WHERE document_id = :id"),
                   {"id": document["id"]})
    with transaction(vault=True) as db:
        cipher_before = db.get(AssistantConnection, model["id"]).ciphertext
    config = Config("alembic.ini")
    command.downgrade(config, "0025")
    role = "kc_web_test_" + uuid4().hex[:12]
    try:
        with transaction() as db:
            db.execute(text(f'CREATE ROLE "{role}" NOLOGIN'))
            db.execute(text(f'GRANT USAGE ON SCHEMA public TO "{role}"'))
            db.execute(text(f'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{role}"'))
        command.upgrade(config, "head")
        with transaction() as db:
            assert db.get(User, user).password_hash == password_before
            assert db.get(Document, document["id"]).content_hash == document["content_hash"]
            assert db.get(AssistantSource, source_id).reference == source_before
            assert db.scalar(text("SELECT has_table_privilege(:role, 'public.web_tool_charges', 'INSERT')"), {"role": role})
            assert not db.scalar(text("SELECT has_table_privilege(:role, 'vault.assistant_connections', 'SELECT')"), {"role": role})
        with transaction(vault=True) as db:
            assert db.get(AssistantConnection, model["id"]).ciphertext == cipher_before
        public, conn = setup(client, user)
        reserve(user, conn)
        with pytest.raises(RuntimeError, match="checkpoint"):
            command.downgrade(config, "0025")
    finally:
        with transaction() as db:
            db.execute(text(f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM "{role}"'))
            db.execute(text(f'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM "{role}"'))
            db.execute(text(f'REVOKE USAGE ON SCHEMA public FROM "{role}"'))
            db.execute(text(f'DROP ROLE "{role}"'))
