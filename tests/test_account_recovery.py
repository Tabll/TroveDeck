from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from knowledgecenter import account_recovery as recovery
from knowledgecenter import billing_runtime, integrations
from knowledgecenter.common import Actor, Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    AccountChallenge,
    AccountContact,
    Client,
    MailDelivery,
    ServiceIntegration,
    WebSession,
    now,
)


def post(client, path, payload):
    return client.post("/api/v1/" + path, json=payload, headers={"Idempotency-Key": str(uuid4())})


def message(owner, purpose):
    with transaction() as db:
        row = db.scalar(
            select(MailDelivery)
            .join(AccountChallenge, AccountChallenge.id == MailDelivery.challenge_id)
            .where(MailDelivery.owner_id == owner, AccountChallenge.purpose == purpose)
            .order_by(MailDelivery.created_at.desc())
        )
        value = recovery.unprotect(row.payload, row.id)
        return value, value["url"].split(":")[-1]


def enable_mail(monkeypatch):
    monkeypatch.setattr(integrations, "get", lambda kind: {"enabled": True})


def verified_email(client, user, monkeypatch):
    enable_mail(monkeypatch)
    response = post(
        client,
        "auth/recovery-email",
        {"email": "owner@example.com", "password": "synthetic-login-password", "expected_version": 0},
    )
    assert response.status_code == 200, response.text
    value, token = message(user, "verify")
    assert "?token=" not in value["url"] and "#verify:" in value["url"]
    assert token not in response.text
    assert post(client, "auth/recovery/consume", {"token": token, "purpose": "verify"}).status_code == 200
    return token


def test_verified_email_single_use_purpose_and_password_reset(client, user, monkeypatch):
    used = verified_email(client, user, monkeypatch)
    assert post(client, "auth/recovery/consume", {"token": used, "purpose": "verify"}).status_code == 422
    with transaction() as db:
        db.add(
            Client(
                id=str(uuid4()),
                user_id=user,
                name="synthetic-client",
                token_hash="synthetic-token-hash",
                scopes={},
                expires_at=now() + timedelta(days=1),
            )
        )
    assert post(client, "auth/recovery/request", {"email": "OWNER@example.com"}).status_code == 200
    value, token = message(user, "reset")
    assert post(client, "auth/recovery/consume", {"token": token, "purpose": "verify"}).status_code == 422
    response = post(
        client,
        "auth/recovery/consume",
        {"token": token, "purpose": "reset", "password": "new-synthetic-password"},
    )
    assert response.status_code == 200, response.text
    assert client.get("/api/v1/auth/me").status_code == 401
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(WebSession)) == 0
        assert all(row.revoked_at for row in db.scalars(select(Client)))
        assert db.get(AccountContact, user).email == "owner@example.com"
    assert (
        post(
            client,
            "auth/recovery/consume",
            {"token": token, "purpose": "reset", "password": "another-synthetic-password"},
        ).status_code
        == 422
    )
    assert (
        post(client, "auth/login", {"username": "owner", "password": "new-synthetic-password"}).status_code
        == 200
    )


def test_reset_unknown_email_same_result_and_bounded_queue(client, user, monkeypatch):
    verified_email(client, user, monkeypatch)
    a = post(client, "auth/recovery/request", {"email": "owner@example.com"})
    b = post(client, "auth/recovery/request", {"email": "nobody@example.com"})
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    for _ in range(8):
        post(client, "auth/recovery/request", {"email": "owner@example.com"})
    with transaction() as db:
        assert (
            db.scalar(
                select(func.count()).select_from(AccountChallenge).where(AccountChallenge.purpose == "reset")
            )
            == 3
        )


def test_old_and_expired_challenges_cannot_replace_new_password(client, user, monkeypatch):
    verified_email(client, user, monkeypatch)
    post(client, "auth/recovery/request", {"email": "owner@example.com"})
    _, first = message(user, "reset")
    post(client, "auth/recovery/request", {"email": "owner@example.com"})
    _, second = message(user, "reset")
    assert (
        post(
            client,
            "auth/recovery/consume",
            {"token": first, "purpose": "reset", "password": "new-synthetic-password"},
        ).status_code
        == 422
    )
    with transaction() as db:
        db.get(AccountChallenge, recovery.digest(second)).expires_at = now() - timedelta(seconds=1)
    assert (
        post(
            client,
            "auth/recovery/consume",
            {"token": second, "purpose": "reset", "password": "new-synthetic-password"},
        ).status_code
        == 422
    )


def test_binding_wrong_password_origin_and_restore_fence(client, user, monkeypatch):
    enable_mail(monkeypatch)
    assert (
        post(
            client,
            "auth/recovery-email",
            {"email": "owner@example.com", "password": "wrong-password", "expected_version": 0},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "owner@example.com"},
            headers={"Origin": "https://evil.example"},
        ).status_code
        == 403
    )
    verified_email(client, user, monkeypatch)
    post(client, "auth/recovery/request", {"email": "owner@example.com"})
    _, token = message(user, "reset")
    monkeypatch.setattr(settings(), "environment", "restore")
    assert (
        post(
            client,
            "auth/recovery/consume",
            {"token": token, "purpose": "reset", "password": "new-synthetic-password"},
        ).status_code
        == 409
    )


def test_mail_unknown_is_not_replayed_and_restore_invalidates_links(client, user, monkeypatch):
    enable_mail(monkeypatch)
    post(
        client,
        "auth/recovery-email",
        {"email": "owner@example.com", "password": "synthetic-login-password", "expected_version": 0},
    )
    _, token = message(user, "verify")
    attempts = []

    def timeout(*args):
        attempts.append(1)
        raise TimeoutError()

    monkeypatch.setattr(recovery, "send_message", timeout)
    monkeypatch.setattr(settings(), "environment", "development")
    assert recovery.deliver_one()
    assert not recovery.deliver_one()
    assert len(attempts) == 1
    with transaction() as db:
        row = db.scalar(select(MailDelivery))
        assert row.state == "unknown" and row.payload is None
    billing_runtime.fence(restored=True)
    assert post(client, "auth/recovery/consume", {"token": token, "purpose": "verify"}).status_code == 422


def test_smtp_rejects_private_destinations(monkeypatch):
    monkeypatch.setattr(recovery.socket, "getaddrinfo", lambda *a: [(2, 1, 6, "", ("127.0.0.1", 465))])
    with pytest.raises(Problem, match="公网"):
        recovery.send_message({"smtp_host": "mail.example", "smtp_port": 465}, {}, "synthetic")


def test_integrations_encrypted_redacted_and_retain_on_blank(user, tmp_path):
    actor = Actor(user, "user:" + user, admin=True)
    data = integrations.IntegrationInput(
        enabled=False,
        smtp_host="smtp.example.com",
        smtp_username="demo",
        from_email="demo@example.com",
        smtp_password="synthetic-mail-only",
    )
    saved = integrations.save(actor, "mail", data, str(uuid4()))
    assert "synthetic-mail-only" not in str(saved)
    with transaction(vault=True) as db:
        row = db.get(ServiceIntegration, "mail")
        assert b"synthetic-mail-only" not in row.ciphertext and row.config["credentials_configured"]
    value = integrations.get("mail", allow_disabled=True)
    assert value["smtp_password"] == "synthetic-mail-only"
    replacement = data.model_copy(update={"expected_version": saved["version"], "smtp_password": None})
    integrations.save(actor, "mail", replacement, str(uuid4()))
    assert integrations.get("mail", allow_disabled=True)["smtp_password"] == "synthetic-mail-only"
    from knowledgecenter.vault_ops import rotate_vault_key

    with transaction(vault=True) as db:
        rotate_vault_key(db, user, tmp_path / "recovery.json")
    assert integrations.get("mail", allow_disabled=True)["smtp_password"] == "synthetic-mail-only"
    with pytest.raises(Problem, match="重新填写"):
        integrations.save(
            actor,
            "mail",
            replacement.model_copy(update={"expected_version": 2, "smtp_host": "other.example.com"}),
            str(uuid4()),
        )
