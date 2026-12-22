"""Run profile UI checks against a dedicated synthetic database, without touching other previews."""

import os
from pathlib import Path

os.environ.update(
    {
        "KB_DATABASE_URL": "postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/kc_profile_preview_20261013",
        "KB_ENVIRONMENT": "development",
        "KB_PUBLIC_BASE_URL": "http://127.0.0.1:18046",
        "KB_DATA_ROOT": ".local/profile-preview",
        "KB_SOURCE_ROOT": ".local/profile-preview/source",
        "KB_VAULT_MACHINE_KEY_FILE": ".local/profile-preview/vault-machine.json",
        "KB_SCHEDULER_ENABLED": "false",
    }
)


def initialize():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select

    from knowledgecenter.cli import create_user
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import User

    assert engine().url.database == "kc_profile_preview_20261013" and engine().url.port == 15440
    command.upgrade(Config("alembic.ini"), "head")
    with transaction() as db:
        if db.scalar(select(User.id).limit(1)):
            return
    create_user("profile-preview", "synthetic-profile-password")


if __name__ == "__main__":
    initialize()
    import uvicorn

    Path(".local/qa").mkdir(parents=True, exist_ok=True)
    Path(".local/qa/profile-preview.pid").write_text(str(os.getpid()))
    uvicorn.run("knowledgecenter.app:app", host="127.0.0.1", port=18046, access_log=False)
