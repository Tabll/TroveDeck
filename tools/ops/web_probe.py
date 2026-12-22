"""0025 to 0026 nonempty migration and split-role acceptance in a disposable database."""

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from starlette.testclient import TestClient

from knowledgecenter import vault
from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import Document, DocumentContentUsage, KeySlot, Library, Revision
from knowledgecenter.storage import archive, current, library_key

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
vault.save_private(Path("/tmp/machine.json"), {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))})
config = Config("/app/alembic.ini")
command.upgrade(config, "0025")
owner = create_user("web-probe", "synthetic-web-password")
other = create_user("web-other", "synthetic-web-password")
actor = Actor(owner, "user:" + owner)
raw = b"Before the document-history migration."
checksum = hashlib.sha256(raw).hexdigest()
with transaction(vault=True) as db:
    vault.initialize(db, owner, Path("/tmp/recovery.json"))
    keys_before = [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))]
with transaction() as db:
    library = db.scalar(select(Library).where(Library.owner_id == owner))
    library_id = library.id
    doc = Document(library_id=library.id, title="Legacy original", source_path="legacy.txt", content_hash=checksum,
        byte_size=len(raw), status="ready", search_enabled=True, favorite=True, labels=["retained"])
    db.add(doc)
    db.flush()
    document_id = doc.id
    db.add(DocumentContentUsage(document_id=doc.id, content_hash=checksum, byte_size=len(raw)))
    db.add(Revision(document_id=doc.id, revision="legacy-parser", content_hash=checksum,
        parser_version="synthetic", model_revision="synthetic", chunk_count=0))
    current(db, write=True).put(library_key(library, doc.source_path), raw)
    archive(db, library, raw, checksum)
    before = db.scalar(text("SELECT to_jsonb(d) FROM documents d WHERE id=:id"), {"id": doc.id})
    for sql in [
        "CREATE ROLE kc_probe_app LOGIN", "CREATE ROLE kc_probe_vault LOGIN",
        "GRANT CONNECT ON DATABASE kc_assistant_probe TO kc_probe_app,kc_probe_vault",
        "GRANT USAGE ON SCHEMA public TO kc_probe_app,kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_probe_app",
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO kc_probe_app",
        "REVOKE ALL ON SCHEMA vault FROM PUBLIC,kc_probe_app", "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
        "GRANT USAGE ON SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT ON public.audit_events,public.idempotency_keys TO kc_probe_vault",
    ]:
        db.execute(text(sql))
command.upgrade(config, "0026")
settings().database_url = "postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe"
settings().vault_database_url = "postgresql+psycopg://kc_probe_vault@postgres/kc_assistant_probe"
engine().dispose()
engine.cache_clear()
vault_engine().dispose()
vault_engine.cache_clear()
settings().environment = "test"
with transaction() as db:
    assert db.scalar(text("SELECT to_jsonb(d) FROM documents d WHERE id=:id"), {"id": document_id}) == before
    assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
    for table in ("assistant_sources", "web_tool_charges"):
        assert db.scalar(text("SELECT has_table_privilege(current_user,:table,'SELECT,INSERT,UPDATE,DELETE')"), {"table": table})
with transaction(vault=True) as db:
    assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.assistant_sources','SELECT')"))
    assert keys_before == [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))]


import asyncio
from unittest.mock import patch
import httpx
from knowledgecenter import assistant_config as catalog, assistant_runtime as runtime, assistant_web as web, web_metering as meter, membership
from knowledgecenter.models import AssistantRun, AssistantToolCall, User, MembershipPlan, WebToolCharge

with transaction() as db:
    db.get(User, owner).legacy_access = False
    membership.defaults(db)
    plan = db.get(MembershipPlan, membership.FREE_ID)
    plan.limits = {**plan.limits, "token_limit": None, "web_search_limit": 1, "web_fetch_limit": 2}

with TestClient(app, headers={"Origin": "http://testserver"}) as client:
    login = client.post("/api/v1/auth/login", json={"username": "web-probe", "password": "synthetic-web-password"})
    login.raise_for_status()
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    def post(path, value):
        result = client.post("/api/v1/assistant/" + path, json=value, headers={"Idempotency-Key": str(uuid4())})
        assert result.status_code == 200, (path, result.text)
        return result.json()
    model = post("connections", {"name": "Synthetic model", "kind": "model", "protocol": "chat_completions",
        "endpoint": "https://synthetic.example/v1", "model": "synthetic", "api_key": "synthetic-key", "enabled": True})
    public = post("connections", {"name": "Synthetic web", "kind": "web", "protocol": "deepseek_tools",
        "endpoint": "https://web.example/v1", "api_key": "synthetic-web-key", "enabled": True})
    connection = catalog.get_connection(public["id"], owner_id=owner)
    conv = post("conversations", {"id": str(uuid4())})
    with patch.object(runtime, "launch", lambda *_: None):
        run = post("runs", {"conversation_id": conv["id"], "connection_id": model["id"], "prompt": "Synthetic web search",
            "modules": ["web"], "use_memory": False})
        runtime.save_response(run["id"], {"role": "assistant", "content": "", "tool_calls": [{"id": str(uuid4()), "name": "web_search",
            "arguments": json.dumps({"query": "synthetic-query", "count": 1})}]}, web.tools(connection), 1)
        runtime.next_call(run["id"])
        with transaction() as db:
            call = db.scalar(select(AssistantToolCall).where(AssistantToolCall.run_id == run["id"]))
            call_id, fingerprint = call.id, call.fingerprint
            assert call.state == "pending"
        post("approvals/" + call_id, {"allow": True, "fingerprint": fingerprint})
    calls = []
    async def resolve(*_):
        return "93.184.216.34"
    def handle(request):
        calls.append(request)
        assert str(request.url) == "https://web.example/v1/tools/search"
        assert json.loads(request.content) == {"query": "synthetic-query", "count": 1, "need_content": False}
        return httpx.Response(200, json={"results": [{"title": "Synthetic page", "url": "https://example.com/",
            "snippet": "Synthetic excerpt", "summary": "Synthetic excerpt"}]})
    with patch.object(web, "resolve_endpoint", resolve), patch.object(web, "pinned_transport", lambda *_a, **_k: httpx.MockTransport(handle)):
        with transaction() as db:
            run_row = db.get(AssistantRun, run["id"])
            call_row = db.get(AssistantToolCall, call_id)
        asyncio.run(web.execute_call(run_row, call_row, connection))
    assert len(calls) == 1
    with transaction() as db:
        call = db.get(AssistantToolCall, call_id)
        assert call.state == "completed"
        source_id = call.result["items"][0]["source_id"]
        assert meter.totals(db, owner, membership.entitlement(db, db.get(User, owner)))["search"]["used"] == 1
        try:
            meter.reserve(db, owner, connection, "search", str(uuid4()))
        except Problem as error:
            assert error.code == "web_quota_exceeded"
        else:
            raise AssertionError("Quota was bypassed")
    source = client.get("/api/v1/assistant/sources/" + source_id)
    assert source.status_code == 200 and source.json()["kind"] == "web"
    with transaction() as db:
        from knowledgecenter.assistant_sources import read_source
        try:
            read_source(db, Actor(other, "other", admin=True), source_id)
        except Problem as error:
            assert error.status == 404
        else:
            raise AssertionError("Cross-account source disclosed")
        charge_id = meter.reserve(db, owner, connection, "fetch", str(uuid4()))
        db.get(WebToolCharge, charge_id).dispatched_at = __import__("knowledgecenter.models", fromlist=["now"]).now()
    meter.settlement(charge_id, None, error="result_unknown")
    meter.abort_before_dispatch(charge_id)
    with transaction() as db:
        charge = db.get(WebToolCharge, charge_id)
        assert charge.state == "unknown"
        version = charge.version
    payload = {"expected_version": version, "charged_count": 1, "reason": "Synthetic provider reconciliation"}
    key = str(uuid4())
    path = "/api/v1/admin/web-tools/charges/" + charge_id + "/reconcile"
    first = client.post(path, json=payload, headers={"Idempotency-Key": key})
    assert first.status_code == 200 and first.json()["state"] == "adjusted"
    assert client.post(path, json=payload, headers={"Idempotency-Key": key}).json() == first.json()
    usage = client.get("/api/v1/admin/web-tools/usage")
    assert usage.status_code == 200 and "synthetic-query" not in usage.text and "example.com" not in usage.text
    runtime.finish_run(run["id"], "completed")

print(json.dumps({"schema_from": "0025", "schema_to": "0026", "nonempty_migration": True,
    "old_document_and_keys_unchanged": True, "role_split": True, "approval_and_source_owner_isolation": True,
    "web_quota_enforced": True, "unknown_retained_and_idempotent_reconcile": True,
    "actual_provider_called": False}))
