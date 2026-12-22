"""Independent self-service vault preview on 18058; never a pytest database."""
import os
from pathlib import Path
from uuid import uuid4

ROOT = Path(".local/vault-preview")
DATABASE = "kc_vault_preview_20261025"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{DATABASE}",
    KB_PUBLIC_BASE_URL="http://127.0.0.1:18058", KB_DATA_ROOT=str(ROOT),
    KB_SOURCE_ROOT=str(ROOT / "source"), KB_BACKUP_ROOT=str(ROOT / "backups"),
    KB_VAULT_MACHINE_KEY_FILE=str(ROOT / "vault-machine.json"), KB_ENVIRONMENT="development",
    KB_SCHEDULER_ENABLED="false",
)


def initialize():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select
    from starlette.testclient import TestClient

    from knowledgecenter.app import app
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import User
    from knowledgecenter.vault import encoded, save_private

    assert engine().url.database == DATABASE and engine().url.port == 15440
    (ROOT / "source").mkdir(parents=True, exist_ok=True, mode=0o700)
    command.upgrade(Config("alembic.ini"), "head")
    machine = ROOT / "vault-machine.json"
    if not machine.exists():
        save_private(machine, {"format_version":1,"machine_key_id":str(uuid4()),"key":encoded(os.urandom(32))})
    with transaction() as db:
        present = db.scalar(select(User).where(User.username == "vault-member"))
    if not present:
        # Avoid entering the process-wide MCP lifespan twice (seed, then Uvicorn).
        client = TestClient(app)
        try:
            account = {"username":"vault-member","password":"synthetic-vault-password"}
            assert client.post("/api/v1/auth/register",json={**account,"display_name":"恢复文件演示"},headers={"Idempotency-Key":"preview-register"}).status_code==200
            login=client.post("/api/v1/auth/login",json=account)
            assert login.status_code==200
            client.headers["X-CSRF-Token"]=login.json()["csrf_token"]
            assert client.post("/api/v1/commands/secrets_create",json={"name":"演示账号（合成资料）","username":"demo@example.test","password":"synthetic-only-not-a-real-secret","category":"演示"},headers={"Idempotency-Key":"preview-secret"}).status_code==200
        finally:
            client.close()
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(initialize(),host="127.0.0.1",port=18058,access_log=False)
