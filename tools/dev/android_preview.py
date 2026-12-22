"""Android's isolated real REST/SSE/ASR preview. Never points at production."""

import os
from pathlib import Path
from uuid import uuid4

from tools.dev import speech_preview

preview = speech_preview.preview
preview.PORT = 18066
preview.DATABASE = "kc_android_preview_20261117"
preview.ROOT = ".local/android-preview"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{preview.DATABASE}",
    KB_PUBLIC_BASE_URL=f"http://127.0.0.1:{preview.PORT}",
    KB_DATA_ROOT=preview.ROOT,
    KB_SOURCE_ROOT=preview.ROOT + "/source",
    KB_VAULT_MACHINE_KEY_FILE=preview.ROOT + "/vault-machine.json",
    KB_STORAGE_MODE="local-pilot",
)


def initialize():
    from sqlalchemy import select

    from knowledgecenter.actions import invoke
    from knowledgecenter.common import Actor
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import Account, Book, Document, Library, Todo, TodoList, User

    assert engine().url.database == preview.DATABASE and engine().url.port == 15440
    marker = Path(preview.ROOT) / "android-seeded"
    app = speech_preview.initialize()
    if marker.exists():
        return app
    with transaction() as db:
        owner = db.scalar(select(User).where(User.username == "assistant-preview"))
        actor = Actor(owner.id, "user:" + owner.id, admin=True)
        library = db.scalar(select(Library).where(Library.owner_id == owner.id))
        if not db.scalar(select(Document.id).where(Document.library_id == library.id)):
            invoke(
                db,
                actor,
                "kb_create_article",
                {
                    "library_id": library.id,
                    "title": "欢迎来到你的知识空间",
                    "format": "html",
                    "body": "<h1>让知识成为行动</h1><p>这是 Android 独立合成预览。你可以阅读、编辑，也可以让助手整理下一步。</p><h2>从一篇好文档开始</h2><ul><li>图文排版与私人草稿</li><li>可追溯的来源与版本</li><li>每一次重要写入，由你确认</li></ul><blockquote>清晰、有序、安心。</blockquote><table><tbody><tr><th>模块</th><th>用途</th></tr><tr><td>知识</td><td>沉淀与检索</td></tr><tr><td>待办</td><td>将想法付诸行动</td></tr></tbody></table>",
                },
                str(uuid4()),
            )
            invoke(
                db,
                actor,
                "kb_create_article",
                {
                    "library_id": library.id,
                    "title": "本周阅读笔记",
                    "format": "markdown",
                    "body": "# 本周阅读笔记\n\n把信息变成可以继续使用的知识。\n\n- 保留来源\n- 写下自己的理解\n- 安排下一步行动\n\n**这是一份合成演示文档。**",
                },
                str(uuid4()),
            )
        book = db.scalar(select(Book).where(Book.owner_id == owner.id))
        if not db.scalar(select(Account.id).where(Account.book_id == book.id)):
            invoke(
                db,
                actor,
                "finance_create_account",
                {
                    "book_id": book.id,
                    "name": "日常资金 · 合成",
                    "opening_date": "2026-11-17",
                    "opening_balance": "12800.00",
                },
                str(uuid4()),
            )
        todo_list = db.scalar(select(TodoList).where(TodoList.owner_id == owner.id))
        if not db.scalar(select(Todo.id).where(Todo.list_id == todo_list.id)):
            for title in ["整理本周的阅读笔记", "试试助手的语音输入", "为下一次灵感留一点空间"]:
                invoke(db, actor, "todo_create_item", {"list_id": todo_list.id, "title": title}, str(uuid4()))
    with transaction(vault=True) as db:
        invoke(
            db,
            actor,
            "secrets_create",
            {
                "name": "演示服务 · 合成凭据",
                "username": "demo-user",
                "password": "synthetic-only-not-a-real-secret",
                "url": "https://example.com",
                "notes": "仅用于模拟器设备认证验收",
            },
            str(uuid4()),
        )
    marker.write_text("synthetic Android preview; do not reset\n")
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(initialize(), host="127.0.0.1", port=preview.PORT, access_log=False)
