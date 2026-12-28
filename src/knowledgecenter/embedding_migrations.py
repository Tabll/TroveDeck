"""Worker-owned shadow rebuilds. SQL publication is separate from index cutover."""

from sqlalchemy import func, select

from . import backup_health, embedding
from .common import Problem, audit, expected, fields, idempotent
from .db import transaction
from .embedding_config import admin_only, descriptor
from .models import Chunk, Document, EmbeddingMigration, EmbeddingProfile, Job, Library, now, uid
from .storage import fence as storage_fence
from .storage import read_original


def public(db, row):
    counts = dict(
        db.execute(
            select(Job.state, func.count()).where(Job.embedding_migration_id == row.id).group_by(Job.state)
        ).all()
    )
    jobs = db.execute(
        select(Job.document_id, Job.error_code)
        .where(Job.embedding_migration_id == row.id, Job.state == "failed")
        .limit(20)
    ).all()
    usage = {}
    for value in db.scalars(select(Job.embedding_usage).where(Job.embedding_migration_id == row.id)):
        usage = embedding.merge_usage(usage, value)
    return {
        **fields(
            row, "id", "source", "destination", "state", "version", "error_code", "created_at", "updated_at"
        ),
        "total": sum(counts.values()),
        "completed": counts.get("done", 0),
        "failed": counts.get("failed", 0),
        "usage": usage,
        "failures": [{"document_id": job.document_id, "code": job.error_code} for job in jobs],
    }


def refresh(db, row):
    embedding.expire_jobs(db)
    if row and row.state == "running":
        states = list(db.scalars(select(Job.state).where(Job.embedding_migration_id == row.id)))
        if "failed" in states:
            row.state, row.error_code = "failed", "embedding_rebuild_failed"
        elif all(state == "done" for state in states):
            row.state = "ready"
        if row.state != "running":
            row.version += 1
            row.updated_at = now()


def start(actor, target_id, version, key):
    from .knowledge import qdrant

    admin_only(actor)
    with transaction() as db:
        storage = storage_fence(db, exclusive=True)
        binding = embedding.fence(db, exclusive=True)

        def execute():
            if backup_health.rotating():
                raise Problem("backup_busy", "请等待备份轮换结束后再重建索引", 409)
            if binding.version != version or binding.migration_id or storage.migration_id:
                raise Problem("version_conflict", "已有迁移或配置已变化，请刷新后重试", 409)
            if settings_restore():
                raise Problem("restore_read_only", "恢复环境不启动索引迁移", 409)
            embedding.expire_jobs(db)
            if db.scalar(
                select(Job.id)
                .join(Document)
                .where(Job.state.in_(["queued", "running"]), Job.embedding_migration_id.is_(None), Document.search_enabled.is_(True))
                .limit(1)
            ):
                raise Problem("embedding_import_busy", "请先完成或处理当前资料导入，再重建索引", 409)
            documents = list(
                db.scalars(select(Document).where(Document.deleted_at.is_(None), Document.search_enabled.is_(True)).order_by(Document.id))
            )
            if any(not doc.active_revision or doc.status != "ready" for doc in documents):
                raise Problem(
                    "embedding_documents_not_ready", "有资料尚未完成索引，请重试导入或移入回收站后迁移", 409
                )
            if len(documents) > 20000:
                raise Problem("embedding_limit", "超过 20000 份资料，请使用分批维护流程", 409)
            if target_id:
                with transaction(vault=True) as secret_db:
                    profile = secret_db.get(EmbeddingProfile, target_id)
                    if not profile or profile.tested_version != profile.version:
                        raise Problem("embedding_not_tested", "请先测试目标模型", 409)
                    target = descriptor(profile)
            else:
                target = embedding.local_descriptor()
            embedding.require_cloud(binding, target)
            migration_id = uid()
            target["collection"] = "kb_embed_" + migration_id.replace("-", "")
            embedding.ensure_collection(qdrant(), target)
            row = EmbeddingMigration(
                id=migration_id, owner_id=actor.user_id, source=binding.current, destination=target
            )
            db.add(row)
            # Invalidate scans that collected a filesystem snapshot before the
            # write fence and might report it after a later cancel/cutover.
            for library in db.scalars(select(Library)):
                library.scan_generation += 1
            for job in db.scalars(select(Job).join(Document).where(Document.search_enabled.is_(False), Job.state == "running")):
                job.state, job.lease_token = "superseded", None
                db.add(Job(document_id=job.document_id))
            for doc in documents:
                db.add(
                    Job(
                        document_id=doc.id,
                        embedding_migration_id=row.id,
                        embedding_context={
                            "target": target,
                            "source_revision": doc.active_revision,
                            "content_hash": doc.content_hash,
                            "lifecycle_version": doc.lifecycle_version,
                            "binding_version": binding.version,
                        },
                    )
                )
            binding.migration_id = row.id
            binding.version += 1
            audit(
                db,
                actor,
                "embedding.migration_started",
                row.id,
                profile_id=target_id,
                documents=len(documents),
            )
            db.flush()
            refresh(db, row)
            return public(db, row)

        return idempotent(
            db, actor, "embedding_migration_start", {"target_id": target_id, "version": version}, key, execute
        )


def settings_restore():
    from .config import settings

    return settings().environment == "restore"


def change(actor, migration_id, action, version, key):
    from qdrant_client import models as qm

    from .embedding_provider import validate_vectors
    from .knowledge import qdrant

    admin_only(actor)
    with transaction() as db:
        storage_fence(db, exclusive=True)
        binding = embedding.fence(db, exclusive=True)

        def execute():
            row = db.get(EmbeddingMigration, migration_id, with_for_update=True)
            if not row or binding.migration_id != row.id:
                raise Problem("not_found", "活动迁移不存在", 404)
            expected(row, version)
            jobs = list(
                db.scalars(
                    select(Job)
                    .where(Job.embedding_migration_id == row.id)
                    .order_by(Job.document_id)
                    .with_for_update()
                )
            )
            if action == "pause" and row.state == "running":
                row.state = "paused"
            elif action == "resume" and row.state in {"paused", "failed"}:
                embedding.require_cloud(binding, row.destination)
                if row.destination["profile_id"]:
                    from .embedding_config import runtime_profile

                    runtime_profile(row.destination)
                for job in jobs:
                    if job.state != "done":
                        job.state, job.lease_token, job.error_code = "queued", None, None
                row.state, row.error_code = "running", None
            elif action == "cancel":
                for job in jobs:
                    if job.state != "done":
                        job.state, job.lease_token = "cancelled", None
                row.state = "cancelled"
                binding.migration_id = None
                binding.version += 1
            elif action == "switch" and row.state == "ready":
                if settings_restore():
                    raise Problem("restore_read_only", "恢复环境不切换索引", 409)
                target = row.destination
                embedding.require_cloud(binding, target)
                if target["profile_id"]:
                    from .embedding_config import runtime_profile

                    runtime_profile(target)
                index = qdrant()
                embedding.ensure_collection(index, target, create=False)
                ids = set(db.scalars(select(Document.id).where(Document.deleted_at.is_(None), Document.search_enabled.is_(True))))
                if ids != {job.document_id for job in jobs}:
                    raise Problem("embedding_source_changed", "资料范围已变化，请取消后重新迁移", 409)
                for job in jobs:
                    doc = db.get(Document, job.document_id, with_for_update=True)
                    context = job.embedding_context
                    if (
                        job.state != "done"
                        or doc.content_hash != context["content_hash"]
                        or doc.active_revision != context["source_revision"]
                        or doc.lifecycle_version != context["lifecycle_version"]
                    ):
                        raise Problem(
                            "embedding_source_changed", "资料内容或状态已变化，请取消后重新迁移", 409
                        )
                    read_original(
                        db, db.get(Library, doc.library_id), doc.source_path, checksum=doc.content_hash
                    )
                    revision = embedding.revision_for(doc.content_hash, target)
                    chunks = list(
                        db.scalars(
                            select(Chunk).where(Chunk.document_id == doc.id, Chunk.revision == revision)
                        )
                    )
                    condition = qm.Filter(
                        must=[
                            qm.FieldCondition(key="document_id", match=qm.MatchValue(value=doc.id)),
                            qm.FieldCondition(key="revision", match=qm.MatchValue(value=revision)),
                        ]
                    )
                    if not chunks or index.count(
                        target["collection"], count_filter=condition, exact=True
                    ).count != len(chunks):
                        raise Problem("embedding_index_incomplete", "目标索引不完整，未切换", 409)
                    for offset in range(0, len(chunks), 32):
                        group = chunks[offset : offset + 32]
                        points = index.retrieve(
                            target["collection"],
                            ids=[c.id for c in group],
                            with_payload=True,
                            with_vectors=True,
                        )
                        if {str(p.id) for p in points} != {c.id for c in group} or any(
                            p.payload.get("library_id") != doc.library_id
                            or p.payload.get("document_id") != doc.id
                            or p.payload.get("revision") != revision
                            for p in points
                        ):
                            raise Problem("embedding_index_incomplete", "目标向量与文档不匹配，未切换", 409)
                        vectors = [
                            {
                                "dense": p.vector["dense"],
                                **({"sparse": p.vector["sparse"].model_dump()} if target["sparse"] else {}),
                            }
                            for p in points
                        ]
                        validate_vectors(vectors, len(group), target["dimensions"], sparse=target["sparse"])
                    doc.active_revision = revision
                    doc.updated_at = now()
                binding.current = target
                binding.migration_id = None
                binding.version += 1
                row.state = "completed"
            else:
                raise Problem("embedding_state_changed", "此操作不适用于当前状态，请刷新", 409)
            if action == "pause":
                for job in jobs:
                    if job.state == "running":
                        job.state, job.lease_token = "queued", None
            row.version += 1
            row.updated_at = now()
            audit(db, actor, "embedding.migration_" + action, row.id)
            db.flush()
            return public(db, row)

        return idempotent(
            db,
            actor,
            "embedding_migration_change",
            {"id": migration_id, "action": action, "version": version},
            key,
            execute,
        )
