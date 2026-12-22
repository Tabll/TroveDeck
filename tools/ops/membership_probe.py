"""Membership acceptance in a disposable database with production-style app privileges."""
import json
import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from starlette.testclient import TestClient

from knowledgecenter.app import app
from knowledgecenter.cli import create_user
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction, vault_engine
from knowledgecenter.metering import reserve, settle
from knowledgecenter.models import Library, TokenCharge, User
from knowledgecenter.vault import encoded, save_private

assert engine().url.database == "kc_assistant_probe"
Path("/tmp/source").mkdir(exist_ok=True)
save_private(Path("/tmp/machine.json"), {"format_version":1,"machine_key_id":str(uuid4()),"key":encoded(os.urandom(32))})
config=Config("/app/alembic.ini")
command.upgrade(config,"head")
owner=create_user("membership-probe","synthetic-membership-probe-password")
with transaction() as db:
    before=db.execute(text("SELECT to_jsonb(u)-ARRAY['disabled_at','last_login_at','membership_version','legacy_access'] FROM users u WHERE id=:id"),{"id":owner}).scalar_one()
command.downgrade(config,"0019")
command.upgrade(config,"head")
with transaction() as db:
    after=db.execute(text("SELECT to_jsonb(u)-ARRAY['disabled_at','last_login_at','membership_version','legacy_access'] FROM users u WHERE id=:id"),{"id":owner}).scalar_one()
    assert after==before and db.get(User,owner).legacy_access
    for statement in [
        "CREATE ROLE kc_probe_app LOGIN", "CREATE ROLE kc_probe_vault LOGIN",
        "GRANT CONNECT ON DATABASE kc_assistant_probe TO kc_probe_app,kc_probe_vault",
        "GRANT USAGE ON SCHEMA public TO kc_probe_app,kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO kc_probe_app",
        "REVOKE ALL ON SCHEMA vault FROM PUBLIC,kc_probe_app", "REVOKE CREATE ON SCHEMA public FROM PUBLIC",
        "GRANT USAGE ON SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA vault TO kc_probe_vault",
        "GRANT SELECT,INSERT ON public.audit_events,public.idempotency_keys TO kc_probe_vault",
    ]:
        db.execute(text(statement))
settings().database_url="postgresql+psycopg://kc_probe_app@postgres/kc_assistant_probe"
settings().vault_database_url="postgresql+psycopg://kc_probe_vault@postgres/kc_assistant_probe"
engine().dispose()
engine.cache_clear()
vault_engine().dispose()
vault_engine.cache_clear()
settings().environment="test"
with TestClient(app,headers={"Origin":"http://testserver"}) as client:
    result=client.post("/api/v1/auth/login",json={"username":"membership-probe","password":"synthetic-membership-probe-password"})
    assert result.status_code==200
    client.headers["X-CSRF-Token"]=result.json()["csrf_token"]
    def post(path,data):
        result=client.post("/api/v1/"+path,json=data,headers={"Idempotency-Key":str(uuid4())})
        assert result.status_code==200,(path,result.text)
        return result.json()
    post("auth/register",{"username":"member-probe","password":"synthetic-member-probe-password"})
    plan=post("admin/membership/plans",{"name":"Synthetic VIP","limits":{"token_limit":1000,"cycle_days":7,"storage_bytes":100}})
    with transaction() as db:
        member=db.scalar(select(User).where(User.username=="member-probe"))
        member_id=member.id
        assert not member.is_admin and not member.legacy_access
        assert db.scalar(text("SELECT current_user"))=="kc_probe_app"
        assert not db.scalar(text("SELECT has_schema_privilege(current_user,'vault','USAGE')"))
    granted=post("admin/membership/users/"+member_id,{"action":"grant","expected_version":1,"reason":"synthetic runtime acceptance","plan_id":plan["id"],"days":30})
    with transaction() as db:
        reserve(db,member_id,"probe-call","assistant","synthetic",900)
        settle(db,"probe-call",{"input_tokens":500,"output_tokens":100,"cache_read_tokens":200,"total_tokens":600},complete=True)
    renewed=post("admin/membership/users/"+member_id,{"action":"renew","expected_version":2,"reason":"synthetic renewal","days":3})
    assert renewed["tokens"]["used"]==600
    assert granted["entitlement"]["period_start"]==renewed["entitlement"]["period_start"]
    login=client.post("/api/v1/auth/login",json={"username":"member-probe","password":"synthetic-member-probe-password"})
    assert login.status_code==200
    client.headers["X-CSRF-Token"]=login.json()["csrf_token"]
    assert client.get("/api/v1/admin/membership").status_code==403
    assert client.get("/api/v1/membership").json()["tokens"]["confirmed"]==600
    with transaction() as db:
        library=db.scalar(select(Library).where(Library.owner_id==member_id))
        library_id=library.id
        assert db.scalar(select(TokenCharge).where(TokenCharge.owner_id==member_id)).usage["cache_read_tokens"]==200
    result=client.post(f"/api/v1/libraries/{library_id}/upload",files={"file":("quota.txt",b"x"*101)},headers={"Idempotency-Key":str(uuid4())})
    assert result.status_code==409 and result.json()["error"]["code"]=="storage_quota"
print(json.dumps({"schema":"0020","nonempty_adjacent_migration":True,"restricted_app_role":True,"registration_free_nonadmin":True,"admin_only":True,"vip_renewal_preserves_usage":True,"storage_quota_before_write":True,"token_details_preserved":True,"live_data_accessed":False}))
