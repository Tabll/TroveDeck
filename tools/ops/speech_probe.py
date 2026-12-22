"""0026 to 0027 nonempty migration and split-role acceptance in a disposable database."""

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
from knowledgecenter.common import Actor
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import Document, DocumentContentUsage, KeySlot, Library, Revision
from knowledgecenter.storage import archive, current, library_key

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
vault.save_private(Path("/tmp/machine.json"), {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))})
config = Config("/app/alembic.ini")
command.upgrade(config, "0026")
owner = create_user("speech-probe", "synthetic-speech-password")
other = create_user("speech-other", "synthetic-speech-password")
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
command.upgrade(config, "0027")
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
    for table in ("speech_charges", "web_tool_charges"):
        assert db.scalar(text("SELECT has_table_privilege(current_user,:table,'SELECT,INSERT,UPDATE,DELETE')"), {"table": table})
with transaction(vault=True) as db:
    assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.speech_charges','SELECT')"))
    assert keys_before == [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))]


from unittest.mock import patch

import httpx

from knowledgecenter import assistant_speech as speech
from knowledgecenter import membership
from knowledgecenter import speech_metering as meter
from knowledgecenter.models import MembershipPlan, SpeechCharge, User

with transaction() as db:
    db.get(User, owner).legacy_access = False
    membership.defaults(db)
    plan = db.get(MembershipPlan, membership.FREE_ID)
    plan.limits = {**plan.limits, "asr_seconds_limit": 1}

with TestClient(app, headers={"Origin": "http://testserver"}) as client:
    login = client.post("/api/v1/auth/login", json={"username": "speech-probe", "password": "synthetic-speech-password"})
    login.raise_for_status()
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    result = client.post("/api/v1/assistant/connections", json={"name": "Synthetic ASR", "kind": "speech", "protocol": "deepseek_asr",
        "endpoint": "https://speech.example/v1", "api_key": "synthetic-speech-key", "enabled": True}, headers={"Idempotency-Key": str(uuid4())})
    assert result.status_code == 200, result.text
    public = result.json()
    request_id = str(uuid4())
    def upload(identity):
        return client.put("/api/v1/assistant/speech/" + identity, params={"connection_id": public["id"], "version": 1},
            content=speech.silence(), headers={"Content-Type": "audio/wav"})
    calls = []
    async def resolve(*_):
        return "93.184.216.34"
    def handle(request):
        calls.append(request)
        assert str(request.url) == "https://speech.example/v1/tools/asr"
        assert speech.silence() in request.content
        return httpx.Response(200, json={"request_id": "synthetic-speech", "text": "合成隔离验收文字", "duration_ms": 1000})
    with patch.object(speech, "resolve_endpoint", resolve), patch.object(speech, "pinned_transport", lambda *_a, **_k: httpx.MockTransport(handle)):
        response = upload(request_id)
        assert response.status_code == 200, response.text
        assert response.json()["charged_seconds"] == 1 and response.json()["text"] == "合成隔离验收文字"
        assert upload(request_id).json()["text"] == response.json()["text"] and len(calls) == 1
        assert upload(str(uuid4())).status_code == 403 and len(calls) == 1
    usage = client.get("/api/v1/admin/speech/usage")
    assert usage.status_code == 200 and "合成隔离验收文字" not in usage.text
    assert client.get("/api/v1/membership").json()["speech"]["used"] == 1
    with transaction() as db:
        assert db.get(SpeechCharge, request_id).source_hash == hashlib.sha256(speech.silence()).hexdigest()
        meter.fence(db, restored=True)
        assert db.get(SpeechCharge, request_id).result_text is None
    client.cookies.clear()
    login = client.post("/api/v1/auth/login", json={"username": "speech-other", "password": "synthetic-speech-password"})
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    assert client.get("/api/v1/assistant/speech/" + request_id).status_code == 404
    assert client.get("/api/v1/assistant/speech/recent").json()["items"] == []

print(json.dumps({"schema_from": "0026", "schema_to": "0027", "nonempty_migration": True,
    "old_document_and_keys_unchanged": True, "role_split": True, "speech_quota_enforced": True,
    "owner_isolation": True, "idempotent_transcription": True, "restored_cache_cleared": True,
    "actual_provider_called": False}))
