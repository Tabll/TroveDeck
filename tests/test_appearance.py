import pytest
from alembic import command as migration
from alembic.config import Config
from sqlalchemy import func, select

from knowledgecenter.actions import invoke, registry
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import Audit, User


def test_theme_persists_for_owner_without_changing_profile_or_timezone(call, client, user):
    other = create_user("theme-other", "another-synthetic-password")
    before = client.get("/api/v1/auth/me").json()
    assert (before["theme_color"], before["theme_version"]) == ("#2d624c", 1)
    payload = {"theme_color": "#3B5CCC", "expected_version": 1}
    result = call("appearance_update", payload, key="theme-save").json()
    assert result == {"user_id": user, "theme_color": "#3b5ccc", "theme_mode": "light", "theme_version": 2}
    assert call("appearance_update", payload, key="theme-save").json() == result
    assert client.get("/api/v1/auth/me").json() == {**before, **result}
    assert client.patch("/api/v1/auth/preferences", json={"timezone": "UTC"}).status_code == 200
    assert client.get("/api/v1/auth/me").json()["theme_color"] == "#3b5ccc"
    assert call("appearance_update", {"theme_color":"#3b5ccc", "expected_version":2}).json() == result
    with transaction() as db:
        assert db.get(User, other).theme_color == "#2d624c"
        assert db.get(User, user).profile_version == 1
        assert db.scalar(select(func.count()).select_from(Audit).where(Audit.action == "user.appearance_updated")) == 1
    client.post("/api/v1/auth/logout")
    login = client.post("/api/v1/auth/login", json={"username":"owner", "password":"synthetic-login-password"})
    assert login.status_code == 200
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    assert client.get("/api/v1/auth/me").json()["theme_color"] == "#3b5ccc"
    assert call("appearance_update", {"theme_color":"#2d624c", "expected_version":2}).json()["theme_version"] == 3


@pytest.mark.parametrize("invalid", ["red", "#fff", "#12345678", "#zzzzzz", "url(https://evil.example)", "#123456;", None, 123456])
def test_theme_rejects_non_hex_and_css_without_writes(call, client, invalid):
    result = call("appearance_update", {"theme_color":invalid, "expected_version":1}, ok=False)
    assert result.status_code == 422
    assert client.get("/api/v1/auth/me").json()["theme_version"] == 1


def test_theme_conflicts_csrf_and_machine_access(call, client, user):
    payload = {"theme_color":"#7656a6", "expected_version":1}
    assert client.post("/api/v1/commands/appearance_update", json=payload, headers={"X-CSRF-Token":"wrong","Idempotency-Key":"bad-csrf"}).status_code == 403
    assert call("appearance_update", {**payload,"user_id":"someone-else"}, ok=False).status_code == 422
    call("appearance_update", payload)
    assert call("appearance_update", {**payload,"theme_color":"#000000"}, ok=False).json()["error"]["code"] == "version_conflict"
    assert not registry["appearance_update"].mcp
    with transaction() as db, pytest.raises(Problem) as error:
        invoke(db, Actor(user,"client:synthetic",kind="ai",scopes={"profile:write":["*"]}), "appearance_update", payload, "ai-theme")
    assert error.value.status == 403


def test_theme_adjacent_migration_preserves_existing_identity(client, user):
    before = client.get("/api/v1/auth/me").json()
    with transaction() as db:
        password = db.get(User,user).password_hash
    try:
        migration.downgrade(Config("alembic.ini"), "0017")
    finally:
        migration.upgrade(Config("alembic.ini"), "head")
    assert client.get("/api/v1/auth/me").json() == before
    with transaction() as db:
        assert db.get(User,user).password_hash == password


@pytest.mark.parametrize("mode", ["light", "dark", "system"])
def test_appearance_modes_are_atomic_account_scoped_and_persist_across_sessions(call, client, user, mode):
    other = create_user("mode-other", "another-synthetic-password")
    payload = {"theme_color":"#7656a6", "theme_mode":mode, "expected_version":1}
    result = call("appearance_update", payload, key="appearance-save").json()
    assert (result["theme_mode"], result["theme_color"], result["theme_version"]) == (mode, "#7656a6", 2)
    assert call("appearance_update", payload, key="appearance-save").json() == result
    assert call("appearance_update", {**payload,"expected_version":2}).json() == result
    # An older client can still change the accent without changing this account's mode.
    old = call("appearance_update", {"theme_color":"#3b5ccc", "expected_version":2}).json()
    assert (old["theme_mode"], old["theme_version"]) == (mode, 3)
    assert call("appearance_update", {**payload,"expected_version":2}, ok=False).json()["error"]["code"] == "version_conflict"
    with transaction() as db:
        assert db.get(User,other).theme_mode == "light"
        assert db.get(User,other).theme_color == "#2d624c"
        audits = db.scalars(select(Audit).where(Audit.action == "user.appearance_updated")).all()
        assert len(audits) == 2
    client.post("/api/v1/auth/logout")
    login = client.post("/api/v1/auth/login", json={"username":"owner", "password":"synthetic-login-password"})
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    after = client.get("/api/v1/auth/me").json()
    assert all(after[key] == value for key, value in old.items())
    reset = call("appearance_update", {"theme_color":"#3b5ccc", "theme_mode":"light", "expected_version":3}).json()
    assert reset["theme_mode"] == "light"
    assert reset["theme_version"] == (3 if mode == "light" else 4)


@pytest.mark.parametrize("invalid", ["auto", "DARK", "", None, 1, "dark; color:red"])
def test_appearance_invalid_mode_does_not_change_color_or_version(call, client, invalid):
    before = client.get("/api/v1/auth/me").json()
    assert call("appearance_update", {"theme_color":"#7656a6", "theme_mode":invalid, "expected_version":1}, ok=False).status_code == 422
    assert client.get("/api/v1/auth/me").json() == before


def test_mode_adjacent_migration_preserves_existing_custom_color_and_version(call, client, user):
    call("appearance_update", {"theme_color":"#7656a6", "expected_version":1})
    before = client.get("/api/v1/auth/me").json()
    with transaction() as db:
        password = db.get(User,user).password_hash
    try:
        migration.downgrade(Config("alembic.ini"), "0018")
    finally:
        migration.upgrade(Config("alembic.ini"), "head")
    assert client.get("/api/v1/auth/me").json() == before
    with transaction() as db:
        assert db.get(User,user).password_hash == password
