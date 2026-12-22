"""Synthetic membership console on 18057; never use this database for pytest."""
import hashlib
import os
from datetime import timedelta
from pathlib import Path

import embedding_preview as driver

driver.ROOT = Path(".local/membership-preview")
driver.DATABASE = "kc_membership_preview_20261025"
os.environ.update(
    KB_DATABASE_URL=f"postgresql+psycopg://kc_test:synthetic-test-password@127.0.0.1:15440/{driver.DATABASE}",
    KB_PUBLIC_BASE_URL="http://127.0.0.1:18057", KB_DATA_ROOT=str(driver.ROOT),
    KB_SOURCE_ROOT=str(driver.ROOT / "source"), KB_BACKUP_ROOT=str(driver.ROOT / "backups"),
    KB_VAULT_MACHINE_KEY_FILE=str(driver.ROOT / "vault-machine.json"),
    KB_WORKER_TOKEN_FILE=str(driver.ROOT / "worker-token"), KB_MODEL_URL="http://127.0.0.1:18057/demo",
    KB_SERVICE_URL="http://127.0.0.1:18057",
)


def initialize():
    (driver.ROOT / "source").mkdir(mode=0o700, parents=True, exist_ok=True)
    app = driver.initialize()
    from sqlalchemy import select

    from knowledgecenter import membership as m
    from knowledgecenter.auth import hash_password
    from knowledgecenter.common import Actor
    from knowledgecenter.db import transaction
    from knowledgecenter.knowledge import ingest_path
    from knowledgecenter.models import Library, TokenCharge, User, now

    with transaction() as db:
        if db.scalar(select(User).where(User.username == "demo-free")):
            return app
        admin = db.scalar(select(User).where(User.is_admin.is_(True)))
        actor = Actor(admin.id, "user:" + admin.id, admin=True)
        admin.display_name = "会员运营演示"
        m.defaults(db)
        plan = m.save_plan(db, actor, m.PlanInput(name="专业版", description="为持续创作与知识积累提供更充足的空间。", limits=m.Limits(token_limit=1000000, storage_bytes=5*1024**3, document_limit=1000, library_limit=20, file_bytes=50*1024**2)))
        m.save_plan(db, actor, m.PlanInput(name="进阶版", description="面向更深入的研究与更频繁的 AI 工作。", limits=m.Limits(token_limit=5000000, storage_bytes=20*1024**3, document_limit=10000, library_limit=100, file_bytes=50*1024**2)))
        for i, (name, label) in enumerate([("free", "林间笔记"), ("vip", "陈思远"), ("expired", "周然"), ("disabled", "停用演示"), ("limited", "额度演示")]):
            user = User(username="demo-"+name, display_name=label, password_hash=hash_password("synthetic-member-password"), is_admin=False)
            db.add(user)
            db.flush()
            library = Library(owner_id=user.id, name="个人资料", directory=user.id)
            db.add(library)
            db.flush()
            from knowledgecenter.storage import current, library_key
            store = current(db, write=True)
            store.put(library_key(library,".kb-source-id"),library.source_id.encode(),immutable=True)
            if name in {"vip", "expired"}:
                m.change_member(db, actor, user.id, m.MemberChange(action="grant", plan_id=plan["id"], expected_version=1, days=90, reason="合成预览开通"))
                if name == "expired":
                    m.current_grant(db,user.id).expires_at = now()-timedelta(days=1)
            if name == "disabled":
                user.disabled_at = now()
            if name != "disabled":
                raw = ("这是本机会员功能的合成验收资料。\n" * (100*(i+1))).encode()
                store.put(library_key(library, "合成资料.txt"), raw)
                ingest_path(db, library, "合成资料.txt", hashlib.sha256(raw).hexdigest(), len(raw))
            tokens = 99500 if name == "limited" else 14750*(i+1)
            db.add(TokenCharge(owner_id=user.id, reference="fixture:"+name, source="assistant",model="Synthetic · 演示模型",state="settled",reserved_tokens=tokens,charged_tokens=tokens,usage={"input_tokens":tokens-1500,"output_tokens":1500,"total_tokens":tokens,"cache_read_tokens":1200,"cache_write_tokens":0,"reasoning_tokens":400},finished_at=now()))
            if name == "vip":
                db.add(TokenCharge(owner_id=user.id, reference="fixture:unknown", source="embedding",model="Synthetic · 图文检索",state="unknown",reserved_tokens=3200,charged_tokens=3200,usage={},finished_at=now()))
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(initialize(), host="127.0.0.1", port=18057, access_log=False)
