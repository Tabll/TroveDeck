import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from knowledgecenter import vault
from knowledgecenter.auth import attempts
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import Audit, Idempotency, KeySlot, RecoveryDelivery, User, Vault

PASSWORD = "synthetic-handoff-password"


def register(client, username="vault-member", key=None):
    return client.post("/api/v1/auth/register", json={"username": username, "password": PASSWORD},
                       headers={"Idempotency-Key": key or str(uuid4())})


def login(client, username="vault-member", password=PASSWORD):
    result = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert result.status_code == 200, result.text
    client.headers["X-CSRF-Token"] = result.json()["csrf_token"]
    return result.json()


def status(client):
    r = client.get("/api/v1/query/secrets_status")
    assert r.status_code == 200
    return r.json()


def download(client, delivery, password=PASSWORD, **kw):
    return client.post("/api/v1/vault/recovery/download", json={"delivery_id": delivery,
                       "current_password": password}, **kw)


def confirm(client, delivery, **kw):
    return client.post("/api/v1/vault/recovery/confirm", json={"delivery_id": delivery, "saved": True}, **kw)


def test_registration_vault_immediately_usable_and_private_handoff(client, user):
    assert register(client).status_code == 200
    assert login(client)["vault_recovery_pending"]
    state = status(client)
    assert state["initialized"] and state["unlocked"] and state["automatic"]
    delivery = state["recovery"]["delivery_id"]
    secret = client.post("/api/v1/commands/secrets_create", json={"name": "synthetic", "password": "fake-value"},
                         headers={"Idempotency-Key": str(uuid4())})
    assert secret.status_code == 200
    assert confirm(client, delivery).status_code == 409
    assert download(client, delivery, "incorrect-password").status_code == 403
    response = download(client, delivery)
    assert response.status_code == 200
    payload = response.json()
    assert payload["vault_id"] == state["vault_id"] and len(vault.decoded(payload["key"])) == 32
    assert 'attachment; filename="TroveDeck-vault-recovery-' in response.headers["content-disposition"]
    assert "no-store" in response.headers["cache-control"]
    assert download(client, delivery).json() == payload  # retries return the same key
    with transaction() as db:
        row = db.get(RecoveryDelivery, delivery)
        assert vault.decoded(payload["key"]) not in row.ciphertext
        assert payload["key"] not in json.dumps([x.result for x in db.scalars(select(Idempotency))])
        assert payload["key"] not in json.dumps([x.details for x in db.scalars(select(Audit))])
    assert confirm(client, delivery).json()["state"] == "saved"
    assert confirm(client, delivery).json()["state"] == "saved"
    assert download(client, delivery).status_code == 409
    with transaction() as db:
        row = db.get(RecoveryDelivery, delivery)
        assert row.ciphertext is None and row.nonce is None and row.downloaded_session is None
    assert status(client)["unlocked"]  # delivery confirmation doesn't lock the vault


def test_handoff_cannot_cross_account_admin_mcp_origin_or_csrf(client, user):
    register(client)
    login(client)
    delivery = status(client)["recovery"]["delivery_id"]
    assert download(client, delivery, headers={"Origin": "https://evil.example"}).status_code == 403
    assert download(client, delivery, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert confirm(client, delivery, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    login(client, "owner", "synthetic-login-password")
    assert download(client, delivery, "synthetic-login-password").status_code == 404
    assert confirm(client, delivery).status_code == 404
    assert status(client)["recovery"]["state"] == "external"
    token = client.post("/api/v1/clients", json={"name": "metadata-test", "scopes": {"secrets:metadata:read": ["*"]}}).json()["token"]
    client.cookies.clear()
    assert download(client, delivery, headers={"Authorization": "Bearer " + token}).status_code == 401
    assert confirm(client, delivery).status_code == 401
    assert client.get("/api/v1/vault/recovery/download").status_code == 405


def test_download_confirmation_requires_download_in_current_session(client, user):
    register(client)
    login(client)
    delivery = status(client)["recovery"]["delivery_id"]
    assert download(client, delivery).status_code == 200
    login(client)
    assert confirm(client, delivery).status_code == 409
    assert download(client, delivery).status_code == 200
    assert confirm(client, delivery).status_code == 200


def test_suspended_and_tampered_delivery_fail_closed(client, user):
    register(client)
    login(client)
    state = status(client)
    delivery = state["recovery"]["delivery_id"]
    with transaction() as db:
        db.get(Vault, state["vault_id"]).suspended = True
    assert download(client, delivery).status_code == 423
    with transaction() as db:
        db.get(Vault, state["vault_id"]).suspended = False
        row = db.get(RecoveryDelivery, delivery)
        row.ciphertext = bytes([row.ciphertext[0] ^ 1]) + row.ciphertext[1:]
    response = download(client, delivery)
    assert response.status_code == 503 and response.json()["error"]["code"] == "vault_integrity_error"
    assert confirm(client, delivery).status_code == 409


def test_recovery_password_rate_limit_and_disabled_account(client, user):
    register(client)
    info = login(client)
    delivery = status(client)["recovery"]["delivery_id"]
    for _ in range(10):
        assert download(client, delivery, "incorrect").status_code == 403
    assert download(client, delivery).status_code == 429
    attempts.clear()
    with transaction() as db:
        from knowledgecenter.models import now
        db.get(User, info["user_id"]).disabled_at = now()
    assert download(client, delivery).status_code == 403


def test_registration_failure_after_public_commit_is_resumable(client, user, monkeypatch):
    key = str(uuid4())
    with monkeypatch.context() as patch:
        def fail(*args):
            raise Problem("vault_key_unavailable", "synthetic unavailable", 503)
        patch.setattr(vault, "ensure_initialized", fail)
        assert register(client, key=key).status_code == 503
    with transaction() as db:
        member = db.scalar(select(User).where(User.username == "vault-member"))
        assert member is not None
        assert db.scalar(select(Vault).where(Vault.owner_id == member.id)) is None
    assert register(client, key=key).status_code == 200
    assert register(client, key=key).status_code == 200
    assert login(client)["vault_recovery_pending"]
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(RecoveryDelivery)) == 1


def test_login_backfills_missing_vault_but_never_replaces_existing(client, user):
    second = create_user("old-no-vault", PASSWORD)
    with transaction() as db:
        existing = [(x.id, x.ciphertext) for x in db.scalars(select(KeySlot))]
    assert login(client, "old-no-vault")["vault_recovery_pending"]
    new_state = status(client)
    assert new_state["unlocked"]
    login(client, "owner", "synthetic-login-password")
    with transaction() as db:
        assert [(db.get(KeySlot, key).id, db.get(KeySlot, key).ciphertext) for key, _ in existing] == existing
        assert db.scalar(select(Vault).where(Vault.owner_id == second)) is not None


def test_concurrent_initialization_preserves_one_vault_and_key(client, user):
    owner = create_user("concurrent-vault", PASSWORD)
    def initialize(_):
        with transaction(vault=True) as db:
            return vault.ensure_initialized(db, owner)
    with ThreadPoolExecutor(max_workers=3) as executor:
        result = list(executor.map(initialize, range(3)))
    assert len({x["delivery_id"] for x in result}) == 1
    with transaction() as db:
        row = db.scalar(select(Vault).where(Vault.owner_id == owner))
        assert db.scalar(select(func.count()).select_from(KeySlot).where(KeySlot.vault_id == row.id)) == 2


def test_initialization_unavailable_machine_and_restore_environment(client, user, tmp_path, monkeypatch):
    owner = create_user("missing-machine", PASSWORD)
    with monkeypatch.context() as patch:
        patch.setattr(settings(), "vault_machine_key_file", tmp_path / "missing")
        with pytest.raises(Problem, match="机器密钥不可用"):
            with transaction(vault=True) as db:
                vault.ensure_initialized(db, owner)
    with transaction() as db:
        assert db.scalar(select(Vault).where(Vault.owner_id == owner)) is None
    with monkeypatch.context() as patch:
        patch.setattr(settings(), "environment", "restore")
        with pytest.raises(Problem, match="恢复环境"):
            with transaction(vault=True) as db:
                vault.ensure_initialized(db, owner)


def test_downloaded_recovery_survives_key_rotation_and_multiuser_machine_restore(client, user, tmp_path, monkeypatch):
    from knowledgecenter.vault_ops import recover_vault, restore_machine, rotate_vault_key
    register(client)
    info = login(client)
    state = status(client)
    delivery = state["recovery"]["delivery_id"]
    data = download(client, delivery).json()
    material = tmp_path / "member-recovery.json"
    vault.save_private(material, data)
    with transaction(vault=True) as db:
        actor = Actor(info["user_id"], "user:" + info["user_id"])
        item = vault.create(db, actor, vault.SecretInput(name="synthetic", password="recover-this-test-value"))
        rotate_vault_key(db, info["user_id"], material)
    assert download(client, delivery).json() == data
    assert confirm(client, delivery).status_code == 200
    # First restore the original owner's vault, then attach the member using the same new MK.
    replacement = tmp_path / "new-server-machine.json"
    with transaction(vault=True) as db:
        restore_machine(db, tmp_path / "recovery.json", replacement)
    with monkeypatch.context() as patch:
        patch.setattr(settings(), "vault_machine_key_file", replacement)
        with transaction(vault=True) as db:
            assert recover_vault(db, material)["slots_added"] == 2
        with transaction(vault=True) as db:
            assert recover_vault(db, material)["slots_added"] == 0
            assert vault.view(db, actor, vault.SecretID(secret_id=item["id"]))["password"] == "recover-this-test-value"
            assert len(vault.unlock(db, db.scalar(select(Vault).where(Vault.owner_id == user)))) == 32


def test_recovery_delivery_migration_preserves_keys_and_blocks_destructive_downgrade(client, user):
    from alembic import command
    from alembic.config import Config
    with transaction() as db:
        before = [(x.id, x.ciphertext) for x in db.scalars(select(KeySlot))]
    command.downgrade(Config("alembic.ini"), "0020")
    command.upgrade(Config("alembic.ini"), "head")
    with transaction() as db:
        assert [(x.id, x.ciphertext) for x in db.scalars(select(KeySlot))] == before
    assert register(client).status_code == 200
    with pytest.raises(RuntimeError, match="checkpoint"):
        command.downgrade(Config("alembic.ini"), "0020")


def test_registration_and_recovery_reauthentication_preserve_password_spaces(client, user):
    password = "  synthetic spaces preserved  "
    result = client.post("/api/v1/auth/register", json={"username": "space-password", "password": password},
                         headers={"Idempotency-Key": str(uuid4())})
    assert result.status_code == 200
    login(client, "space-password", password)
    delivery = status(client)["recovery"]["delivery_id"]
    assert download(client, delivery, password.strip()).status_code == 403
    assert download(client, delivery, password).status_code == 200
