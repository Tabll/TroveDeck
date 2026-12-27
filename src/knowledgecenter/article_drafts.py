"""Private working copies. Saving a draft never publishes an original or calls a model."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints
from sqlalchemy import func, select

from .actions import Input, Page, action
from .article_content import ARTICLE_MAX_BYTES, EDITOR_MAX_BYTES, fits_editor_size
from .articles import EDITABLE, ArticleCreate, ArticleUpdate, save_article
from .common import Problem, audit, fields
from .document_policy import human_only
from .knowledge import document_get, library_get
from .membership import active_account, entitlement, storage_totals
from .models import ArticleDraft, Document, Library, TemplateUse, now

DRAFT_LIMIT = 30
DRAFT_BYTES = 100 * 1024 * 1024


class DraftIdentity(Input):
    draft_id: UUID
    account_id: str


class DraftChange(DraftIdentity):
    expected_version: int = Field(ge=0)


class DraftDiscard(DraftChange):
    library_id: str


class DraftSave(DraftChange):
    library_id: str
    document_id: str | None = None
    parent_id: str | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(default="", max_length=300)
    body: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(default="", max_length=EDITOR_MAX_BYTES)
    source_url: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(default="", max_length=2000)
    format: Literal["html", "markdown", "text"] = "html"
    search_enabled: bool = True
    base_hash: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    base_version: int | None = Field(default=None, ge=1)


class DraftList(Page):
    library_id: str | None = None
    document_id: str | None = None


def identity(actor, account_id):
    human_only(actor)
    if actor.user_id != account_id:
        raise Problem("account_changed", "登录账户已变化，未发送此账户的草稿", 409)


def metadata(row):
    return fields(row, "id", "owner_id", "library_id", "document_id", "parent_id", "title", "format",
        "search_enabled", "base_hash", "base_version", "version", "state", "byte_size", "created_at", "updated_at")


def owned(db, actor, draft_id):
    row = db.get(ArticleDraft, str(draft_id))
    if not row or row.owner_id != actor.user_id:
        raise Problem("not_found", "草稿不存在", 404)
    library_get(db, actor, row.library_id)
    return row


def lock(db, actor, row, library_id=None):
    # Match original writes: library -> account -> draft. New drafts may move between owned libraries.
    for key in sorted({library_id or row.library_id, *([row.library_id] if row else [])}):
        library_get(db, actor, key, "kb:write")
        db.scalar(select(Library).where(Library.id == key).with_for_update())
    user = active_account(db, actor.user_id, lock=True)
    if row:
        db.refresh(row, with_for_update=True)
    return user


def active_version(row, expected):
    if row.state != "active":
        raise Problem("draft_closed", "此草稿已发布或丢弃；当前内容可另存为新草稿", 409)
    if row.version != expected:
        raise Problem("draft_conflict", "另一页面已更新此草稿；当前内容仍保留，请核对或另存一份", 409)


@action("article_list_drafts", DraftList, "kb:read", mcp=False)
def list_drafts(db, actor, data):
    human_only(actor)
    query = select(ArticleDraft).where(ArticleDraft.owner_id == actor.user_id, ArticleDraft.state == "active")
    if data.library_id:
        library_get(db, actor, data.library_id)
        query = query.where(ArticleDraft.library_id == data.library_id)
    if data.document_id:
        document_get(db, actor, data.document_id)
        query = query.where(ArticleDraft.document_id == data.document_id)
    rows = list(db.scalars(query.order_by(ArticleDraft.updated_at.desc(), ArticleDraft.id).offset(data.offset).limit(data.limit)))
    return {"items": [metadata(row) for row in rows], "total": db.scalar(select(func.count()).select_from(query.subquery()))}


@action("article_read_draft", DraftIdentity, "kb:read", mcp=False)
def read_draft(db, actor, data):
    identity(actor, data.account_id)
    row = owned(db, actor, data.draft_id)
    doc = db.get(Document, row.document_id) if row.document_id else None
    return {**metadata(row), "body": row.body, "source_url": row.source_url,
        "document_unavailable": bool(doc and doc.deleted_at),
        "base_changed": bool(doc and (doc.content_hash != row.base_hash or doc.lifecycle_version != row.base_version))}


@action("article_save_draft", DraftSave, "kb:write", write=True, mcp=False)
def save_draft(db, actor, data):
    identity(actor, data.account_id)
    row = db.get(ArticleDraft, str(data.draft_id))
    if row and row.owner_id != actor.user_id:
        raise Problem("not_found", "草稿不存在", 404)
    user = lock(db, actor, row, data.library_id)
    # A simultaneous first save may have waited for the same account lock.
    if not row:
        row = db.get(ArticleDraft, str(data.draft_id), populate_existing=True)
        if row and row.owner_id != actor.user_id:
            raise Problem("not_found", "草稿不存在", 404)
    if row:
        active_version(row, data.expected_version)
        if row.document_id != data.document_id:
            raise Problem("draft_target_changed", "草稿对应的文档不能更换，请另存新草稿", 409)
    elif data.expected_version != 0:
        raise Problem("not_found", "草稿不存在；未重新创建已删除的草稿", 404)
    if data.document_id:
        from pathlib import PurePosixPath
        doc = document_get(db, actor, data.document_id, "kb:write")
        if doc.library_id != data.library_id or EDITABLE.get(PurePosixPath(doc.source_path).suffix.lower()) != data.format:
            raise Problem("draft_target_changed", "草稿位置或格式与原文不一致", 409)
        if not data.base_hash or not data.base_version:
            raise Problem("draft_base_required", "编辑草稿须保留读取时的文档版本", 422)
    elif data.parent_id:
        from .document_workspace import validate_parent
        validate_parent(db, actor, data.library_id, data.parent_id)
    size = len(data.body.encode()) + len(data.title.encode()) + len(data.source_url.encode())
    if size > ARTICLE_MAX_BYTES and (data.format != "html" or not fits_editor_size(data.body, size)):
        raise Problem("draft_too_large", "含图片的草稿最大 20 MiB，请拆分后保存", 413)
    count, used = db.execute(select(func.count(), func.coalesce(func.sum(ArticleDraft.byte_size), 0)).where(
        ArticleDraft.owner_id == actor.user_id, ArticleDraft.state == "active")).one()
    if not row and count >= DRAFT_LIMIT:
        raise Problem("draft_count_limit", "最多保留 30 份未发布草稿，请先整理草稿箱", 409)
    increase = size - (row.byte_size if row else 0)
    limit = entitlement(db, user)["limits"]["storage_bytes"]
    if increase > 0 and (used + increase > DRAFT_BYTES or (limit is not None and storage_totals(db, user.id)["bytes"] + increase > limit)):
        raise Problem("draft_storage_quota", "草稿空间不足，当前修改仍需保留在本机；请清理草稿或调整空间额度", 409)
    if row and data.format != "html" and row.block_plan and row.body != data.body:
        # The adopted text may still be edited by the reviewer. Reconcile
        # against that draft, never against guessed offsets in the original.
        from .document_block_content import Parsed
        try:
            edited = Parsed(data.body, data.format)
            prior = Parsed(row.body, data.format)
            if [b.signature for b in prior.blocks] == [pair[1] for pair in row.block_plan]:
                before = {"rows": [[identity, b.kind, signature] for (identity, signature), b
                                   in zip(row.block_plan, prior.blocks, strict=True)]}
                result = edited.assign(row.document_id, f"draft:{row.id}:{row.version}", before, edited=True)
                row.block_plan = [[key, signature] for key, _, signature, _ in result["rows"]]
            else:
                row.block_plan = None
        except Problem:
            # Block support must not prevent the owner from saving a large draft.
            row.block_plan = None
    if row and row.library_id != data.library_id:
        # A copy moved out of its template's space is now an ordinary draft.
        # Never expose its field values in a rollup across a space boundary.
        if origin := db.get(TemplateUse, row.id):
            db.delete(origin)
    if not row:
        row = ArticleDraft(id=str(data.draft_id), owner_id=actor.user_id, version=0)
        db.add(row)
    for name in ("library_id", "document_id", "parent_id", "title", "body", "source_url", "format", "search_enabled", "base_hash", "base_version"):
        setattr(row, name, getattr(data, name))
    row.version += 1
    row.state, row.byte_size, row.updated_at = "active", size, now()
    db.flush()
    # No draft body in audit or idempotency result, and no search/index job.
    return metadata(row)


def finish(row, state):
    row.block_plan = None
    row.state, row.body, row.title, row.source_url, row.byte_size = state, "", "", "", 0
    row.version += 1
    row.updated_at = now()


@action("article_discard_draft", DraftDiscard, "kb:write", write=True, mcp=False)
def discard_draft(db, actor, data):
    identity(actor, data.account_id)
    row = db.get(ArticleDraft, str(data.draft_id))
    if row and row.owner_id != actor.user_id:
        raise Problem("not_found", "草稿不存在", 404)
    lock(db, actor, row, data.library_id)
    if not row:
        row = db.get(ArticleDraft, str(data.draft_id), populate_existing=True)
    if not row and data.expected_version == 0:
        row = ArticleDraft(id=str(data.draft_id), owner_id=actor.user_id, library_id=data.library_id,
            version=0, state="active")
        db.add(row)
    if not row or row.owner_id != actor.user_id:
        raise Problem("not_found", "草稿不存在", 404)
    active_version(row, data.expected_version)
    if origin := db.get(TemplateUse, row.id):
        db.delete(origin)
    finish(row, "discarded")
    audit(db, actor, "kb.draft_discarded", row.id)
    return metadata(row)


@action("kb_publish_draft", DraftChange, "kb:write", write=True, mcp=False)
def publish_draft(db, actor, data):
    identity(actor, data.account_id)
    row = owned(db, actor, data.draft_id)
    lock(db, actor, row)
    if row.state == "published":
        from .knowledge import document_info
        return {"draft": metadata(row), "document": document_info(document_get(db, actor, row.document_id))}
    active_version(row, data.expected_version)
    body = {"title": row.title.strip(), "body": row.body, "source_url": row.source_url.strip(), "format": row.format}
    if not body["title"] or not body["body"].strip():
        raise Problem("empty_article", "发布前请填写文章标题和正文", 422)
    document = document_get(db, actor, row.document_id, "kb:write") if row.document_id else None
    payload = ArticleUpdate(**body, document_id=document.id, expected_hash=row.base_hash, expected_version=row.base_version) if document else ArticleCreate(**body, library_id=row.library_id, parent_id=row.parent_id, search_enabled=row.search_enabled)
    # Release only this working copy's allocation in the same transaction as publication.
    block_plan = row.block_plan
    finish(row, "published")
    db.flush()
    result = save_article(db, actor, payload, document, block_plan=block_plan)
    row.document_id = result["id"]
    audit(db, actor, "kb.draft_published", row.id, document_id=result["id"])
    return {"draft": metadata(row), "document": result}
