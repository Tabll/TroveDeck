"""Memory/context acceptance with real app/vault roles in an isolated database."""

import asyncio
import json
import os
import time
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from starlette.testclient import TestClient

from knowledgecenter import assistant_context, assistant_memory, assistant_providers, vault
from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import (
    AssistantContext,
    AssistantMemory,
    AssistantRun,
    AssistantUsage,
    KeySlot,
    now,
)

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
vault.save_private(Path("/tmp/machine.json"), {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))})
config = Config("/app/alembic.ini")
command.upgrade(config, "0021")
owner = create_user("memory-probe", "synthetic-memory-probe-password")
with transaction(vault=True) as db:
    vault.initialize(db, owner, Path("/tmp/recovery.json"))
    db.flush()
    before = [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))]
with transaction() as db:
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
command.upgrade(config, "0022")
with transaction(vault=True) as db:
    assert [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))] == before
settings().database_url = "postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe"
settings().vault_database_url = "postgresql+psycopg://kc_probe_vault@postgres/kc_assistant_probe"
engine().dispose()
engine.cache_clear()
vault_engine().dispose()
vault_engine.cache_clear()
settings().environment = "test"
with transaction() as db:
    assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
with transaction(vault=True) as db:
    assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.assistant_memories','SELECT')"))


async def stream(conn, history, tools, effort, accumulator):
    if conn.get("private_system") == assistant_context.SUMMARY_SYSTEM:
        source = json.loads(history[0]["content"])
        assert not tools
        value = {"goal": "合成设计任务", "agreements": ["保留原件"], "decisions": [], "completed": [],
            "pending": ["变更未执行"], "questions": [], "next_steps": ["继续核对"], "source_ids": source["source_ids"]}
        answer = json.dumps(value, ensure_ascii=False)
    else:
        answer = "合成回答完成。"
    for event in [
        {"id": "synthetic-memory-probe", "choices": [{"index": 0, "delta": {"content": answer}, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 30}}},
    ]:
        for item in accumulator.feed(event):
            yield item
        await asyncio.sleep(.001)


assistant_providers.stream_model = stream
with TestClient(app, headers={"Origin": "http://testserver"}) as client:
    result = client.post("/api/v1/auth/login", json={"username": "memory-probe", "password": "synthetic-memory-probe-password"})
    assert result.status_code == 200
    client.headers["X-CSRF-Token"] = result.json()["csrf_token"]

    def post(path, body):
        response = client.post("/api/v1/assistant/" + path, json=body, headers={"Idempotency-Key": str(uuid4())})
        assert response.status_code == 200, response.text
        return response.json()

    assert not client.get("/api/v1/assistant/memories").json()["settings"]["enabled"]
    item = post("memories", {"content": "保留原件，回答先给结论。"})
    pref = client.get("/api/v1/assistant/memory-settings").json()
    assert client.put("/api/v1/assistant/memory-settings", headers={"Idempotency-Key": str(uuid4())}, json={"enabled": True, "suggestions": False, "expected_version": pref["version"]}).status_code == 200
    model = post("connections", {"name": "Synthetic memory probe", "kind": "model", "protocol": "chat_completions",
        "endpoint": "https://synthetic.example/v1", "model": "synthetic", "enabled": True,
        "context_window": 10000, "max_output_tokens": 512, "summary_tokens": 512, "keep_turns": 2})
    conv = post("conversations", {"id": str(uuid4())})
    with transaction() as db:
        for index in range(8):
            db.add(AssistantRun(owner_id=owner, conversation_id=conv["id"], request_key=str(uuid4()), request_hash="probe",
                prompt="合成输入", connection_id=model["id"], connection_version=1, model={"model": "synthetic", "protocol": "chat_completions"},
                modules=[], session_hash="probe", state="completed", created_at=now() - timedelta(minutes=10-index),
                context=[{"role": "user", "content": "保留原件" + "a" * 3200}, {"role": "assistant", "content": "尚未执行"}]))
    run = post("runs", {"conversation_id": conv["id"], "connection_id": model["id"], "modules": [], "prompt": "继续核对"})
    for _ in range(200):
        result = client.get("/api/v1/assistant/runs/" + run["id"]).json()
        if result["state"] in {"completed", "failed", "interrupted"}:
            break
        time.sleep(.025)
    assert result["state"] == "completed", result.get("error")
    with transaction() as db:
        assert db.get(AssistantContext, conv["id"]).covered_ids
        assert {row.purpose for row in db.scalars(select(AssistantUsage).where(AssistantUsage.run_id == run["id"]))} == {"context", "answer"}
        row = db.get(AssistantMemory, item["id"])
        assert "保留原件" not in json.dumps(row.envelope, ensure_ascii=False)
        assert assistant_memory.unseal(owner, "memory", row.id, row.envelope) == "保留原件，回答先给结论。"
    post("memories/batch", {"operation": "delete", "confirm": True, "items": [{"id": item["id"], "expected_version": item["version"]}]})
    assert not client.get("/api/v1/assistant/memories").json()["items"]
    with transaction() as db:
        assert not db.get(AssistantContext, conv["id"]).checkpoint
print(json.dumps({"schema": "0022", "nonempty_adjacent_migration": True, "existing_keys_unchanged": True,
    "restricted_roles_and_default_grants": True, "encrypted_owner_memory_crud": True,
    "automatic_compaction_and_usage": True, "deleted_memory_invalidates_summary": True,
    "live_data_accessed": False}))
