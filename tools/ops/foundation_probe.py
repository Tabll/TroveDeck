"""0022→0023 nonempty migration and real split-role acceptance, isolated DB only."""

import asyncio
import json
import os
import time
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image
from sqlalchemy import select, text
from starlette.testclient import TestClient

from knowledgecenter import assistant_config, assistant_providers, vault
from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import AssistantConnection, KeySlot, User, now

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
vault.save_private(Path("/tmp/machine.json"), {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))})
config = Config("/app/alembic.ini")
command.upgrade(config, "0022")
owner = create_user("foundation-probe", "synthetic-foundation-password")
other = create_user("foundation-other", "synthetic-foundation-password")
connection_id = str(uuid4())
with transaction(vault=True) as db:
    vault.initialize(db, owner, Path("/tmp/recovery.json"))
    value = vault.get_vault(db, Actor(owner, owner, admin=True))
    nonce = os.urandom(12)
    ciphertext = AESGCM(vault.unlock(db, value, value.key_id)).encrypt(nonce,
        b'{"api_key":"synthetic-private-token"}', vault.aad("assistant", connection_id, value.id, value.key_id))
    db.execute(text("""INSERT INTO vault.assistant_connections
        (id,kind,name,protocol,endpoint,enabled,version,config,vault_id,key_id,nonce,ciphertext,updated_at)
        VALUES (:id,'mcp','Old external','streamable_http','https://synthetic.example/mcp',true,1,'{}',:vault,:key,:nonce,:ciphertext,:updated)"""),
        {"id": connection_id, "vault": value.id, "key": value.key_id, "nonce": nonce, "ciphertext": ciphertext, "updated": now()})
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
command.upgrade(config, "0023")
settings().database_url = "postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe"
settings().vault_database_url = "postgresql+psycopg://kc_probe_vault@postgres/kc_assistant_probe"
engine().dispose()
engine.cache_clear()
vault_engine().dispose()
vault_engine.cache_clear()
settings().environment = "test"
with transaction() as db:
    assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
    assert db.scalar(text("SELECT has_table_privilege(current_user,'assistant_service_policies','INSERT')"))
with transaction(vault=True) as db:
    assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.assistant_runs','SELECT')"))
    assert before == [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))]
    row = db.get(AssistantConnection, connection_id)
    assert (row.owner_id, row.visibility, row.version, row.ciphertext) == (owner, "private", 2, ciphertext)
assert assistant_config.get_connection(connection_id, owner_id=owner)["api_key"] == "synthetic-private-token"
try:
    assistant_config.get_connection(connection_id, owner_id=other)
except Problem as error:
    assert error.status == 404
else:
    raise AssertionError("Foreign private connection was exposed")


async def stream(conn, history, tools, effort, accumulator):
    assert not tools and history[0]["content"].startswith("KC_CAP_TEXT")
    for item in [
        {"choices": [{"index": 0, "delta": {"content": "KC_OK"}, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 20}},
    ]:
        for event in accumulator.feed(item):
            yield event
        await asyncio.sleep(.001)


assistant_providers.stream_model = stream
with TestClient(app, headers={"Origin": "http://testserver"}) as client:
    login = client.post("/api/v1/auth/login", json={"username": "foundation-probe", "password": "synthetic-foundation-password"})
    assert login.status_code == 200
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]

    def post(path, body):
        response = client.post("/api/v1/assistant/" + path, json=body, headers={"Idempotency-Key": str(uuid4())})
        assert response.status_code == 200, response.text
        return response.json()

    model = post("connections", {"name": "Synthetic", "kind": "model", "protocol": "chat_completions",
        "endpoint": "https://synthetic.example/v1", "model": "synthetic", "enabled": True, "supports_images": True})
    conv = post("conversations", {"id": str(uuid4())})
    run = post("runs", {"conversation_id": conv["id"], "connection_id": model["id"], "modules": [],
        "prompt": "Synthetic probe", "probe": True, "capability_checks": ["text"]})
    for _ in range(200):
        result = client.get("/api/v1/assistant/runs/" + run["id"]).json()
        if result["state"] in {"completed", "failed"}:
            break
        time.sleep(.025)
    assert result["state"] == "completed", result.get("error")
    assert result["capability_report"]["checks"]["text"]["state"] == "passed"
    assert result["usage"][0]["reservation"]["total_tokens"] > 120
    report = client.get("/api/v1/assistant/operations").json()
    assert report["states"]["completed"] == 1 and report["models"][0]["total_tokens"] == 120
    buffer = BytesIO()
    Image.new("RGB", (32, 32), "red").save(buffer, "PNG")
    raw = buffer.getvalue()
    image = client.put("/api/v1/assistant/images/" + str(uuid4()), content=raw).json()
    assert client.get("/api/v1/assistant/attachments").json()["bytes"] == image["size"]
    from knowledgecenter.membership import FREE_ID, Limits, defaults
    from knowledgecenter.models import MembershipPlan
    with transaction() as db:
        defaults(db)
        db.get(User, owner).legacy_access = False
        db.get(MembershipPlan, FREE_ID).limits = Limits(assistant_storage_bytes=0).model_dump(mode="json")
    assert client.put("/api/v1/assistant/images/" + str(uuid4()), content=raw).status_code == 409
    assert client.delete("/api/v1/assistant/images/" + image["id"]).status_code == 200
    assert client.get("/api/v1/assistant/attachments").json()["bytes"] == 0
print(json.dumps({"schema": "0023", "nonempty_adjacent_migration": True, "existing_keys_unchanged": True,
    "restricted_roles_and_default_grants": True, "private_mcp_owner_fence": True,
    "image_reservations_and_attachment_quota": True, "capability_report_and_monitoring": True,
    "live_data_accessed": False}))
