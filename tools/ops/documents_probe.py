"""0023 to 0024 nonempty migration and split-role acceptance in a disposable database."""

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
command.upgrade(config, "0023")
owner = create_user("documents-probe", "synthetic-documents-password")
other = create_user("documents-other", "synthetic-documents-password")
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
        byte_size=len(raw), status="ready", search_enabled=False, favorite=True, labels=["retained"])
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
command.upgrade(config, "0024")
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
    for table in ("article_drafts", "document_versions"):
        assert db.scalar(text("SELECT has_table_privilege(current_user,:table,'SELECT,INSERT,UPDATE,DELETE')"), {"table": table})
with transaction(vault=True) as db:
    assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.article_drafts','SELECT')"))
    assert keys_before == [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))]

with TestClient(app, headers={"Origin": "http://testserver"}) as client:
    login = client.post("/api/v1/auth/login", json={"username": "documents-probe", "password": "synthetic-documents-password"})
    login.raise_for_status()
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    def write(name, payload):
        response = client.post("/api/v1/commands/" + name, json=payload, headers={"Idempotency-Key": str(uuid4())})
        assert response.status_code == 200, (name, response.text)
        return response.json()
    def read(name, payload=None):
        response = client.post("/api/v1/query/" + name, json=payload or {})
        assert response.status_code == 200, (name, response.text)
        return response.json()
    legacy = read("kb_list_source_versions", {"document_id": document_id})["items"][0]["id"]
    doc = read("kb_read_article", {"document_id": document_id})
    working = write("article_save_draft", {"draft_id": str(uuid4()), "account_id": owner, "expected_version": 0,
        "library_id": library_id, "document_id": doc["id"], "title": "Published after migration", "body": "New reviewed content.",
        "format": "text", "base_hash": doc["content_hash"], "base_version": doc["lifecycle_version"]})
    assert read("kb_read_article", {"document_id": document_id})["body"] == raw.decode()
    with transaction() as db:
        for foreign in (Actor(other, "foreign", admin=True), Actor(owner, "bot", kind="ai", scopes={"kb:read": [library_id]})):
            try:
                invoke(db, foreign, "article_read_draft", {"draft_id": working["id"], "account_id": foreign.user_id})
            except Problem as error:
                assert error.status in (403, 404)
            else:
                raise AssertionError("Private draft isolation failed")
    published = write("kb_publish_draft", {"draft_id": working["id"], "account_id": owner, "expected_version": working["version"]})["document"]
    assert read("article_list_drafts")["total"] == 0
    difference = read("kb_compare_source_versions", {"document_id": document_id, "before": legacy})
    assert difference["content_changed"] and difference["supported"]
    restored = write("kb_restore_source_version", {"document_id": document_id, "version_id": legacy,
        "expected_hash": published["content_hash"], "expected_version": published["lifecycle_version"], "confirmed": True})
    assert restored["favorite"] and restored["labels"] == ["retained"] and not restored["search_enabled"]
    assert read("kb_read_article", {"document_id": document_id})["body"] == raw.decode()
    assert read("kb_list_source_versions", {"document_id": document_id})["total"] == 3
    download = client.get(f"/api/v1/documents/{document_id}/original", params={"source_version": legacy})
    assert download.content == raw and "attachment" in download.headers["content-disposition"]

print(json.dumps({"schema_from": "0023", "schema_to": "0024", "nonempty_migration": True,
    "old_document_and_keys_unchanged": True, "role_split": True, "draft_owner_isolation": True,
    "publish_and_compare": True, "legacy_restore": True, "workspace_metadata_preserved": True,
    "actual_models_called": False}))
