"""Immutable original history and explicit, optimistic restore of published content."""

import hashlib
from difflib import SequenceMatcher
from pathlib import PurePosixPath

from bs4 import BeautifulSoup
from pydantic import Field
from sqlalchemy import exists, func, literal, select, union_all

from .actions import Input, Page, action
from .article_content import ARTICLE_MAX_BYTES, unpack_article
from .common import Problem, audit, fields
from .document_policy import human_only
from .document_trash import LifecycleChange
from .knowledge import document_get, document_info, ingest_path, library_get, writable_path
from .models import DocumentVersion, Library, Revision, now
from .parsers import decode
from .storage import archive, check_library, current, library_key, read_original


class Versions(Page):
    document_id: str


class VersionRead(Input):
    document_id: str
    version_id: str = Field(min_length=1, max_length=80)


class VersionCompare(Input):
    document_id: str
    before: str = Field(min_length=1, max_length=80)
    after: str = Field(default="current", min_length=1, max_length=80)


class VersionRestore(LifecycleChange):
    version_id: str = Field(min_length=1, max_length=80)
    confirmed: bool = False


def latest(db, document_id):
    return db.scalar(select(DocumentVersion).where(DocumentVersion.document_id == document_id).order_by(DocumentVersion.created_at.desc(), DocumentVersion.id.desc()).limit(1))


def snapshot(db, doc, raw, actor=None, *, kind="edit", restored_from=None, block_plan=None):
    """Caller holds library lock; archive is durable before a history row is committed."""
    checksum = hashlib.sha256(raw).hexdigest()
    if checksum != doc.content_hash:
        raise Problem("source_changed", "版本内容与记录不一致，未发布", 409)
    library = db.get(Library, doc.library_id)
    archive(db, library, raw, checksum)
    return record_archived(db, doc, raw, latest(db, doc.id), actor, kind, restored_from, block_plan)


def scan_publication(db, doc, raw):
    """Record an externally supplied article only after verifying the immutable bytes."""
    from .articles import EDITABLE
    if doc.byte_size > ARTICLE_MAX_BYTES or PurePosixPath(doc.source_path).suffix.lower() not in EDITABLE:
        return
    previous = latest(db, doc.id)
    if previous and previous.content_hash == doc.content_hash and previous.block_map is not None:
        return
    if raw is None:
        # A repeated hash can reuse a parser revision, including A -> B -> A.
        # Verify both the current path and the archive before publishing the new event.
        library = db.get(Library, doc.library_id)
        raw = read_original(db, library, doc.source_path, checksum=doc.content_hash, limit=ARTICLE_MAX_BYTES)
        read_original(db, library, doc.source_path, checksum=doc.content_hash, revision=True, limit=ARTICLE_MAX_BYTES)
    record_archived(db, doc, raw, previous, None, "scan")


def record_archived(db, doc, raw, previous, actor, kind, restored_from=None, block_plan=None):
    from .document_blocks import index_publication
    checksum = doc.content_hash
    if kind != "restore" and previous and previous.content_hash == checksum and previous.title == doc.title:
        if previous.block_map is None:
            # First touch of a legacy snapshot: use bytes already verified above.
            # No second read from the archive after a successful storage write.
            index_publication(db, doc, raw, previous, None, None, bootstrap=True)
        changed_ids = block_plan and previous.block_map and any(
            hint and hint != old[0] for (hint, _), old in zip(block_plan, previous.block_map["rows"])
        )
        if not changed_ids:
            return previous
    row = DocumentVersion(document_id=doc.id, content_hash=checksum, title=doc.title,
        byte_size=len(raw), kind=kind, restored_from=restored_from,
        actor_id=actor.id if actor else None, created_at=now())
    db.add(row)
    db.flush()
    index_publication(db, doc, raw, row, previous, block_plan)
    return row


def descriptor(db, doc, version_id):
    if version_id == "current":
        return {"id": "current", "content_hash": doc.content_hash, "title": doc.title,
            "title_known": True, "created_at": doc.updated_at, "kind": "current", "byte_size": doc.byte_size}
    if version_id.startswith("parsed:"):
        row = db.scalar(select(Revision).where(Revision.document_id == doc.id, Revision.revision == version_id[7:]))
        if row and row.content_hash:
            return {"id": version_id, "content_hash": row.content_hash, "title": None,
                "title_known": False, "created_at": row.created_at, "kind": "legacy", "byte_size": None}
    else:
        row = db.scalar(select(DocumentVersion).where(DocumentVersion.id == version_id, DocumentVersion.document_id == doc.id))
        if row:
            return {**fields(row, "id", "content_hash", "title", "created_at", "kind", "byte_size", "restored_from"), "title_known": True}
    raise Problem("revision_not_found", "此文档版本不存在", 404)


def raw_version(db, library, doc, item):
    raw = read_original(db, library, doc.source_path, checksum=item["content_hash"], revision=item["id"] != "current")
    return raw


def public_version(db, library, doc, version_id):
    from .articles import EDITABLE
    item = descriptor(db, doc, version_id)
    raw = raw_version(db, library, doc, item)
    format = EDITABLE.get(PurePosixPath(doc.source_path).suffix.lower())
    article = None
    if format and len(raw) <= ARTICLE_MAX_BYTES:
        if format == "html":
            article = unpack_article(raw, item["title"] or doc.title)
        else:
            article = {"title": item["title"] or doc.title, "source_url": "", "body": decode(raw), "format": format}
        if item["title_known"]:
            article["title"] = item["title"]
    return {**item, "byte_size": len(raw), "article": article, "document": document_info(doc)}


@action("kb_list_source_versions", Versions, "kb:read", mcp=False)
def list_versions(db, actor, data):
    human_only(actor)
    doc = document_get(db, actor, data.document_id)
    published = select(DocumentVersion.id.label("id"), DocumentVersion.content_hash.label("content_hash"),
        DocumentVersion.title.label("title"), DocumentVersion.created_at.label("created_at"),
        DocumentVersion.kind.label("kind")).where(DocumentVersion.document_id == doc.id)
    # Legacy parser snapshots remain accessible; repeated embedding revisions don't duplicate a source.
    legacy = select((literal("parsed:") + func.min(Revision.revision)).label("id"), Revision.content_hash.label("content_hash"),
        literal(None).label("title"), func.min(Revision.created_at).label("created_at"), literal("legacy").label("kind")).where(
        Revision.document_id == doc.id, Revision.content_hash.is_not(None),
        ~exists(select(DocumentVersion.id).where(DocumentVersion.document_id == doc.id, DocumentVersion.content_hash == Revision.content_hash))).group_by(Revision.content_hash)
    query = union_all(published, legacy).subquery()
    rows = [dict(row) for row in db.execute(select(query).order_by(query.c.created_at.desc(), query.c.id.desc()).offset(data.offset).limit(data.limit)).mappings()]
    last = latest(db, doc.id)
    current_id = last.id if last and last.content_hash == doc.content_hash and last.title == doc.title else "current"
    for row in rows:
        row["current"] = row["id"] == current_id
        row["title_known"] = row["kind"] != "legacy"
    return {"items": rows, "total": db.scalar(select(func.count()).select_from(query)),
        "current_id": current_id, "document": document_info(doc)}


@action("kb_read_source_version", VersionRead, "kb:read", mcp=False)
def read_version(db, actor, data):
    human_only(actor)
    doc = document_get(db, actor, data.document_id)
    return public_version(db, library_get(db, actor, doc.library_id), doc, data.version_id)


def comparison_content(article):
    if not article:
        return [], [], False
    body = article["body"]
    images = []
    if article["format"] == "html":
        soup = BeautifulSoup(body, "html.parser")
        for img in soup.find_all("img"):
            images.append(hashlib.sha256(str(img).encode()).hexdigest())
            img.replace_with("[图片：" + str(img.get("alt") or "无说明") + "]")
        body = soup.get_text("\n")
    truncated = len(body) > 100000
    lines = body[:100000].splitlines()
    truncated = truncated or len(lines) > 2000
    return lines[:2000], images, truncated


@action("kb_compare_source_versions", VersionCompare, "kb:read", mcp=False)
def compare_versions(db, actor, data):
    human_only(actor)
    doc = document_get(db, actor, data.document_id)
    library = library_get(db, actor, doc.library_id)
    before, after = (public_version(db, library, doc, key) for key in (data.before, data.after))
    left, left_images, left_truncated = comparison_content(before["article"])
    right, right_images, right_truncated = comparison_content(after["article"])
    blocks = [{"kind": tag, "before": left[i:j], "after": right[k:end]} for tag, i, j, k, end in SequenceMatcher(None, left, right, autojunk=True).get_opcodes()]
    # Bodies are loaded only by the explicit preview request, not repeated in the diff payload.
    metadata = []
    for key in ("title", "source_url", "format"):
        old, new = (item["article"].get(key, "") if item["article"] else item.get(key, "") for item in (before, after))
        if old != new:
            metadata.append({"field": key, "before": old, "after": new})
    return {"before": {k: v for k, v in before.items() if k != "article"}, "after": {k: v for k, v in after.items() if k != "article"},
        "blocks": blocks, "metadata": metadata, "supported": bool(before["article"] and after["article"]),
        "truncated": left_truncated or right_truncated, "images_changed": left_images != right_images,
        "image_count_before": len(left_images), "image_count_after": len(right_images),
        "content_changed": before["content_hash"] != after["content_hash"], "document": document_info(doc)}


@action("kb_restore_source_version", VersionRestore, "kb:write", write=True, mcp=False)
def restore_version(db, actor, data):
    human_only(actor)
    if not data.confirmed:
        raise Problem("confirmation_required", "请确认将所选历史版本恢复为新的当前版本", 422)
    store = current(db, write=True)
    doc = document_get(db, actor, data.document_id, "kb:write")
    db.scalar(select(Library).where(Library.id == doc.library_id).with_for_update())
    db.refresh(doc, with_for_update=True)
    if doc.deleted_at or doc.content_hash != data.expected_hash or doc.lifecycle_version != data.expected_version:
        raise Problem("version_conflict", "当前文档已变化，未恢复；请重新对比后确认", 409)
    last = latest(db, doc.id)
    if data.version_id == "current" or (last and last.id == data.version_id and last.content_hash == doc.content_hash and last.title == doc.title):
        raise Problem("already_current", "所选版本已是当前文档", 409)
    library = library_get(db, actor, doc.library_id, "kb:write")
    item = descriptor(db, doc, data.version_id)
    raw = raw_version(db, library, doc, item)
    writable_path(db, library.id, doc.source_path)
    check_library(store, library)
    previous = store.read(library_key(library, doc.source_path), missing=True)
    if previous is None:
        raise Problem("source_offline", "当前原件缺失，未恢复", 503)
    checksum = hashlib.sha256(previous).hexdigest()
    if checksum not in {doc.content_hash, item["content_hash"]}:
        raise Problem("source_changed", "原件在外部已变化，请先核对", 409)
    if checksum != doc.content_hash:
        previous = read_original(db, library, doc.source_path, checksum=doc.content_hash, revision=True)
    snapshot(db, doc, previous, actor, kind="baseline")
    from .membership import check_document
    check_document(db, library, doc.source_path, item["content_hash"], len(raw))
    store.put(library_key(library, doc.source_path), raw)
    restored = ingest_path(db, library, doc.source_path, item["content_hash"], len(raw), search_enabled=doc.search_enabled, parent_id=doc.parent_id)
    if item["title_known"]:
        restored.title = item["title"]
    elif PurePosixPath(doc.source_path).suffix.lower() in {".html", ".htm"} and len(raw) <= ARTICLE_MAX_BYTES:
        restored.title = unpack_article(raw, doc.title)["title"]
    restored.lifecycle_version += 1
    restored.updated_at = now()
    library.scan_generation += 1
    snapshot(db, restored, raw, actor, kind="restore", restored_from=data.version_id)
    audit(db, actor, "kb.version_restored", doc.id, version_id=data.version_id, content_hash=item["content_hash"])
    return document_info(restored)
