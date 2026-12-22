"""Isolated document drafts/history preview on 18061. Never use this database for pytest."""

import os
from pathlib import Path
from uuid import uuid4

PORT = 18061
DATABASE = "kc_document_history_preview_20261115"
ROOT = Path(".local/document-history-preview")
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{DATABASE}",
    KB_ENVIRONMENT="development", KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{PORT}",
    KB_DATA_ROOT=str(ROOT), KB_SOURCE_ROOT=str(ROOT / "source"),
    KB_VAULT_MACHINE_KEY_FILE=str(ROOT / "vault-machine.json"),
    KB_MODEL_URL="http://127.0.0.1:16349", KB_QDRANT_URL="http://127.0.0.1:16348",
    KB_SCHEDULER_ENABLED="false",
)


def initialize():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select

    from knowledgecenter import vault
    from knowledgecenter.actions import invoke
    from knowledgecenter.app import app
    from knowledgecenter.cli import create_user
    from knowledgecenter.common import Actor
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import Library, User

    assert engine().url.database == DATABASE and engine().url.port == 15440
    (ROOT / "source").mkdir(mode=0o700, parents=True, exist_ok=True)
    machine = ROOT / "vault-machine.json"
    if not machine.exists():
        vault.save_private(machine, {"format_version": 1, "machine_key_id": str(uuid4()), "key": vault.encoded(os.urandom(32))})
    command.upgrade(Config("alembic.ini"), "head")
    with transaction() as db:
        if db.scalar(select(User.id).limit(1)):
            return app
    owner = create_user("document-preview", "synthetic-document-password")
    actor = Actor(owner, "user:" + owner, admin=True)
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == owner))
        library.name, library.description = "创作与知识", "整理想法、持续写作，每一次修改都有迹可循。"
        def write(name, payload):
            return invoke(db, actor, name, payload, str(uuid4()))
        doc = write("kb_create_article", {"library_id": library.id, "title": "让创作持续生长", "body": "<h2>从一个想法开始</h2><p>这是一份合成演示文档，用于验证草稿恢复与版本管理。</p><h2>本周计划</h2><ul><li><p>完善设计原则</p></li><li><p>记录用户反馈</p></li></ul>", "search_enabled": False})
        doc = write("kb_update_article", {"document_id": doc["id"], "expected_hash": doc["content_hash"], "expected_version": doc["lifecycle_version"], "title": "让创作持续生长", "body": "<h2>从一个想法开始</h2><p>用清晰的结构，保留每一次思考。</p><h2>本周计划</h2><ul><li><p>完善设计原则</p></li><li><p>记录用户反馈</p></li><li><p>验证自动保存与恢复</p></li></ul><blockquote><p>专注内容，让系统记住修改。</p></blockquote>"})
        write("article_save_draft", {"draft_id": str(uuid4()), "account_id": owner, "expected_version": 0, "library_id": library.id, "title": "我的未完成想法", "body": "<h2>还在酝酿的思考</h2><p>这是尚未发布的草稿，可以继续编辑，也可以明确丢弃。</p>", "search_enabled": False})
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(initialize(), host="127.0.0.1", port=PORT, access_log=False)
