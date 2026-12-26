"""Human-controlled document lifecycle and restartable, post-commit cleanup.

Trash is a database decision, separate from the scanner's missing-file state. A purge
intent commits before touching external storage; partial cleanup can safely resume.
Content-addressed historical archives and completed backups keep their own retention.
"""

import logging
from datetime import timedelta
from pathlib import PurePosixPath
from typing import Literal

from pydantic import Field, field_validator
from qdrant_client import models as qm
from sqlalchemy import delete, func, select

from . import error_reporting
from .actions import Input, action
from .articles import EDITABLE, article_content
from .common import Actor, Problem, audit, scope_query
from .db import transaction
from .document_policy import check_read, machine_reader
from .knowledge import (
    DocumentFilter,
    DocumentRead,
    document_content,
    document_info,
    library_get,
    qdrant,
)
from .models import Chunk, Document, Job, LedgerAttachment, Library, Link, Revision, now

log = logging.getLogger(__name__)


class LifecycleChange(Input):
    document_id: str
    expected_version: int = Field(ge=1)
    expected_hash: str = Field(pattern="^[a-f0-9]{64}$")


class Purge(LifecycleChange):
    confirmed: Literal[True]


class BatchChange(Input):
    documents: list[LifecycleChange] = Field(min_length=1, max_length=100)

    @field_validator("documents")
    @classmethod
    def unique_documents(cls, documents):
        if len({item.document_id for item in documents}) != len(documents):
            raise ValueError("同一批次不能重复选择资料")
        return documents


class BatchPurge(BatchChange):
    confirmed: Literal[True]


def lifecycle_document(db, actor, document_id, *, lock=False):
    doc = db.scalar(
        select(Document).join(Library).where(Document.id == document_id, Library.owner_id == actor.user_id)
    )
    if not doc:
        raise Problem("not_found", "资料不存在", 404)
    check_read(actor, doc)
    actor.check("kb:write" if lock else "kb:read", doc.library_id)
    if lock:
        # Same lock order as scanners, uploads and worker publication.
        db.scalar(select(Library).where(Library.id == doc.library_id).with_for_update())
        doc = db.scalar(
            select(Document)
            .where(Document.id == document_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not doc:
            raise Problem("not_found", "资料不存在", 404)
    return doc


def checked_change(db, actor, data, *, trashed):
    doc = lifecycle_document(db, actor, data.document_id, lock=True)
    if doc.lifecycle_version != data.expected_version or doc.content_hash != data.expected_hash:
        raise Problem("version_conflict", "资料状态或内容已经变化，请刷新后再操作", 409)
    if bool(doc.trashed_at) != trashed or (not trashed and doc.deleted_at):
        raise Problem("document_state_changed", "资料状态已经变化，请刷新后再操作", 409)
    return doc, db.get(Library, doc.library_id)


def cancel_jobs(db, doc):
    for job in db.scalars(select(Job).where(Job.document_id == doc.id, Job.state.in_(["queued", "running"]))):
        # Preserve lease_until to fence delayed index writes before permanent cleanup.
        job.state, job.lease_token = "superseded", None


def original_path(library, doc, *, missing_ok=False, db):
    from .storage import read_original

    raw = read_original(db, library, doc.source_path, checksum=doc.content_hash, missing=True)
    if raw is None and not missing_ok:
        raise Problem("original_missing", "原件已不在存储目录中，请先恢复原件再试", 409)
    return raw


@action("kb_list_trash", DocumentFilter, "kb:read", mcp=False)
def list_trash(db, actor, data):
    query = scope_query(
        select(Document)
        .join(Library)
        .where(Library.owner_id == actor.user_id, Document.trashed_at.is_not(None)),
        Document.library_id,
        actor,
        "kb:read",
    )
    if data.library_id:
        query = query.where(Document.library_id == data.library_id)
    if data.query:
        query = query.where(Document.title.contains(data.query, autoescape=True))
    if machine_reader(actor):
        query = query.where(Document.search_enabled.is_(True))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    return {
        "items": [
            document_info(doc)
            for doc in db.scalars(
                query.order_by(Document.trashed_at.desc(), Document.id).offset(data.offset).limit(data.limit)
            )
        ],
        "total": total,
    }


@action("kb_read_trashed_document", DocumentRead, "kb:read", mcp=False)
def read_trash(db, actor, data):
    doc = lifecycle_document(db, actor, data.document_id)
    if not doc.trashed_at:
        raise Problem("not_found", "资料不在回收站中", 404)
    result = document_content(db, doc, data)
    if not data.cursor and PurePosixPath(doc.source_path).suffix.lower() in EDITABLE:
        try:
            result["article"] = article_content(
                db, library_get(db, actor, doc.library_id), doc, data.revision
            )
        except Problem as error:
            # Lifecycle actions remain available even when originals are offline.
            result["article_notice"] = error.message
    return result


@action("kb_trash_document", LifecycleChange, "kb:write", write=True, mcp=False)
def trash(db, actor, data):
    doc, library = checked_change(db, actor, data, trashed=False)
    doc.trashed_at = doc.deleted_at = now()
    doc.status = "trashed"
    doc.lifecycle_version += 1
    library.scan_generation += 1
    cancel_jobs(db, doc)
    audit(db, actor, "kb.document_trashed", doc.id)
    return document_info(doc)


@action("kb_restore_document", LifecycleChange, "kb:write", write=True, mcp=False)
def restore(db, actor, data):
    doc, library = checked_change(db, actor, data, trashed=True)
    if doc.purge_requested_at:
        raise Problem("purge_in_progress", "已确认彻底删除，无法恢复；清理将在存储可用后继续", 409)
    original_path(library, doc, db=db)
    doc.trashed_at = doc.deleted_at = None
    doc.status, doc.error_code, doc.missing_scans = "queued", None, 0
    doc.lifecycle_version += 1
    doc.updated_at = now()
    library.scan_generation += 1
    cancel_jobs(db, doc)
    db.add(Job(document_id=doc.id))
    audit(db, actor, "kb.document_restored", doc.id)
    return document_info(doc)


@action("kb_purge_document", Purge, "kb:write", write=True, mcp=False)
def request_purge(db, actor, data):
    doc, library = checked_change(db, actor, data, trashed=True)
    if not doc.purge_requested_at:
        doc.purge_requested_at = now()
        doc.lifecycle_version += 1
        library.scan_generation += 1
        cancel_jobs(db, doc)
        latest_lease = db.scalar(
            select(func.max(Job.lease_until)).where(Job.document_id == doc.id, Job.state == "superseded")
        )
        # A cancelled worker may still finish an embedding/index request. Wait for
        # its last lease plus the bounded network request before erasing vectors.
        doc.purge_after_at = max(now(), latest_lease + timedelta(seconds=60)) if latest_lease else now()
        audit(db, actor, "kb.document_purge_requested", doc.id)
    elif doc.purge_error:
        doc.purge_after_at = now()
    doc.status, doc.purge_error = "purging", None
    return document_info(doc)


def batch_change(db, actor, data, operation):
    """One atomic decision, with the same permissions and lifecycle checks as a single item."""
    ids = [item.document_id for item in data.documents]
    resources = db.execute(
        select(Document.id, Document.library_id)
        .join(Library)
        .where(Document.id.in_(ids), Library.owner_id == actor.user_id)
    ).all()
    if len(resources) != len(ids):
        raise Problem("not_found", "部分资料不存在或无权访问，本批未修改，请刷新后重新选择", 404)
    # Acquire every library in a stable order before taking document/job locks.
    # Two batches submitted in reverse order must not deadlock each other.
    for library_id in sorted({row.library_id for row in resources}):
        actor.check("kb:write", library_id)
        db.scalar(select(Library).where(Library.id == library_id).with_for_update())
    items = []
    for index, item in enumerate(data.documents, 1):
        try:
            items.append(operation(db, actor, item))
        except Problem as error:
            raise Problem(
                error.code,
                f"第 {index} 份资料：{error.message}。本批未修改，请核对后重试。",
                error.status,
            ) from None
    return {"items": items, "total": len(items)}


@action("kb_trash_documents", BatchChange, "kb:write", write=True, mcp=False)
def trash_many(db, actor, data):
    return batch_change(db, actor, data, trash)


@action("kb_restore_documents", BatchChange, "kb:write", write=True, mcp=False)
def restore_many(db, actor, data):
    return batch_change(db, actor, data, restore)


@action("kb_purge_documents", BatchPurge, "kb:write", write=True, mcp=False)
def purge_many(db, actor, data):
    # Only persist intents here; storage cleanup starts after the outer commit.
    return batch_change(db, actor, data, request_purge)


def erase_vectors(document_id):
    client = qdrant()
    condition = qm.Filter(must=[qm.FieldCondition(key="document_id", match=qm.MatchValue(value=document_id))])
    try:
        # This project's dedicated Qdrant also retains old/shadow model collections.
        for collection in client.get_collections().collections:
            client.delete(collection.name, points_selector=qm.FilterSelector(filter=condition), wait=True)
            if client.count(collection.name, count_filter=condition, exact=True).count:
                raise Problem("index_cleanup_pending", "索引清理尚未完成，将继续重试", 503)
    finally:
        client.close()


def process_purge(document_id=None):
    """One bounded cleanup, called after commit and by the existing worker loop.

    NAS/index side effects are idempotent. On failure the committed intent remains;
    the next pass checks the exact source identity/hash before resuming. No content
    or credentials are written to logs, and unrelated records are never removed.
    """
    try:
        with transaction() as db:
            from .storage import current, fence, library_key

            fence(db, write=True)
            query = (
                select(Document.id, Document.library_id)
                .where(Document.purge_requested_at.is_not(None), Document.purge_after_at <= now())
                .order_by(Document.purge_after_at)
            )
            if document_id:
                query = query.where(Document.id == document_id)
            candidate = db.execute(query.limit(1)).first()
            if not candidate:
                return
            library = db.scalar(
                select(Library).where(Library.id == candidate.library_id).with_for_update(skip_locked=True)
            )
            if not library:
                return
            doc = db.scalar(
                select(Document)
                .where(Document.id == candidate.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if not doc or not doc.purge_requested_at or doc.purge_after_at > now():
                return
            try:
                store = current(db, write=True)
                original_path(library, doc, missing_ok=True, db=db)
                erase_vectors(doc.id)
                original_path(library, doc, missing_ok=True, db=db)
                store.delete(library_key(library, doc.source_path))
            except Exception as error:
                error_reporting.capture(error, "storage", route="purge")
                doc.purge_error = error.code if isinstance(error, Problem) else "cleanup_unavailable"
                doc.purge_after_at = now() + timedelta(minutes=1)
                log.warning("document_purge_wait document=%s code=%s", doc.id, doc.purge_error)
                return
            for model in (LedgerAttachment, Chunk, Revision, Job):
                db.execute(delete(model).where(model.document_id == doc.id))
            db.execute(delete(Link).where(Link.target_type == "document", Link.target_id == doc.id))
            audit(db, Actor(library.owner_id, "system:document-purge"), "kb.document_purged", doc.id)
            for child in db.scalars(select(Document).where(Document.parent_id == doc.id).with_for_update()):
                child.parent_id = None
                child.lifecycle_version += 1
            library.scan_generation += 1
            db.delete(doc)
    except Exception as error:
        error_reporting.capture(error, "storage", route="purge")
        # The HTTP command has already committed its intent; DB outages must not
        # turn successful acceptance into an ambiguous HTTP retry.
        log.warning("document_purge_deferred error_type=%s", type(error).__name__)
