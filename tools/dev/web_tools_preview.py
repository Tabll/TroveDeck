"""Separate synthetic web tools preview. Never point pytest at this database."""

import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.dev import assistant_preview as preview  # noqa: E402

preview.COMPOSER = True
preview.PORT = 18063
preview.DATABASE = "kc_web_tools_preview_20261115"
preview.ROOT = ".local/web-tools-preview"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{preview.DATABASE}",
    KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{preview.PORT}", KB_DATA_ROOT=preview.ROOT,
    KB_SOURCE_ROOT=preview.ROOT + "/source", KB_VAULT_MACHINE_KEY_FILE=preview.ROOT + "/vault-machine.json",
)


def initialize():
    from sqlalchemy import select

    from knowledgecenter import assistant_config as catalog
    from knowledgecenter import membership
    from knowledgecenter.common import Actor
    from knowledgecenter.db import transaction
    from knowledgecenter.models import AssistantConnection, MembershipPlan, User

    app = preview.initialize()
    with transaction() as db:
        owner = db.scalar(select(User).where(User.username == "assistant-preview"))
        actor = Actor(owner.id, "user:" + owner.id, admin=True)
        membership.defaults(db)
        free = db.get(MembershipPlan, membership.FREE_ID)
        free.limits = {**free.limits, "web_search_limit": 20, "web_fetch_limit": 10}
        for user in db.scalars(select(User)):
            user.legacy_access = False
    with transaction(vault=True) as db:
        exists = db.scalar(select(AssistantConnection.id).where(AssistantConnection.kind == "web"))
    if not exists:
        catalog.save_connection(actor, catalog.ConnectionInput(kind="web", protocol="deepseek_tools",
            name="Synthetic · 联网服务", endpoint=f"http://127.0.0.1:{preview.PORT}/synthetic",
            api_key="synthetic-web-key", allow_private=True, enabled=True), key=str(uuid4()))
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(initialize(), host="127.0.0.1", port=preview.PORT, access_log=False)
