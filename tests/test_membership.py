from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from knowledgecenter import membership as m
from knowledgecenter.common import Problem
from knowledgecenter.db import transaction
from knowledgecenter.metering import reserve, settle
from knowledgecenter.models import (
    CommercialSettings,
    DocumentContentUsage,
    Library,
    MembershipPlan,
    TokenCharge,
    User,
    now,
)


def post(client, path, data, key=None, method="post"):
    return getattr(client, method)("/api/v1/" + path, json=data, headers={"Idempotency-Key": key or str(uuid4())})


def free(db, user, **limits):
    m.defaults(db)
    db.get(User, user).legacy_access = False
    db.get(MembershipPlan, m.FREE_ID).limits = m.Limits(**limits).model_dump(mode="json")


def test_registration_free_nonadmin_idempotent(client, user):
    payload = {"username": "New.Member", "password": "synthetic-member-password"}
    key = str(uuid4())
    response = post(client, "auth/register", payload, key)
    assert response.status_code == 200, response.text
    assert post(client, "auth/register", payload, key).json() == response.json()
    assert post(client, "auth/register", {**payload, "password": "different-test-password"}, key).status_code == 409
    with transaction() as db:
        member = db.scalar(select(User).where(User.username == "new.member"))
        assert not member.is_admin and not member.legacy_access
        assert m.member_summary(db, member)["entitlement"]["kind"] == "free"
        assert db.scalar(select(func.count()).select_from(Library).where(Library.owner_id == member.id)) == 1
    assert post(client, "auth/register", {**payload, "is_admin": True}).status_code == 422
    assert post(client, "auth/register", {**payload, "username": "NEW.MEMBER"}).status_code == 409
    assert client.post("/api/v1/auth/login", json={**payload, "username": "new.member"}).status_code == 200
    assert client.get("/api/v1/admin/membership").status_code == 403
    assert client.get("/api/v1/membership").json()["entitlement"]["kind"] == "free"


def test_registration_switch_cap_origin(client, user):
    with transaction() as db:
        m.defaults(db)
        db.get(CommercialSettings, "global").daily_registration_limit = 0
    data = {"username": "another", "password": "synthetic-member-password"}
    assert post(client, "auth/register", data).status_code == 429
    with transaction() as db:
        db.get(CommercialSettings, "global").registration_enabled = False
    assert client.get("/api/v1/auth/registration").json()["enabled"] is False
    assert post(client, "auth/register", data).status_code == 403
    assert client.post("/api/v1/auth/register", json=data, headers={"Origin": "https://evil.example"}).status_code == 403


def test_grants_snapshot_renew_expire_and_versions(client, user):
    plan = post(client, "admin/membership/plans", {"name": "VIP", "limits": {"token_limit": 12000}}).json()
    assert plan["version"] == 1
    payload = {"action": "grant", "expected_version": 1, "reason": "合成手动开通", "plan_id": plan["id"], "days": 30}
    r = post(client, f"admin/membership/users/{user}", payload)
    assert r.status_code == 200, r.text
    assert r.json()["entitlement"]["kind"] == "vip"
    before = r.json()["entitlement"]
    assert post(client, f"admin/membership/users/{user}", payload).status_code == 409
    edited = post(client, "admin/membership/plans/" + plan["id"], {"name": "VIP revised", "limits": {"token_limit": 500}, "expected_version": 1}, method="put")
    assert edited.status_code == 200
    assert client.get("/api/v1/membership").json()["entitlement"]["limits"]["token_limit"] == 12000
    renew = post(client, f"admin/membership/users/{user}", {"action": "renew", "expected_version": 2, "reason": "合成会员续期", "days": 15})
    assert renew.status_code == 200
    assert renew.json()["entitlement"]["period_start"] == before["period_start"]
    with transaction() as db:
        grant = m.current_grant(db, user)
        grant.expires_at = now() - timedelta(seconds=1)
    assert client.get("/api/v1/membership").json()["entitlement"]["kind"] == "free"
    assert post(client, f"admin/membership/users/{user}", {"action": "renew", "expected_version": 3, "reason": "过期不可续期"}).status_code == 409


def test_disabled_account_and_admin_protection(client, user):
    r = post(client, f"admin/membership/users/{user}", {"action": "disable", "expected_version": 1, "reason": "测试停用本人"})
    assert r.status_code == 409
    post(client, "auth/register", {"username": "blocked", "password": "synthetic-blocked-password"})
    with transaction() as db:
        uid = db.scalar(select(User.id).where(User.username == "blocked"))
    assert post(client, f"admin/membership/users/{uid}", {"action": "disable", "expected_version": 1, "reason": "测试停用账户"}).status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "blocked", "password": "synthetic-blocked-password"}).status_code == 403
    assert post(client, f"admin/membership/users/{uid}", {"action": "enable", "expected_version": 2, "reason": "测试启用账户"}).status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "blocked", "password": "synthetic-blocked-password"}).status_code == 200


def test_reserve_settle_unknown_and_no_double_charge(user):
    with transaction() as db:
        free(db, user, token_limit=100)
        reserve(db, user, "one", "test", "synthetic", 80)
    with transaction() as db:
        with pytest.raises(Problem, match="需安全预占"):
            reserve(db, user, "two", "test", "synthetic", 21)
    with transaction() as db:
        settle(db, "one", {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "cache_read_tokens": 8}, complete=True)
        settle(db, "one", {"total_tokens": 90}, complete=True)
        assert m.member_summary(db, db.get(User, user))["tokens"]["used"] == 15
        reserve(db, user, "two", "test", "synthetic", 85)
    with transaction() as db:
        settle(db, "two", {}, complete=False)
        totals = m.member_summary(db, db.get(User, user))["tokens"]
        assert totals["used"] == 100 and totals["held"] == 85 and totals["unresolved"] == 1
        with pytest.raises(Problem, match="不能自动重放"):
            reserve(db, user, "two", "test", "synthetic", 1)


def test_cycle_reset_keeps_late_settlement_in_old_period(user):
    with transaction() as db:
        free(db, user, token_limit=100, cycle_days=1)
        db.get(User, user).created_at = now() - timedelta(days=2, minutes=10)
        reserve(db, user, "old", "test", "model", 80)
        row = db.scalar(select(TokenCharge).where(TokenCharge.reference == "old"))
        row.created_at = now() - timedelta(days=1)
    with transaction() as db:
        settle(db, "old", {"total_tokens": 70}, complete=True)
        assert m.member_summary(db, db.get(User, user))["tokens"]["used"] == 0
        reserve(db, user, "new", "test", "model", 100)


def test_unknown_charge_reconcile_admin_version_and_history(client, user):
    with transaction() as db:
        cid = reserve(db, user, "unknown", "test", "model", 100)
        settle(db, "unknown", {}, complete=False)
    payload = {"expected_version": 2, "actual_tokens": 25, "reason": "供应商账单核对为25"}
    r = post(client, f"admin/membership/charges/{cid}/reconcile", payload)
    assert r.status_code == 200, r.text
    assert r.json()["charged_tokens"] == 25 and r.json()["state"] == "adjusted"
    assert post(client, f"admin/membership/charges/{cid}/reconcile", payload).status_code == 409
    with transaction() as db:
        settle(db, "unknown", {"total_tokens": 80}, complete=True)
        assert db.get(TokenCharge, cid).charged_tokens == 25


def test_storage_counts_history_and_trash(user):
    from knowledgecenter.knowledge import ingest_path
    with transaction() as db:
        free(db, user, storage_bytes=12, document_limit=2)
        library = db.scalar(select(Library).where(Library.owner_id == user))
        doc = ingest_path(db, library, "test.txt", "a" * 64, 5)
        ingest_path(db, library, "test.txt", "b" * 64, 6)
        assert m.storage_totals(db, user)["bytes"] == 11
        ingest_path(db, library, "test.txt", "b" * 64, 6)
        assert m.storage_totals(db, user)["bytes"] == 11
        doc.trashed_at = now()
    with transaction() as db:
        assert m.storage_totals(db, user)["bytes"] == 11
        library = db.scalar(select(Library).where(Library.owner_id == user))
        with pytest.raises(Problem, match="空间不足"):
            ingest_path(db, library, "other.txt", "c" * 64, 2)


def test_unknown_storage_and_model_allowlist(user):
    from knowledgecenter.knowledge import ingest_path
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == user))
        doc = ingest_path(db, library, "test.txt", "d" * 64, 5)
        db.add(DocumentContentUsage(document_id=doc.id, content_hash="e" * 64))
        free(db, user, allowed_models=[])
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == user))
        with pytest.raises(Problem, match="尚待核对"):
            m.check_document(db, library, "new.txt", "f" * 64, 5)
        with pytest.raises(Problem, match="不包含"):
            m.check_model(db, user, str(uuid4()))


def test_same_user_concurrent_reservations_never_exceed_limit(user):
    from concurrent.futures import ThreadPoolExecutor
    with transaction() as db:
        free(db, user, token_limit=100)
    def attempt(i):
        try:
            with transaction() as db:
                reserve(db, user, "concurrent:" + str(i), "test", "model", 60)
            return True
        except Problem as error:
            assert error.code == "token_quota"
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1


def test_nonadmin_cannot_replay_admin_result(client, user):
    key = str(uuid4())
    payload = {"name": "VIP", "limits": {}}
    assert post(client, "admin/membership/plans", payload, key).status_code == 200
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert post(client, "admin/membership/plans", payload, key).status_code == 403


def test_cloud_metering_survives_outer_transaction_rollback(user, monkeypatch):
    import asyncio

    from knowledgecenter import embedding_provider
    from knowledgecenter.metering import cloud_call
    calls = []
    async def upstream(config, secret, items, purpose):
        calls.append(items)
        return {"vectors": [{"dense": [1.0]}], "usage": {"input_tokens": 7, "total_tokens": 7}}
    monkeypatch.setattr(embedding_provider, "cloud_embed", upstream)
    with pytest.raises(RuntimeError), transaction():
        asyncio.run(cloud_call(user, {"model":"synthetic"}, "synthetic", [{"text":"hello"}], "query", reference="outer-rollback"))
        raise RuntimeError("rollback unrelated query work")
    with transaction() as db:
        charge = db.scalar(select(TokenCharge).where(TokenCharge.reference == "outer-rollback"))
        assert charge.state == "settled" and charge.charged_tokens == 7
    with transaction() as db:
        free(db, user, token_limit=8)
    with pytest.raises(Problem, match="需安全预占"):
        asyncio.run(cloud_call(user, {"model":"synthetic"}, "synthetic", [{"text":"hello"}], "query"))
    assert len(calls) == 1


def test_cloud_timeout_holds_reservation_and_replay_is_blocked(user, monkeypatch):
    import asyncio

    from knowledgecenter import embedding_provider
    from knowledgecenter.metering import cloud_call
    calls = []
    async def upstream(*args):
        calls.append(1)
        raise TimeoutError("synthetic")
    monkeypatch.setattr(embedding_provider, "cloud_embed", upstream)
    with pytest.raises(TimeoutError):
        asyncio.run(cloud_call(user, {"model":"synthetic"}, "synthetic", [{"text":"hello"}], "query", reference="unknown-cloud"))
    with transaction() as db:
        row = db.scalar(select(TokenCharge).where(TokenCharge.reference == "unknown-cloud"))
        assert row.state == "unknown" and row.charged_tokens == row.reserved_tokens > 0
    with pytest.raises(Problem, match="不能自动重放"):
        asyncio.run(cloud_call(user, {"model":"synthetic"}, "synthetic", [{"text":"hello"}], "query", reference="unknown-cloud"))
    assert calls == [1]


def test_upload_quota_rejects_before_original_write(client, user):
    from knowledgecenter.storage import current, library_key
    with transaction() as db:
        free(db, user, storage_bytes=10)
        library = db.scalar(select(Library).where(Library.owner_id == user))
        lid = library.id
    result = client.post(f"/api/v1/libraries/{lid}/upload",files={"file":("quota.txt",b"x"*11)},headers={"Idempotency-Key":str(uuid4())})
    assert result.status_code == 409 and result.json()["error"]["code"] == "storage_quota"
    with transaction() as db:
        library = db.get(Library,lid)
        assert current(db).read(library_key(library,"quota.txt"),missing=True) is None
        assert m.storage_totals(db,user)["bytes"] == 0


def test_expiry_keeps_old_data_readable_and_blocks_growth(user):
    from knowledgecenter.knowledge import ingest_path
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == user))
        ingest_path(db,library,"legacy.txt","8"*64,1000)
        free(db,user,storage_bytes=100)
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == user))
        assert m.storage_totals(db,user)["bytes"] == 1000
        m.check_document(db,library,"legacy.txt","8"*64,1000)
        with pytest.raises(Problem):
            m.check_document(db,library,"other.txt","9"*64,1)


def test_reconcile_history_uses_verified_original_bytes(user):
    import hashlib

    from knowledgecenter.common import Actor
    from knowledgecenter.knowledge import ingest_path
    from knowledgecenter.storage import archive
    raw=b"old synthetic version"
    checksum=hashlib.sha256(raw).hexdigest()
    with transaction() as db:
        library=db.scalar(select(Library).where(Library.owner_id==user))
        doc=ingest_path(db,library,"article.txt","1"*64,10)
        archive(db,library,raw,checksum)
        db.add(DocumentContentUsage(document_id=doc.id,content_hash=checksum))
    with transaction() as db:
        result=m.reconcile_storage(db,Actor(user,"user:"+user,admin=True),user)
        assert result["updated"]==1 and result["storage"]["bytes"]==10+len(raw)
        assert result["storage"]["unknown_versions"]==0


def test_purged_document_releases_content_accounting(user):
    from knowledgecenter.knowledge import ingest_path
    with transaction() as db:
        library=db.scalar(select(Library).where(Library.owner_id==user))
        doc=ingest_path(db,library,"article.txt","1"*64,10)
        # This mirrors the final FK cascade after actual file/index purge completes.
        from sqlalchemy import delete

        from knowledgecenter.models import Job
        db.execute(delete(Job).where(Job.document_id==doc.id))
        db.delete(doc)
    with transaction() as db:
        assert m.storage_totals(db,user)["bytes"]==0


def test_restart_marks_holds_unknown_without_clearing_usage(user):
    from knowledgecenter.metering import fence_reservations
    with transaction() as db:
        reserve(db,user,"restart","test","model",100)
    fence_reservations()
    with transaction() as db:
        row=db.scalar(select(TokenCharge).where(TokenCharge.reference=="restart"))
        assert row.state=="unknown" and row.charged_tokens==100


def test_assistant_call_settles_into_member_ledger_and_limit_blocks_network(client, user, monkeypatch):
    from test_assistant import begin, connection, response, scripted, wait_run
    requests=scripted(monkeypatch,[response("合成结算测试")])
    model=connection(client)
    with transaction() as db:
        free(db,user,token_limit=100000)
    run=begin(client,model)
    assert wait_run(client,run["id"])["state"]=="completed"
    with transaction() as db:
        row=db.scalar(select(TokenCharge).where(TokenCharge.owner_id==user))
        assert row.state=="settled" and row.charged_tokens==row.usage["total_tokens"]
        assert row.usage["cache_read_tokens"]==30
        free(db,user,token_limit=row.charged_tokens)
    blocked=begin(client,model,prompt="应当被额度拦截")
    assert wait_run(client,blocked["id"])["state"]=="failed"
    assert len(requests)==1


def test_membership_migration_preserves_existing_identity_and_prevents_data_loss(user):
    from alembic import command as migration
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import text
    with transaction() as db:
        before=db.get(User,user).password_hash
    migration.downgrade(Config("alembic.ini"),"0019")
    migration.upgrade(Config("alembic.ini"),"head")
    with transaction() as db:
        account=db.get(User,user)
        assert account.password_hash==before and account.legacy_access and account.is_admin
        reserve(db,user,"migration-guard","test","model",1)
    with pytest.raises(RuntimeError,match="checkpoint"):
        migration.downgrade(Config("alembic.ini"),"0019")
    with transaction() as db:
        assert db.execute(text("SELECT version_num FROM alembic_version")).scalar()==ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()


def test_storage_calibration_cursor_moves_past_unavailable_versions(user, monkeypatch):
    from knowledgecenter import storage
    from knowledgecenter.common import Actor
    from knowledgecenter.knowledge import ingest_path
    with transaction() as db:
        library=db.scalar(select(Library).where(Library.owner_id==user))
        doc=ingest_path(db,library,"versions.txt","f"*64,10)
        for i in range(1,27):
            db.add(DocumentContentUsage(document_id=doc.id,content_hash=f"{i:064x}"))
    def original(db,library,path,*,checksum,revision):
        if checksum==f"{26:064x}":
            return b"synthetic bytes"
        raise Problem("source_offline","synthetic unavailable",503)
    monkeypatch.setattr(storage,"read_original",original)
    actor=Actor(user,"user:"+user,admin=True)
    with transaction() as db:
        first=m.reconcile_storage(db,actor,user)
        assert first["unavailable"]==25 and first["next_cursor"]
    with transaction() as db:
        second=m.reconcile_storage(db,actor,user,first["next_cursor"])
        assert second["updated"]==1 and second["next_cursor"] is None
        assert second["storage"]["unknown_versions"]==25
