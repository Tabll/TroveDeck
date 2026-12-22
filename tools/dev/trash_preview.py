"""Isolated UI fixture: local originals, PostgreSQL and embedded synthetic Qdrant.

No model/worker or production credentials are used. Existing preview records are
preserved on restart. This environment is independent from the pytest database.
"""

import os
from pathlib import Path
from uuid import uuid4

os.environ.update(
    {
        "KB_DATABASE_URL": "postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/kc_trash_preview_20261014",
        "KB_ENVIRONMENT": "development",
        "KB_PUBLIC_BASE_URL": "http://127.0.0.1:18048",
        "KB_DATA_ROOT": ".local/trash-preview",
        "KB_SOURCE_ROOT": ".local/trash-preview/source",
        "KB_VAULT_MACHINE_KEY_FILE": ".local/trash-preview/vault-machine.json",
        "KB_MODEL_URL": "http://127.0.0.1:16349",
        "KB_QDRANT_URL": "http://127.0.0.1:16348",
        "KB_SCHEDULER_ENABLED": "false",
    }
)


def initialize(bulk=False):
    database = "kc_bulk_trash_preview_20261015" if bulk else "kc_trash_preview_20261014"
    if bulk:
        os.environ.update(
            KB_DATABASE_URL="postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/" + database,
            KB_PUBLIC_BASE_URL="http://127.0.0.1:18049",
            KB_DATA_ROOT=".local/bulk-trash-preview",
            KB_SOURCE_ROOT=".local/bulk-trash-preview/source",
            KB_VAULT_MACHINE_KEY_FILE=".local/bulk-trash-preview/vault-machine.json",
        )
    from alembic import command
    from alembic.config import Config
    from qdrant_client import QdrantClient
    from sqlalchemy import select

    from knowledgecenter import app, document_trash  # noqa: F401
    from knowledgecenter.actions import invoke
    from knowledgecenter.cli import create_user
    from knowledgecenter.common import Actor
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import Library, User

    assert engine().url.database == database and engine().url.port == 15440
    Path(os.environ["KB_SOURCE_ROOT"]).mkdir(parents=True, exist_ok=True)
    command.upgrade(Config("alembic.ini"), "head")
    document_trash.qdrant = lambda: QdrantClient(path=os.environ["KB_DATA_ROOT"] + "/qdrant")
    with transaction() as db:
        if db.scalar(select(User.id).limit(1)):
            return
    owner = create_user("trash-preview", "synthetic-trash-password")
    actor = Actor(owner, "user:" + owner)
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == owner))
        titles = ["山间散步 · 一份可以恢复的笔记", "待整理的文章 · 回收站合成验收"]
        if bulk:
            titles = [f"阅读札记 {index:02d} · 批量操作合成文章" for index in range(1, 24)]
            titles += [f"待整理 {index:02d} · 可恢复的合成文章" for index in range(1, 5)]
        for title in titles:
            doc = invoke(
                db,
                actor,
                "kb_create_article",
                {
                    "library_id": library.id,
                    "title": title,
                    "body": "<h2>给灵感留一点空间</h2><p>这是一篇专门用于回收站验收的合成文章。</p><blockquote><p>恢复之后，文字与排版依旧在这里。</p></blockquote><p><strong>阅读、整理、再出发。</strong></p>",
                },
                str(uuid4()),
            )
            if title.startswith("待整理"):
                invoke(
                    db,
                    actor,
                    "kb_trash_document",
                    {
                        "document_id": doc["id"],
                        "expected_hash": doc["content_hash"],
                        "expected_version": doc["lifecycle_version"],
                    },
                    str(uuid4()),
                )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bulk", action="store_true", help="Use the separate 18049 batch-operation fixture")
    args = parser.parse_args()
    initialize(args.bulk)
    import uvicorn

    Path(".local/qa").mkdir(parents=True, exist_ok=True)
    Path(".local/qa/" + ("bulk-trash" if args.bulk else "trash") + "-preview.pid").write_text(str(os.getpid()))
    uvicorn.run("knowledgecenter.app:app", host="127.0.0.1", port=18049 if args.bulk else 18048, access_log=False)
