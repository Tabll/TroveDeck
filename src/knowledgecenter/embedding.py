"""Transactional model/index binding, shared by queries, imports and migration."""

import hashlib
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import models as qm
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from .common import Problem
from .config import settings
from .models import EmbeddingBinding, EmbeddingMigration, Job

LOCK = 62002216


def local_descriptor():
    cfg = settings()
    return {
        "profile_id": None,
        "name": "本地 BGE-M3",
        "protocol": "local",
        "model": cfg.embedding_model,
        "revision": cfg.embedding_revision,
        "dimensions": 1024,
        "sparse": True,
        "supports_images": False,
        "parser_version": "kc-parse-1",
        "collection": cfg.collection,
        "legacy_collection": cfg.collection,
    }


def reading_descriptor():
    return {**local_descriptor(), "protocol": "reading", "model": "local-parser", "revision": "kc-reading-1", "name": "仅阅读 · 本地解析", "index_enabled": False}


def fence(db, *, write=False, exclusive=False):
    function = "pg_advisory_xact_lock" if exclusive else "pg_advisory_xact_lock_shared"
    db.execute(text(f"SELECT {function}(:key)"), {"key": LOCK})
    if not db.get(EmbeddingBinding, "knowledge"):
        db.execute(
            insert(EmbeddingBinding)
            .values(scope="knowledge", current=local_descriptor(), version=1, cloud_enabled=True)
            .on_conflict_do_nothing()
        )
    binding = db.scalar(
        select(EmbeddingBinding)
        .where(EmbeddingBinding.scope == "knowledge")
        .execution_options(populate_existing=True)
    )
    if write and binding.migration_id:
        raise Problem(
            "embedding_migrating", "检索索引正在重建，资料写入暂时暂停；仍可检索，管理员可继续或取消迁移", 409
        )
    return binding


def require_cloud(binding, target):
    if target["profile_id"] and (not binding.cloud_enabled or settings().environment == "restore"):
        raise Problem("embedding_cloud_paused", "恢复环境已暂停云端检索，请管理员确认后重新启用", 503)


def revision_for(content_hash, target):
    from .knowledge import CHUNK_VERSION

    return hashlib.sha256(
        (content_hash + target["parser_version"] + CHUNK_VERSION + target["revision"]).encode()
    ).hexdigest()


def chunk_id(document_id, revision, position):
    return str(uuid5(NAMESPACE_URL, f"{document_id}:{revision}:{position}"))


def ensure_collection(client, target, *, create=True):
    name = target["collection"]
    if not client.collection_exists(name):
        if not create:
            raise Problem("embedding_index_missing", "目标索引尚未建立", 409)
        options = {
            "vectors_config": {
                "dense": qm.VectorParams(size=target["dimensions"], distance=qm.Distance.COSINE)
            }
        }
        if target["sparse"]:
            options["sparse_vectors_config"] = {
                "sparse": qm.SparseVectorParams(index=qm.SparseIndexParams(on_disk=False))
            }
        client.create_collection(name, **options)
    config = client.get_collection(name).config.params
    if (
        config.vectors["dense"].size != target["dimensions"]
        or config.vectors["dense"].distance != qm.Distance.COSINE
        or bool((config.sparse_vectors or {}).get("sparse")) != target["sparse"]
    ):
        raise Problem("embedding_index_mismatch", "索引维度或向量类型不匹配", 409)
    for key in ("library_id", "document_id", "revision"):
        client.create_payload_index(name, key, field_schema=qm.PayloadSchemaType.KEYWORD, wait=True)


def job_context(db, job):
    binding = fence(db)
    context = job.embedding_context
    if context is None:
        context = {"target": binding.current, "binding_version": binding.version}
    if job.embedding_migration_id:
        migration = db.get(EmbeddingMigration, job.embedding_migration_id)
        if not migration or migration.state != "running" or binding.migration_id != migration.id:
            raise Problem("stale_job", "索引迁移已暂停或结束", 409)
    elif binding.migration_id or context["binding_version"] != binding.version:
        raise Problem("stale_job", "导入模型绑定已经变化", 409)
    require_cloud(binding, context["target"])
    from .models import Document
    doc = db.get(Document, job.document_id)
    if not doc or doc.deleted_at or context["target"].get("index_enabled", True) != doc.search_enabled:
        raise Problem("stale_job", "文档检索设置已变化", 409)
    return context


def merge_usage(old, new):
    result = dict(old)
    for key, value in new.items():
        result[key] = (
            merge_usage(result.get(key, {}), value) if isinstance(value, dict) else result.get(key, 0) + value
        )
    return result


def expire_jobs(db):
    from .models import Document, Library, now

    candidates = db.execute(
        select(Job.id, Document.library_id)
        .join(Document)
        .where(Job.state == "running", Job.lease_until < now())
    ).all()
    for job_id, library_id in candidates:
        # Match publication/lifecycle lock order; never hold a Job lock while
        # waiting for a document that a concurrent purge may already own.
        if not db.scalar(select(Library).where(Library.id == library_id).with_for_update(skip_locked=True)):
            continue
        job = db.scalar(
            select(Job)
            .where(Job.id == job_id)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if not job or job.state != "running" or job.lease_until >= now():
            continue
        cloud = bool((job.embedding_context or {}).get("target", {}).get("profile_id"))
        job.state = "failed" if cloud or job.embedding_migration_id or job.attempts >= 3 else "queued"
        job.error_code, job.lease_token = "lease_expired", None
        if job.state == "failed" and not job.embedding_migration_id:
            doc = db.get(Document, job.document_id)
            if doc and not doc.deleted_at:
                doc.status, doc.error_code = "failed", "lease_expired"
