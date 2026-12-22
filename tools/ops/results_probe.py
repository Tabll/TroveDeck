"""0024 to 0025 nonempty migration and split-role acceptance in a disposable database."""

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
from knowledgecenter.actions import invoke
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
command.upgrade(config, "0024")
owner = create_user("results-probe", "synthetic-results-password")
other = create_user("results-other", "synthetic-results-password")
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
command.upgrade(config, "0025")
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
    for table in ("assistant_sources", "assistant_artifacts"):
        assert db.scalar(text("SELECT has_table_privilege(current_user,:table,'SELECT,INSERT,UPDATE,DELETE')"), {"table": table})
with transaction(vault=True) as db:
    assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.assistant_sources','SELECT')"))
    assert keys_before == [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))]


from unittest.mock import patch
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.assistant_tools import internal_tools
from knowledgecenter.models import AssistantRun, AssistantToolCall, AssistantArtifact, ArticleDraft, Todo, TodoList
from sqlalchemy import func

with TestClient(app, headers={"Origin": "http://testserver"}) as client:
    login = client.post("/api/v1/auth/login", json={"username": "results-probe", "password": "synthetic-results-password"})
    login.raise_for_status()
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    def post(path, value):
        result = client.post("/api/v1/assistant/" + path, json=value, headers={"Idempotency-Key": str(uuid4())})
        assert result.status_code == 200, (path, result.text)
        return result.json()
    model = post("connections", {"name": "Synthetic result model", "kind": "model", "protocol": "chat_completions",
        "endpoint": "https://synthetic.example/v1", "model": "synthetic", "api_key": "synthetic-key", "enabled": True})
    conv = post("conversations", {"id": str(uuid4())})
    with patch.object(runtime, "launch", lambda *_: None):
        run = post("runs", {"conversation_id": conv["id"], "connection_id": model["id"], "prompt": "Prepare a reviewed result",
            "modules": ["knowledge", "todos"], "source_scope": {"mode": "documents", "document_ids": [document_id]}, "use_memory": False})
    def tool(name, value):
        with transaction() as db:
            row = db.get(AssistantRun, run["id"])
            tools = internal_tools(row.modules, row.source_scope)
        runtime.save_response(run["id"], {"role": "assistant", "content": "", "tool_calls": [{"id": str(uuid4()), "name": name,
            "arguments": json.dumps(value)}]}, tools, 1)
        with transaction() as db:
            call_id = db.scalar(select(AssistantToolCall.id).where(AssistantToolCall.run_id == run["id"]).order_by(AssistantToolCall.ordinal.desc()).limit(1))
        runtime.internal_call(run["id"], call_id)
        with transaction() as db:
            result = db.get(AssistantToolCall, call_id)
            assert result.state == "completed", result.result
            return result.result
    read = tool("kb_read_article", {"document_id": document_id})
    source = client.get("/api/v1/assistant/sources/" + read["source_id"])
    assert source.status_code == 200 and source.json()["text"] == raw.decode()
    result = tool("assistant_propose_document", {"title": "Reviewed draft", "body": "Updated text.", "format": "text",
        "document_id": document_id, "expected_hash": checksum, "expected_version": read["lifecycle_version"], "source_ids": [read["source_id"]]})
    artifact = client.get("/api/v1/assistant/artifacts/" + result["artifact_id"]).json()
    assert artifact["diff"]["blocks"] and artifact["state"] == "proposed"
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(ArticleDraft)) == 0
        from knowledgecenter.assistant_artifacts import owned
        try:
            owned(db, Actor(other, "other", admin=True), artifact["id"])
        except Problem as error:
            assert error.status == 404
        else:
            raise AssertionError("Cross-account result disclosed")
    data = {"operation": "draft", "confirmed": True, "expected_version": artifact["version"], "fingerprint": artifact["fingerprint"], "library_id": library_id}
    adopted = post("artifacts/" + artifact["id"] + "/decision", data)
    assert post("artifacts/" + artifact["id"] + "/decision", data) == adopted
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(ArticleDraft)) == 1
        assert db.get(Document, document_id).content_hash == checksum
    result = tool("assistant_propose_todos", {"items": [{"title": "Review source", "source_ids": [read["source_id"]]}, {"title": "Do not create"}]})
    artifact = client.get("/api/v1/assistant/artifacts/" + result["artifact_id"]).json()
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(Todo)) == 0
        list_id = db.scalar(select(TodoList.id).where(TodoList.owner_id == owner))
    data = {"operation": "todos", "confirmed": True, "expected_version": artifact["version"], "fingerprint": artifact["fingerprint"], "list_id": list_id, "selected": [0]}
    adopted = post("artifacts/" + artifact["id"] + "/decision", data)
    assert len(adopted["receipt"]["todo_ids"]) == 1
    assert post("artifacts/" + artifact["id"] + "/decision", data) == adopted
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(Todo)) == 1
        assert db.scalar(select(func.count()).select_from(AssistantArtifact)) == 2

print(json.dumps({"schema_from": "0024", "schema_to": "0025", "nonempty_migration": True,
    "old_document_and_keys_unchanged": True, "role_split": True, "source_and_result_owner_isolation": True,
    "actual_source_version_verified": True, "draft_adoption_and_diff": True,
    "confirmed_selection_and_retry_receipt": True, "actual_models_called": False}))
