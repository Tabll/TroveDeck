"""Opt-in long-document fixture for all clients. Use a fresh synthetic database, never pytest's."""

import argparse
import os
import secrets
import socket
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from sqlalchemy import inspect, select

UPGRADE = os.environ.get("KC_RETRIEVAL_UPGRADE") == "1"
DATABASE = "kc_retrieval_upgrade_preview" if UPGRADE else "kc_retrieval_mobile_preview"
ROOT = Path(".local/retrieval-upgrade" if UPGRADE else ".local/retrieval-mobile")
PORT = 18067 if UPGRADE else 18066
BASE = f"http://127.0.0.1:{PORT}"
USERS = ("assistant-preview", "assistant-member")
MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
SEED = ROOT / "seeded"
READY = ROOT / "prepared"


def configure():
    from tools.dev import android_preview as mobile

    os.umask(0o077)
    if ROOT.is_symlink():
        raise SystemExit("Refusing a symlink for the preview root")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    mobile.preview.DATABASE = DATABASE
    mobile.preview.PORT = PORT
    mobile.preview.ROOT = str(ROOT)
    token = ROOT / "worker-token"
    os.environ.update(
        KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{DATABASE}",
        KB_VAULT_DATABASE_URL="",
        KB_DATA_ROOT=str(ROOT),
        KB_SOURCE_ROOT=str(ROOT / "source"),
        KB_VAULT_MACHINE_KEY_FILE=str(ROOT / "vault-machine.json"),
        KB_WORKER_TOKEN_FILE=str(token),
        KB_COLLECTION="synthetic_upgrade_retrieval" if UPGRADE else "synthetic_mobile_retrieval",
        KB_PUBLIC_BASE_URL=BASE,
        KB_SERVICE_URL=BASE,
        KB_SENTRY_DSN="",
        KB_EMBEDDING_REVISION=MODEL_REVISION,
        NO_PROXY="127.0.0.1,localhost",
    )
    from knowledgecenter.config import settings
    from knowledgecenter.db import engine

    cfg, url = settings(), engine().url
    if (
        url.database != DATABASE
        or url.host != "127.0.0.1"
        or url.port != 15440
        or cfg.vault_database_url
        or cfg.database_url_file
        or cfg.vault_database_url_file
        or cfg.qdrant_api_key_file
        or cfg.sentry_dsn
        or cfg.scheduler_enabled
        or cfg.storage_mode != "local-pilot"
        or cfg.environment != "development"
        or cfg.model_url != "http://127.0.0.1:16349"
        or cfg.qdrant_url != "http://127.0.0.1:16348"
        or cfg.public_base_url != BASE
        or cfg.data_root != ROOT
    ):
        raise SystemExit("Refusing non-synthetic settings")
    if bool(inspect(engine()).get_table_names()) != SEED.exists():
        raise SystemExit("Expected a fresh database and preview root, or a matching seeded pair")
    if not token.exists():
        with token.open("x") as file:
            file.write(secrets.token_hex(32))
    return mobile


def owner(db, name):
    from knowledgecenter.common import Actor
    from knowledgecenter.models import User

    user = db.scalars(select(User).where(User.username == name)).one()
    return Actor(user.id, "user:" + user.id, admin=user.is_admin)


def seed():
    from knowledgecenter import embedding
    from knowledgecenter.actions import invoke
    from knowledgecenter.db import transaction
    from knowledgecenter.models import Library, Revision

    def create(actor, action, **data):
        return invoke(db, actor, action, data, str(uuid4()))

    with transaction() as db:
        if UPGRADE:
            # Simulate the last release's persisted binding before any job is claimed.
            if db.scalar(select(Revision.id).limit(1)):
                raise SystemExit("Expected a fresh upgrade fixture")
            binding = embedding.fence(db, exclusive=True)
            legacy = {**binding.current, "parser_version": "kc-parse-1"}
            legacy.pop("chunk_version")
            binding.current = legacy
        for name in USERS:
            actor = owner(db, name)
            library = db.scalars(select(Library).where(Library.owner_id == actor.user_id)).one()
            library.online = True
            page = create(
                actor,
                "kb_create_article",
                library_id=library.id,
                title="售后流程",
                body="<h2>开始</h2><p>操作手册，包含退货与退款。</p>",
            )
            long_body = (
                "<h2>收件说明</h2>"
                + "".join(f"<p>流程说明 {i} · 用于核对远处段落定位。</p>" for i in range(32))
                + "<h2>退款</h2><p>核对前文。</p><p>原卡退回需要<strong>五个工作日</strong>，跟踪编号 CL-042。</p>"
                + "<p>核对后文。</p><table><tr><th>渠道</th><th>到账</th></tr><tr><td>余额退款</td><td>当天</td></tr></table>"
            )
            doc = create(
                actor,
                "kb_create_article",
                library_id=library.id,
                parent_id=page["id"],
                title="收件与退款进度",
                body=long_body,
            )
            create(
                actor,
                "kb_update_document",
                document_id=doc["id"],
                expected_version=doc["lifecycle_version"],
                expected_hash=doc["content_hash"],
                labels=["售后"],
            )
            create(
                actor,
                "kb_create_article",
                library_id=library.id,
                title="机位素材记录",
                search_enabled=False,
                body="<p>供应商保留内部机位。</p>",
            )
            create(
                actor,
                "kb_create_article",
                library_id=library.id,
                title="异地退货政策",
                body="<p>七个自然日内申请异地退货。</p>",
            )
            if name == USERS[0]:
                other = create(actor, "kb_create_library", name="第二空间")
                db.get(Library, other["id"]).online = True
                create(
                    actor,
                    "kb_create_article",
                    library_id=other["id"],
                    title="另一空间的手册",
                    body="<h2>说明</h2><p>另一空间也提到 CL-042，必须隔离。</p>",
                )
    SEED.write_text("synthetic\n")


def prepare():
    from knowledgecenter import app, worker  # noqa: F401 -- register the business actions
    from knowledgecenter.actions import invoke
    from knowledgecenter.db import transaction
    from knowledgecenter.models import Document, Library

    if not SEED.exists() or READY.exists():
        raise SystemExit("Start the preview and prepare this fixture only once")
    with closing(worker.qdrant()) as client:
        for _ in range(12):
            job = worker.call("jobs/claim", {})["job"]
            if not job:
                break
            worker.process(job, client)
    with transaction() as db:
        docs = list(db.scalars(select(Document)))
        if len(docs) != 11 or any(doc.status != "ready" for doc in docs):
            raise SystemExit("Expected eleven fully parsed synthetic documents before client tests")
        for name in USERS:
            actor = owner(db, name)
            policy = db.scalars(
                select(Document)
                .join(Library)
                .where(
                    Library.owner_id == actor.user_id,
                    Document.title == "异地退货政策",
                )
            ).one()
            invoke(
                db,
                actor,
                "kb_update_article",
                {
                    "document_id": policy.id,
                    "expected_version": policy.lifecycle_version,
                    "expected_hash": policy.content_hash,
                    "title": policy.title,
                    "body": "<p>最新规则为十个自然日内申请异地退货。</p>",
                },
                str(uuid4()),
            )
    READY.write_text("stale policies are intentional\n")
    print("Prepared eleven documents and left the two new policy revisions queued.")


def titles():
    """Make a second page of human-only title matches without changing retrieval coverage."""
    from knowledgecenter import app  # noqa: F401 -- register the business actions
    from knowledgecenter.actions import invoke
    from knowledgecenter.db import transaction
    from knowledgecenter.models import Document, Library

    if not READY.exists():
        raise SystemExit("Prepare the indexed fixture first")
    with transaction() as db:
        actor = owner(db, USERS[0])
        library = db.scalars(
            select(Library)
            .join(Document)
            .where(Library.owner_id == actor.user_id, Document.title == "收件与退款进度")
        ).one()
        existing = set(db.scalars(select(Document.title).where(Document.library_id == library.id)))
        for i in range(1, 22):
            title = f"验收目录 {i:02}"
            if title not in existing:
                invoke(
                    db,
                    actor,
                    "kb_create_article",
                    {
                        "library_id": library.id,
                        "title": title,
                        "search_enabled": False,
                        "body": f"<p>仅用于核对标题翻页 {i:02}。</p>",
                    },
                    str(uuid4()),
                )
    print("Ready for two-page title lookup. Do not start a continuous worker.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("serve", "prepare", "titles"))
    args = parser.parse_args()
    if args.command in {"prepare", "titles"}:
        if UPGRADE:
            raise SystemExit("Use the upgrade test, not the mobile fixture")
        configure()
        if args.command == "prepare":
            prepare()
        else:
            titles()
        return

    import uvicorn

    # Bind before touching the new database so the normal Android preview cannot be displaced.
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", PORT))
        listener.listen()
        mobile = configure()
        app = mobile.initialize()
        if not SEED.exists():
            seed()
        uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, access_log=False)).run(
            sockets=[listener]
        )


if __name__ == "__main__":
    main()
