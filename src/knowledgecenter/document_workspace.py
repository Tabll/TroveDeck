"""Human document organization; originals and retrieval are independently managed."""

from pydantic import Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from .actions import Input, Page, action
from .common import Problem, audit, fields
from .document_policy import human_only
from .document_trash import BatchChange, LifecycleChange, batch_change, cancel_jobs, checked_change
from .knowledge import document_get, document_info, library_get
from .models import Document, Job, Revision, now


class LibraryEdit(Input):
    library_id: str
    expected_version: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=600)


class DocumentChange(LifecycleChange):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    parent_id: str | None = None
    labels: list[str] | None = Field(default=None, max_length=12)
    favorite: bool | None = None
    search_enabled: bool | None = None

    @field_validator("labels")
    @classmethod
    def valid_labels(cls, values):
        if values is None:
            return values
        result = []
        for value in values:
            value = value.strip()
            if not value or len(value) > 32 or any(ord(c) < 32 for c in value):
                raise ValueError("标签应为 1–32 个可见字符")
            if value not in result:
                result.append(value)
        return result

    @field_validator("title")
    @classmethod
    def valid_title(cls, value):
        if value is not None and any(ord(c) < 32 for c in value):
            raise ValueError("标题请保持在一行")
        return value


class DocumentBatchPolicy(BatchChange):
    search_enabled: bool


class Children(Page):
    library_id: str
    parent_id: str | None = None


class Space(Input):
    library_id: str


class DocumentID(Input):
    document_id: str


class Versions(DocumentID, Page):
    pass


def validate_parent(db, actor, library_id, parent_id, document_id=None):
    if parent_id is None:
        return
    parent = document_get(db, actor, parent_id, "kb:write")
    if parent.library_id != library_id:
        raise Problem("invalid_parent", "上级页面须在同一文档空间", 409)
    rows = db.execute(select(Document.id, Document.parent_id).where(Document.library_id == library_id).limit(20001)).all()
    if len(rows) > 20000:
        raise Problem("hierarchy_limit", "此空间超过 20000 篇，请先拆分空间再调整层级", 409)
    parents = dict(rows)
    seen, cursor, depth = {document_id}, parent_id, 0
    while cursor:
        if cursor in seen:
            raise Problem("hierarchy_cycle", "页面不能移动到自己或自己的子页面下", 409)
        seen.add(cursor)
        cursor, depth = parents.get(cursor), depth + 1
    children = {}
    for child, ancestor in rows:
        children.setdefault(ancestor, []).append(child)
    pending, seen = [(document_id, depth + 1)], set()
    while pending:
        node, level = pending.pop()
        if level > 16 or node in seen:
            raise Problem("hierarchy_limit", "页面层级最多 16 层，请选择更上层的位置", 409)
        seen.add(node)
        pending.extend((child, level + 1) for child in children.get(node, []) if node is not None)


@action("kb_update_library", LibraryEdit, "kb:write", write=True, mcp=False)
def update_library(db, actor, data):
    human_only(actor)
    row = library_get(db, actor, data.library_id, "kb:write")
    db.refresh(row, with_for_update=True)
    if row.version != data.expected_version:
        raise Problem("version_conflict", "空间信息已变化，请刷新后再操作", 409)
    row.name, row.description = data.name, data.description
    row.version += 1
    audit(db, actor, "kb.library_updated", row.id)
    return fields(row, "id", "name", "description", "version", "online")


@action("kb_update_document", DocumentChange, "kb:write", write=True, mcp=False)
def update_document(db, actor, data):
    human_only(actor)
    doc, library = checked_change(db, actor, data, trashed=False)
    if "parent_id" in data.model_fields_set:
        validate_parent(db, actor, library.id, data.parent_id, doc.id)
        doc.parent_id = data.parent_id
    for name in ("title", "labels", "favorite"):
        value = getattr(data, name)
        if value is not None:
            setattr(doc, name, value)
    if data.search_enabled is not None and doc.search_enabled != data.search_enabled:
        doc.search_enabled = data.search_enabled
        cancel_jobs(db, doc)
        library.scan_generation += 1
        # Reading-only imports use a local parser and never invoke an embedding model.
        # Re-enable always rebuilds with the currently bound model, including after migration.
        if doc.search_enabled or not doc.active_revision or doc.status != "ready":
            doc.status, doc.error_code = "queued", None
            db.add(Job(document_id=doc.id))
    doc.lifecycle_version += 1
    if data.title is not None or data.labels is not None or "parent_id" in data.model_fields_set:
        doc.updated_at = now()
    audit(db, actor, "kb.document_settings_updated", doc.id, search_enabled=doc.search_enabled)
    return document_info(doc)


@action("kb_update_documents", DocumentBatchPolicy, "kb:write", write=True, mcp=False)
def update_documents(db, actor, data):
    human_only(actor)
    def change(db, actor, item):
        return update_document(db, actor, DocumentChange(**item.model_dump(), search_enabled=data.search_enabled))
    return batch_change(db, actor, data, change)


@action("kb_list_document_children", Children, "kb:read", mcp=False)
def list_children(db, actor, data):
    human_only(actor)
    library_get(db, actor, data.library_id)
    parent = aliased(Document)
    query = select(Document).outerjoin(parent, Document.parent_id == parent.id).where(
        Document.library_id == data.library_id, Document.deleted_at.is_(None)
    )
    if data.parent_id:
        row = document_get(db, actor, data.parent_id)
        if row.library_id != data.library_id:
            raise Problem("not_found", "上级页面不在此空间", 404)
        query = query.where(Document.parent_id == data.parent_id)
    else:
        query = query.where(or_(Document.parent_id.is_(None), parent.deleted_at.is_not(None)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(Document.title, Document.id).offset(data.offset).limit(data.limit)).all()
    counts = dict(db.execute(select(Document.parent_id, func.count()).where(Document.parent_id.in_([r.id for r in rows]), Document.deleted_at.is_(None)).group_by(Document.parent_id)).all())
    return {"items": [{**document_info(row), "children_count": counts.get(row.id, 0)} for row in rows], "total": total}


@action("kb_workspace_summary", Space, "kb:read", mcp=False)
def summary(db, actor, data):
    human_only(actor)
    library_get(db, actor, data.library_id)
    counts = db.execute(select(func.count(Document.id), func.count().filter(Document.favorite.is_(True)), func.count().filter(Document.search_enabled.is_(True))).where(Document.library_id == data.library_id, Document.deleted_at.is_(None))).one()
    tags = db.scalars(select(func.jsonb_array_elements_text(Document.labels)).where(Document.library_id == data.library_id, Document.deleted_at.is_(None)).distinct().order_by(func.jsonb_array_elements_text(Document.labels)).limit(100)).all()
    trash = db.scalar(select(func.count()).select_from(Document).where(Document.library_id == data.library_id, Document.trashed_at.is_not(None)))
    return {"total": counts[0], "favorites": counts[1], "searchable": counts[2], "trash": trash, "labels": tags}


@action("kb_document_navigation", DocumentID, "kb:read", mcp=False)
def navigation(db, actor, data):
    human_only(actor)
    doc = document_get(db, actor, data.document_id)
    ancestors, seen, cursor = [], {doc.id}, doc.parent_id
    while cursor and len(ancestors) < 16:
        if cursor in seen:
            break
        seen.add(cursor)
        row = db.get(Document, cursor)
        if not row or row.library_id != doc.library_id or row.deleted_at:
            break
        ancestors.append(fields(row, "id", "title", "parent_id"))
        cursor = row.parent_id
    return {
        "document": document_info(doc),
        "ancestors": ancestors[::-1],
        "children": list_children(db, actor, Children(library_id=doc.library_id, parent_id=doc.id, limit=50)),
    }


@action("kb_list_document_versions", Versions, "kb:read", mcp=False)
def versions(db, actor, data):
    human_only(actor)
    doc = document_get(db, actor, data.document_id)
    query = select(Revision).where(Revision.document_id == doc.id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    return {"items": [{**fields(row, "revision", "created_at", "content_hash", "chunk_count"), "current": row.content_hash == doc.content_hash} for row in db.scalars(query.order_by(Revision.created_at.desc(), Revision.id).offset(data.offset).limit(data.limit))], "total": total}
