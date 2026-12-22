"""Independent backup settings preview. Only synthetic data, on port 18053."""

import os
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(".local/backup-preview")
DATABASE = "kc_backup_preview_20261022"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{DATABASE}",
    KB_ENVIRONMENT="development",
    KB_PUBLIC_BASE_URL="http://127.0.0.1:18053",
    KB_DATA_ROOT=str(ROOT),
    KB_SOURCE_ROOT=str(ROOT / "source"),
    KB_BACKUP_ROOT=str(ROOT / "backups"),
    KB_VAULT_MACHINE_KEY_FILE=str(ROOT / "vault-machine.json"),
    KB_WORKER_TOKEN_FILE=str(ROOT / "worker-token"),
    KB_SCHEDULER_ENABLED="false",
)


def initialize():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select

    from knowledgecenter import vault
    from knowledgecenter.app import app
    from knowledgecenter.cli import create_user
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import User

    assert engine().url.database == DATABASE and engine().url.port == 15440
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    command.upgrade(Config("alembic.ini"), "head")
    with transaction() as db:
        if db.scalar(select(User.id).limit(1)):
            return app
    user = create_user("backup-preview", "synthetic-backup-password")
    vault.save_private(
        ROOT / "vault-machine.json",
        {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))},
    )
    with transaction(vault=True) as db:
        vault.initialize(db, user, ROOT / "recovery.json")
    return app


if __name__ == "__main__":
    import uvicorn

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    uvicorn.run(initialize(), host="127.0.0.1", port=18053, access_log=False)
