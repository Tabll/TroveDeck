from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from alembic import command as migration
from alembic.config import Config
from sqlalchemy import func, select

from knowledgecenter.actions import invoke, registry
from knowledgecenter.auth import token_actor
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import Audit, Book, Library, User


def profile(**changes):
    return {
        "expected_version": 1,
        "username": "owner",
        "display_name": "秋山",
        "avatar_icon": "mountain",
        "avatar_color": "blue",
        **changes,
    }


def test_profile_rename_keeps_identity_assets_sessions_and_client(call, client, user):
    before = client.get("/api/v1/auth/me").json()
    assert before["display_name"] == "" and before["avatar_icon"] == "user"
    assert before["avatar_color"] == "sage" and before["profile_version"] == 1
    token = client.post("/api/v1/clients", json={"name": "synthetic", "scopes": {"kb:read": ["*"]}}).json()[
        "token"
    ]
    with transaction() as db:
        password = db.get(User, user).password_hash
        book = db.scalar(select(Book.id).where(Book.owner_id == user))
        library = db.scalar(select(Library.id).where(Library.owner_id == user))
    saved = call("profile_update", profile(username="新用户名.2026")).json()
    assert saved["user_id"] == user and saved["profile_version"] == 2
    assert client.get("/api/v1/auth/me").json()["display_name"] == "秋山"
    with transaction() as db:
        assert db.get(User, user).password_hash == password
        assert db.get(Book, book).owner_id == db.get(Library, library).owner_id == user
        assert token_actor(db, token).user_id == user
        assert db.scalar(select(Audit).where(Audit.action == "user.profile_updated")).details == {
            "fields": ["username", "display_name", "avatar_icon", "avatar_color"]
        }
    client.post("/api/v1/auth/logout")
    assert client.get("/api/v1/auth/me").status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login", json={"username": "owner", "password": "synthetic-login-password"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login", json={"username": "新用户名.2026", "password": "synthetic-login-password"}
        ).json()["user_id"]
        == user
    )
    assert client.get("/api/v1/auth/me").json()["avatar_icon"] == "mountain"


def test_profile_retries_conflicts_noop_and_timezone_are_independent(call, client):
    payload = profile()
    saved = call("profile_update", payload, key="profile-retry").json()
    assert call("profile_update", payload, key="profile-retry").json() == saved
    assert (
        call("profile_update", profile(display_name="changed"), key="profile-retry", ok=False).json()[
            "error"
        ]["code"]
        == "idempotency_conflict"
    )
    assert call("profile_update", payload, ok=False).json()["error"]["code"] == "version_conflict"
    assert call("profile_update", profile(expected_version=2)).json()["profile_version"] == 2
    assert client.patch("/api/v1/auth/preferences", json={"timezone": "UTC"}).status_code == 200
    assert call("profile_update", profile(expected_version=2, display_name="")).json()["display_name"] == ""
    assert client.get("/api/v1/auth/me").json()["timezone"] == "UTC"
    with transaction() as db:
        assert (
            db.scalar(select(func.count()).select_from(Audit).where(Audit.action == "user.profile_updated"))
            == 2
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"username": ""},
        {"username": "space name"},
        {"username": "ab\u202ecd"},
        {"username": "x" * 81},
        {"display_name": "x" * 81},
        {"display_name": "first\nsecond"},
        {"avatar_icon": "https://example.com/me.svg"},
        {"avatar_color": "red; background: url(x)"},
        {"user_id": "another-user"},
        {"is_admin": True},
        {"expected_version": 0},
    ],
)
def test_profile_rejects_invalid_fields_without_writes(call, client, changes):
    assert call("profile_update", profile(**changes), ok=False).status_code == 422
    assert client.get("/api/v1/auth/me").json()["profile_version"] == 1


def test_profile_only_accepts_own_csrf_protected_web_session(call, client, user):
    other = create_user("someone", "another-synthetic-password")
    assert (
        call("profile_update", profile(username="someone"), ok=False).json()["error"]["code"]
        == "username_taken"
    )
    response = client.post(
        "/api/v1/commands/profile_update",
        json=profile(),
        headers={"X-CSRF-Token": "bad", "Idempotency-Key": "csrf"},
    )
    assert response.status_code == 403
    response = client.post(
        "/api/v1/commands/profile_update",
        json=profile(),
        headers={"Origin": "https://wrong.example", "Idempotency-Key": "origin"},
    )
    assert response.status_code == 403
    ai = Actor(user, "client:synthetic", kind="ai", scopes={"profile:write": ["*"]})
    assert not registry["profile_update"].mcp
    with transaction() as db, pytest.raises(Problem) as exc:
        invoke(db, ai, "profile_update", profile(), "ai-write")
    assert exc.value.status == 403
    with transaction() as db:
        assert db.get(User, other).username == "someone"
        assert db.get(User, user).profile_version == 1


@pytest.mark.parametrize("different_users", [False, True])
def test_concurrent_profile_updates_have_one_winner(user, different_users):
    second = create_user("second", "another-synthetic-password") if different_users else user
    barrier = Barrier(2)

    def update(index, owner):
        barrier.wait(timeout=10)
        try:
            with transaction() as db:
                invoke(
                    db,
                    Actor(owner, "user:" + owner),
                    "profile_update",
                    profile(username="same-target", display_name=str(index)),
                    f"race-{index}",
                )
            return "ok"
        except Problem as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(update, index, owner) for index, owner in enumerate((user, second))]
        results = [future.result(timeout=15) for future in futures]
    assert sorted(results) == sorted(["ok", "username_taken" if different_users else "version_conflict"])


def test_profile_migration_preserves_existing_user(client, user):
    with transaction() as db:
        password = db.get(User, user).password_hash
    try:
        migration.downgrade(Config("alembic.ini"), "0008")
    finally:
        migration.upgrade(Config("alembic.ini"), "head")
    data = client.get("/api/v1/auth/me").json()
    assert data["user_id"] == user and data["username"] == "owner"
    assert data["profile_version"] == 1 and data["display_name"] == ""
    with transaction() as db:
        assert db.get(User, user).password_hash == password
