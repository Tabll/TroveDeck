"""Self-service vault acceptance in a disposable PG with production role separation."""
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
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.models import KeySlot, RecoveryDelivery
from knowledgecenter.vault_ops import recover_vault

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
vault.save_private(Path("/tmp/machine.json"), {"format_version":1,"machine_key_id":str(uuid4()),"key":vault.encoded(os.urandom(32))})
config=Config("/app/alembic.ini")
command.upgrade(config,"0020")
owner=create_user("vault-probe","synthetic-vault-probe-password")
with transaction(vault=True) as db:
    vault.initialize(db,owner,Path("/tmp/original-recovery.json"))
    db.flush()
    before=[(x.id,x.ciphertext) for x in db.scalars(select(KeySlot))]
command.upgrade(config,"head")
with transaction() as db:
    assert [(x.id,x.ciphertext) for x in db.scalars(select(KeySlot))]==before
    for sql in ["CREATE ROLE kc_probe_app LOGIN", "CREATE ROLE kc_probe_vault LOGIN",
        "GRANT CONNECT ON DATABASE kc_assistant_probe TO kc_probe_app,kc_probe_vault",
        "GRANT USAGE ON SCHEMA public TO kc_probe_app,kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_probe_app",
        "REVOKE ALL ON SCHEMA vault FROM PUBLIC,kc_probe_app", "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
        "GRANT USAGE ON SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT ON public.audit_events,public.idempotency_keys TO kc_probe_vault"]:
        db.execute(text(sql))
settings().database_url="postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe"
settings().vault_database_url="postgresql+psycopg://kc_probe_vault@postgres/kc_assistant_probe"
engine().dispose()
engine.cache_clear()
vault_engine().dispose()
vault_engine.cache_clear()
settings().environment="test"
with transaction() as db:
    assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
with transaction(vault=True) as db:
    assert not db.scalar(text("SELECT has_table_privilege(current_user,'public.users','SELECT')"))
with TestClient(app,headers={"Origin":"http://testserver"}) as client:
    registration={"username":"selfservice","password":"synthetic-selfservice-password"}
    for _ in range(2):
        r=client.post("/api/v1/auth/register",json=registration,headers={"Idempotency-Key":"same-registration"})
        assert r.status_code==200,r.text
    r=client.post("/api/v1/auth/login",json=registration)
    assert r.status_code==200,r.text
    client.headers["X-CSRF-Token"]=r.json()["csrf_token"]
    state=client.get("/api/v1/query/secrets_status").json()
    assert state["unlocked"]
    did=state["recovery"]["delivery_id"]
    r=client.post("/api/v1/commands/secrets_create",json={"name":"synthetic","password":"synthetic-vault-content"},headers={"Idempotency-Key":"first-secret"})
    assert r.status_code==200,r.text
    sid=r.json()["id"]
    r=client.post("/api/v1/vault/recovery/download",json={"delivery_id":did,"current_password":registration["password"]})
    assert r.status_code==200,r.text
    vault.save_private(Path("/tmp/downloaded.json"),r.json())
    assert client.post("/api/v1/vault/recovery/confirm",json={"delivery_id":did,"saved":True}).status_code==200
    with transaction(vault=True) as db:
        assert db.get(RecoveryDelivery,did).ciphertext is None
    replacement=Path("/tmp/new-machine.json")
    vault.save_private(replacement,{"format_version":1,"machine_key_id":str(uuid4()),"key":vault.encoded(os.urandom(32))})
    settings().vault_machine_key_file=replacement
    with transaction(vault=True) as db:
        assert recover_vault(db,Path("/tmp/downloaded.json"))["slots_added"]==1
        assert recover_vault(db,Path("/tmp/original-recovery.json"))["slots_added"]==1
    r=client.get("/api/v1/query/secrets_view",params={"params":json.dumps({"secret_id":sid})})
    assert r.status_code==200 and r.json()["password"]=="synthetic-vault-content"
print(json.dumps({"schema":"0021","nonempty_adjacent_migration":True,"existing_keys_unchanged":True,
    "restricted_app_and_vault_roles":True,"registration_idempotent":True,"credential_immediately_usable":True,
    "owner_recovery_download_and_confirm":True,"temporary_delivery_removed":True,"multiuser_independent_recovery":True,
    "live_data_accessed":False}))
