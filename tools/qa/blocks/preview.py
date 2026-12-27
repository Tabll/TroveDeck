"""A dedicated synthetic 18066 workspace. Never upgrades or resets an existing preview."""

import os
import socket
from pathlib import Path
from uuid import uuid4

from sqlalchemy import inspect, select

DATABASE = "kc_workspace_p2_preview_20261227"
ROOT = Path(".local/workspace-p2-preview")
BASE = "http://127.0.0.1:18066"


def initialize():
    from tools.dev import android_preview as mobile

    os.umask(0o077)
    if ROOT.resolve() != Path.cwd() / ROOT:
        raise SystemExit("Refusing a symlink for the preview root")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(f.is_symlink() for f in ROOT.iterdir()):
        raise SystemExit("Refusing a symlink in the preview root")
    mobile.preview.PORT = 18066
    mobile.preview.DATABASE = DATABASE
    mobile.preview.ROOT = str(ROOT)
    os.environ.update(
        KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{DATABASE}",
        KB_VAULT_DATABASE_URL="",
        KB_PUBLIC_BASE_URL=BASE,
        KB_SERVICE_URL=BASE,
        KB_SENTRY_DSN="",
        KB_WORKER_TOKEN_FILE=str(ROOT / "worker-token"),
        NO_PROXY="127.0.0.1,localhost",
        KB_DATA_ROOT=str(ROOT),
        KB_SOURCE_ROOT=str(ROOT / "source"),
        KB_VAULT_MACHINE_KEY_FILE=str(ROOT / "vault-machine.json"),
    )
    from knowledgecenter.actions import invoke
    from knowledgecenter.common import Actor
    from knowledgecenter.config import settings
    from knowledgecenter.db import engine, transaction
    from knowledgecenter.models import Library, User

    cfg = settings()
    url = engine().url
    if (
        url.database != DATABASE
        or url.port != 15440
        or url.host != "127.0.0.1"
        or cfg.vault_database_url
        or cfg.database_url_file
        or cfg.vault_database_url_file
        or cfg.sentry_dsn
        or cfg.qdrant_api_key_file
        or cfg.model_url != "http://127.0.0.1:16349"
        or cfg.qdrant_url != "http://127.0.0.1:16348"
        or cfg.scheduler_enabled
        or cfg.environment != "development"
        or cfg.public_base_url != BASE
        or cfg.storage_mode != "local-pilot"
        or cfg.data_root != ROOT
        or cfg.source_root != ROOT / "source"
        or cfg.vault_machine_key_file != ROOT / "vault-machine.json"
    ):
        raise SystemExit("Refusing non-synthetic settings")
    marker = ROOT / "workspace-seeded"
    if bool(inspect(engine()).get_table_names()) != marker.exists():
        raise SystemExit("Expected a fresh preview database or a matching seed")
    app = mobile.initialize()
    if marker.exists():
        return app
    with transaction() as db:
        for username in ("assistant-preview", "assistant-member"):
            owner = db.scalar(select(User).where(User.username == username))
            actor = Actor(owner.id, "user:" + owner.id, admin=owner.is_admin)
            library = db.scalar(select(Library).where(Library.owner_id == owner.id))

            def create(title, body, **options):
                return invoke(
                    db,
                    actor,
                    "kb_create_article",
                    {"library_id": library.id, "title": title, "body": body, **options},
                    str(uuid4()),
                )

            target = create(
                "季度回顾 · 改进计划",
                "<h2>客户体验</h2><p>退货申请须在<strong>七天</strong>内确认。</p>"
                "<p>负责人每周检查服务记录。</p><h2>本月指标</h2>"
                "<table><tr><th>团队</th><th>已确认</th></tr><tr><td>售后</td><td>32</td></tr></table>",
            )
            item = invoke(db, actor, "kb_read_blocks", {"document_id": target["id"]})["items"][1]
            href = f"/app/knowledge?id={target['id']}&block={item['block_id']}"
            create("售后操作指南", f'<h2>退货</h2><p>请查看<a href="{href}&embed=1">最新处理要求</a>。</p>')
            create("仅供阅读 · 工作草记", "<p>仅限本人浏览。</p>", search_enabled=False)
            page = create("项目简报 · 范本", "<h2>{{项目}}</h2><p>负责人 {{负责人}}</p><p>本周进展</p>")
            invoke(
                db,
                actor,
                "kb_save_template",
                {
                    "document_id": page["id"],
                    "name": "项目简报",
                    "expected_hash": page["content_hash"],
                    "expected_version": page["lifecycle_version"],
                },
                str(uuid4()),
            )
    marker.write_text("synthetic\n")
    return app


if __name__ == "__main__":
    import uvicorn

    os.umask(0o077)
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", 18066))
    uvicorn.run(initialize(), host="127.0.0.1", port=18066, access_log=False, log_level="warning")
