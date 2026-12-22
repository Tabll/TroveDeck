"""18050 / a dedicated synthetic database. No real provider, secrets or production data."""

import os
import sys
from pathlib import Path
from uuid import uuid4

COMPOSER = "--composer" in sys.argv
PORT = 18051 if COMPOSER else 18050
DATABASE = "kc_assistant_ui_preview_20261017" if COMPOSER else "kc_assistant_preview_20261016"
ROOT = ".local/assistant-ui-preview" if COMPOSER else ".local/assistant-preview"

os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{DATABASE}",
    KB_ENVIRONMENT="development",
    KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{PORT}",
    KB_DATA_ROOT=ROOT,
    KB_SOURCE_ROOT=ROOT + "/source",
    KB_VAULT_MACHINE_KEY_FILE=ROOT + "/vault-machine.json",
    KB_MODEL_URL="http://127.0.0.1:16349",
    KB_QDRANT_URL="http://127.0.0.1:16348",
    KB_SCHEDULER_ENABLED="false",
)


def initialize():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select

    from knowledgecenter import assistant_config as catalog
    from knowledgecenter import vault
    from knowledgecenter.app import app
    from knowledgecenter.cli import create_user
    from knowledgecenter.common import Actor
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import User
    from tools.dev.assistant_fixture import fixture

    assert engine().url.database == DATABASE and engine().url.port == 15440
    Path(os.environ["KB_SOURCE_ROOT"]).mkdir(parents=True, exist_ok=True)
    command.upgrade(Config("alembic.ini"), "head")
    app.mount("/synthetic", fixture)
    with transaction() as db:
        if db.scalar(select(User.id).limit(1)):
            return app
    owner = create_user("assistant-preview", "synthetic-assistant-password")
    machine = Path(os.environ["KB_VAULT_MACHINE_KEY_FILE"])
    if not machine.exists():
        vault.save_private(
            machine,
            {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))},
        )
    with transaction(vault=True) as db:
        vault.initialize(db, owner, Path(ROOT + "/recovery.json"))
    actor = Actor(owner, "user:" + owner, admin=True)
    for protocol, name in [
        ("responses", "Synthetic · Responses"),
        ("chat_completions", "Synthetic · Chat"),
        ("anthropic", "Synthetic · Claude"),
    ]:
        catalog.save_connection(
            actor,
            catalog.ConnectionInput(
                name=name,
                kind="model",
                protocol=protocol,
                endpoint=f"http://127.0.0.1:{PORT}/synthetic/v1",
                model="synthetic",
                enabled=True,
                allow_private=True,
                reasoning_options=["default", "none", "low", "medium", "high", "max"],
                supports_images=COMPOSER and protocol != "chat_completions",
            ),
            key=str(uuid4()),
        )
    catalog.save_connection(
        actor,
        catalog.ConnectionInput(
            name="Synthetic · External MCP",
            kind="mcp",
            protocol="streamable_http",
            endpoint=f"http://127.0.0.1:{PORT}/synthetic/mcp",
            allow_private=True,
        ),
        key=str(uuid4()),
    )
    create_user("assistant-member", "synthetic-member-password")
    with transaction() as db:
        db.scalar(select(User).where(User.username == "assistant-member")).is_admin = False
    return app


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import uvicorn

    app = initialize()
    Path(".local/qa").mkdir(exist_ok=True)
    Path(".local/qa/assistant-ui-preview.pid" if COMPOSER else ".local/qa/assistant-preview.pid").write_text(
        str(os.getpid())
    )
    uvicorn.run(app, host="127.0.0.1", port=PORT, access_log=False)
