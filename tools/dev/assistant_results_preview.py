"""Dedicated synthetic source/artifact preview. Never run pytest against this database."""

import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.dev import assistant_preview as preview  # noqa: E402

preview.COMPOSER = True
preview.PORT = 18062
preview.DATABASE = "kc_assistant_results_preview_20261115"
preview.ROOT = ".local/assistant-results-preview"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{preview.DATABASE}",
    KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{preview.PORT}", KB_DATA_ROOT=preview.ROOT,
    KB_SOURCE_ROOT=preview.ROOT + "/source", KB_VAULT_MACHINE_KEY_FILE=preview.ROOT + "/vault-machine.json",
)


def initialize():
    from sqlalchemy import select

    from knowledgecenter.actions import invoke
    from knowledgecenter.common import Actor
    from knowledgecenter.db import transaction
    from knowledgecenter.models import Document, Library, User
    from tools.dev import assistant_fixture

    assistant_fixture.results_demo = True
    app = preview.initialize()
    with transaction() as db:
        owner = db.scalar(select(User).where(User.username == "assistant-preview"))
        library = db.scalar(select(Library).where(Library.owner_id == owner.id))
        if db.scalar(select(Document.id).where(Document.library_id == library.id).limit(1)):
            return app
        library.name = "产品与知识"
        actor = Actor(owner.id, "user:" + owner.id, admin=True)
        for title, body, enabled in [
            ("可信知识工作台 · 设计原则", "# 设计原则\n\n## 来源可追溯\n\n回答需要引用实际读取的资料与版本。\n\n## 写入先确认\n\n建议先成为可审阅成果，本人确认后再创建待办。\n\n## 版本可恢复\n\n文档先保存私人草稿，再明确发布。", True),
            ("阅读与创作节奏", "# 保留思考的过程\n\n先阅读，记录关键事实，核对来源，再形成自己的结论。\n\n每周回顾一次，把明确的行动列为待办。", True),
            ("私人资料 · 仅供本人阅读", "这篇合成文档不参与搜索，不向助手开放。", False),
        ]:
            invoke(db, actor, "kb_create_article", {"library_id": library.id, "title": title,
                "body": body, "format": "markdown", "search_enabled": enabled}, str(uuid4()))
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(initialize(), host="127.0.0.1", port=preview.PORT, access_log=False)
