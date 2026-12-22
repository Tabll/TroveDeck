# ruff: noqa: E402 -- Configure the guarded test database before importing application settings.
import os
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

# A named isolated test database keeps regression runs from clearing a running UI preview.
TEST_DATABASE = os.environ.get("KC_TEST_DATABASE", "kc_test")
assert re.fullmatch(r"kc_test(?:_[a-z0-9_]{1,40})?", TEST_DATABASE)
TEST_PORT = int(os.environ.get("KC_TEST_PORT", "15439"))
TEST_CONTAINER = os.environ.get("KC_TEST_DB_CONTAINER", "knowledgecenter-test-db-1")
assert TEST_PORT in (15439, 15440)
assert TEST_CONTAINER in ("knowledgecenter-test-db-1", "knowledgecenter-dependencies-db-1")
TEST_ROOT = ".local/test-runtime" if TEST_DATABASE == "kc_test" else f".local/{TEST_DATABASE}"
os.environ["KB_DATABASE_URL"] = (
    f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:{TEST_PORT}/{TEST_DATABASE}"
)
os.environ["KB_PUBLIC_BASE_URL"] = "http://testserver"
os.environ["KB_ENVIRONMENT"] = "test"
os.environ["KB_DATA_ROOT"] = TEST_ROOT
os.environ["KB_SOURCE_ROOT"] = TEST_ROOT + "/source"
os.environ["KB_VAULT_MACHINE_KEY_FILE"] = TEST_ROOT + "/vault-machine.json"

from knowledgecenter.app import app
from knowledgecenter.auth import attempts
from knowledgecenter.cli import create_user
from knowledgecenter.config import settings
from knowledgecenter.db import engine, transaction
from knowledgecenter.models import Base
from knowledgecenter.vault import encoded, initialize, save_private


@pytest.fixture(scope="session", autouse=True)
def schema():
    assert engine().url.database == TEST_DATABASE and engine().url.port == TEST_PORT
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")
    path = settings().vault_machine_key_file
    if not path.exists():
        save_private(
            path, {"format_version": 1, "machine_key_id": "test-machine", "key": encoded(os.urandom(32))}
        )
    yield


@pytest.fixture
def database_container():
    return TEST_CONTAINER


@pytest.fixture(scope="session")
def client(schema):
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client


@pytest.fixture
def user(client, tmp_path):
    with engine().begin() as db:
        tables = ", ".join(f'"{t.schema or "public"}"."{t.name}"' for t in Base.metadata.sorted_tables)
        db.execute(text(f"TRUNCATE {tables} CASCADE"))
    attempts.clear()
    user_id = create_user("owner", "synthetic-login-password")
    with transaction() as db:
        initialize(db, user_id, tmp_path / "recovery.json")
    client.cookies.clear()
    result = client.post(
        "/api/v1/auth/login", json={"username": "owner", "password": "synthetic-login-password"}
    )
    assert result.status_code == 200
    client.headers["X-CSRF-Token"] = result.json()["csrf_token"]
    return user_id


@pytest.fixture
def call(client, user):
    from uuid import uuid4

    def call(name, payload=None, *, key=None, ok=True):
        response = client.post(
            "/api/v1/commands/" + name, json=payload or {}, headers={"Idempotency-Key": key or str(uuid4())}
        )
        if ok:
            assert response.status_code == 200, response.text
        return response

    return call


@pytest.fixture
def read(client, user):
    import json

    def read(name, payload=None):
        result = client.get("/api/v1/query/" + name, params={"params": json.dumps(payload or {})})
        assert result.status_code == 200, result.text
        return result.json()

    return read
