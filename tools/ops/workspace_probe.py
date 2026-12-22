"""Document workspace acceptance with production-style roles in a disposable database."""

import json
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from starlette.testclient import TestClient

from knowledgecenter.actions import invoke
from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction
from knowledgecenter.models import Library

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
config = Config("/app/alembic.ini")
command.upgrade(config, "head")
owner = create_user("workspace-probe", "synthetic-workspace-probe-password")
actor = Actor(owner, "user:" + owner)
with transaction() as db:
    library = db.scalar(select(Library).where(Library.owner_id == owner))
    library_id = library.id
    original = invoke(db, actor, "kb_create_article", {"library_id": library_id, "title": "Existing document", "body": "<p>Original content retained across migration.</p>"}, str(uuid4()))
    before = db.execute(text("SELECT to_jsonb(d) - ARRAY['parent_id','favorite','labels','search_enabled'] FROM documents d WHERE id=:id"), {"id": original["id"]}).scalar_one()
# Exercise the adjacent migration with actual nonempty rows, before role separation.
command.downgrade(config, "0016")
command.upgrade(config, "0017")
with transaction() as db:
    after = db.execute(text("SELECT to_jsonb(d) - ARRAY['parent_id','favorite','labels','search_enabled'] FROM documents d WHERE id=:id"), {"id": original["id"]}).scalar_one()
    assert before == after
    for statement in [
        "CREATE ROLE kc_probe_app LOGIN",
        "GRANT CONNECT ON DATABASE kc_assistant_probe TO kc_probe_app",
        "GRANT USAGE ON SCHEMA public TO kc_probe_app",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_probe_app",
        "REVOKE ALL ON SCHEMA vault FROM PUBLIC,kc_probe_app",
        "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
    ]:
        db.execute(text(statement))
settings().database_url = "postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe"
engine().dispose()
engine.cache_clear()
settings().environment = "test"
settings().worker_token_file = Path("/tmp/worker-token")
settings().worker_token_file.write_text("synthetic-workspace-worker")

with TestClient(app, headers={"Origin": "http://testserver"}) as client:
    login = client.post("/api/v1/auth/login", json={"username": "workspace-probe", "password": "synthetic-workspace-probe-password"})
    login.raise_for_status()
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]

    def write(name, payload):
        result = client.post("/api/v1/commands/" + name, json=payload, headers={"Idempotency-Key": str(uuid4())})
        assert result.status_code == 200, (name, result.text)
        return result.json()

    def read(name, payload=None):
        result = client.post("/api/v1/query/" + name, json=payload or {})
        assert result.status_code == 200, (name, result.text)
        return result.json()

    def version(doc):
        return {"document_id": doc["id"], "expected_version": doc["lifecycle_version"], "expected_hash": doc["content_hash"]}

    doc = read("kb_read_article", {"document_id": original["id"]})
    assert doc["search_enabled"] and not doc["favorite"] and doc["parent_id"] is None and doc["labels"] == []
    content = client.get(f"/api/v1/documents/{doc['id']}/original").content
    private = write("kb_update_document", {**version(doc), "search_enabled": False, "favorite": True, "labels": ["guide"]})
    child = write("kb_create_article", {"library_id": library_id, "title": "Child page", "parent_id": doc["id"], "body": "<h2>Child</h2><p>Readable without a model.</p>", "search_enabled": False})
    assert read("kb_document_navigation", {"document_id": child["id"]})["ancestors"][0]["id"] == doc["id"]
    assert read("kb_list_documents", {"favorite": True, "label": "guide"})["items"][0]["id"] == doc["id"]
    assert read("kb_list_documents", {"search_enabled": False})["total"] == 2
    assert client.get(f"/api/v1/documents/{doc['id']}/original").content == content
    assert "Original content" in read("kb_read_article", {"document_id": doc["id"]})["body"]
    with transaction() as db:
        bot = Actor(owner, "synthetic-mcp", kind="ai", scopes={"kb:read": [library_id]})
        assistant = Actor(owner, "synthetic-assistant", kind="assistant", scopes={"kb:read": [library_id]}, delegated_action="kb_list_documents")
        assert invoke(db, assistant, "kb_list_documents", {})["total"] == 0
        try:
            invoke(db, bot, "kb_read_document", {"document_id": doc["id"]})
        except Problem as error:
            assert error.status == 404
        else:
            raise AssertionError("MCP read crossed retrieval policy")
    trashed = write("kb_trash_document", version(private))
    assert read("kb_list_document_children", {"library_id": library_id})["items"][0]["id"] == child["id"]
    restored = write("kb_restore_document", version(trashed))
    assert not restored["search_enabled"]
    assert read("kb_document_navigation", {"document_id": child["id"]})["ancestors"][0]["id"] == doc["id"]
    # Reading-only tasks must be claimable even when the model has never been started.
    with transaction() as db:
        db.get(Library, library_id).online = True
    claim = client.post("/internal/v1/jobs/claim", json={}, headers={"Authorization": "Bearer synthetic-workspace-worker"})
    assert claim.status_code == 200 and claim.json()["job"]["embedding"]["index_enabled"] is False
    assert read("kb_workspace_summary", {"library_id": library_id})["total"] == 2

print(json.dumps({"schema": "0017", "nonempty_adjacent_migration": True, "existing_document_defaults_preserved": True, "restricted_role_organization": True, "parent_trash_restore": True, "human_original_readback": True, "machine_read_denied": True, "model_free_job_claim": True}))
