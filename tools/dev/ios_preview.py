"""Dedicated iOS integration fixture: 18055 / kc_ios_preview_20261022 only."""
import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.dev import assistant_preview as preview  # noqa: E402

preview.PORT = 18055
preview.DATABASE = "kc_ios_preview_20261022"
preview.ROOT = ".local/ios-preview"
preview.COMPOSER = True
os.environ.update(
    KB_DATABASE_URL="postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/kc_ios_preview_20261022",
    KB_PUBLIC_BASE_URL="http://127.0.0.1:18055",
    KB_DATA_ROOT=preview.ROOT,
    KB_SOURCE_ROOT=preview.ROOT + "/source",
    KB_VAULT_MACHINE_KEY_FILE=preview.ROOT + "/vault-machine.json",
    KB_STORAGE_MODE="local-pilot",
)


def initialize():
    app = preview.initialize()
    from sqlalchemy import select

    from knowledgecenter.actions import invoke
    from knowledgecenter.common import Actor
    from knowledgecenter.db import transaction
    from knowledgecenter.models import Account, Book, Document, Library, User

    with transaction() as db:
        owner = db.scalar(select(User).where(User.username == "assistant-preview"))
        actor = Actor(owner.id, "user:" + owner.id, admin=True)
        library = db.scalar(select(Library).where(Library.owner_id == owner.id))
        if not db.scalar(select(Document.id).where(Document.library_id == library.id)):
            invoke(db, actor, "kb_create_article", {"library_id": library.id, "title": "原生客户端验收", "format": "markdown", "body": "# iOS 合成资料\n仅用于隔离验收。"}, str(uuid4()))
        book = db.scalar(select(Book).where(Book.owner_id == owner.id))
        if not db.scalar(select(Account.id).where(Account.book_id == book.id)):
            invoke(db, actor, "finance_create_account", {"book_id": book.id, "name": "合成资金账户", "opening_date": "2026-10-22", "opening_balance": "1000.00"}, str(uuid4()))
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(initialize(), host="127.0.0.1", port=18055, access_log=False)
