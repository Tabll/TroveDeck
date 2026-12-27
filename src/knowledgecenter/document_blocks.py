"""Versioned block identities and permission-filtered links between published pages."""

from pathlib import PurePosixPath
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import and_, delete, select

from .actions import Input, action
from .article_content import ARTICLE_MAX_BYTES, unpack_article
from .articles import EDITABLE, ArticleRead, read_article
from .common import Problem
from .document_block_content import Parsed
from .document_policy import machine_reader, scoped_documents
from .document_versions import latest
from .knowledge import document_get
from .models import Document, DocumentLink, DocumentVersion, Library
from .parsers import check_secret, decode


class BlockQuery(Input):
    document_id: UUID
    block_id: UUID | None = None
    offset: int = Field(default=0, ge=0, le=10000)
    limit: int = Field(default=30, ge=1, le=100)
    query: str = Field(default="", max_length=150)
    expected_hash: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    expected_version: int | None = Field(default=None, ge=1)


class LinkQuery(Input):
    document_id: UUID
    block_id: UUID | None = None
    direction: Literal["outgoing", "incoming"] = "outgoing"
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=25, ge=1, le=50)


def fold_map(doc_id, checksum, parsed, row):
    index = row.block_map if row and row.content_hash == checksum else None
    if index and [b.signature for b in parsed.blocks] != [item[2] for item in index["rows"]]:
        # Schema 1 described cells only. Preserve every recorded identity if
        # and only if adding the aggregate table accounts for the entire delta.
        if (
            index["schema"] == 1
            and parsed.format == "html"
            and (
                [b.signature for b in parsed.blocks if b.kind != "table"] == [row[2] for row in index["rows"]]
            )
        ):
            ids = iter(row[0] for row in index["rows"])
            hints = [next(ids) if b.kind != "table" else "" for b in parsed.blocks]
            return parsed.assign(doc_id, "table:" + checksum, index, hints)
        raise Problem("block_map_changed", "段落结构与版本记录不一致，无法自动定位", 409)
    return parsed.assign(doc_id, checksum, index)


def scanned_map(doc_id, checksum, parsed, previous):
    # The scanner never writes identifiers into the file. While the worker
    # verifies its archive, reads must compute the same identities as publish.
    if not previous:
        return fold_map(doc_id, checksum, parsed, None)
    return parsed.assign(doc_id, f"scan:{previous.id}:{checksum}", previous.block_map)


def parse_current(db, doc, article):
    if doc.content_hash != article["content_hash"]:
        raise Problem("version_conflict", "文档已更新，请刷新", 409)
    parsed = Parsed(article["body"], article["format"])
    row = latest(db, doc.id)
    if row and row.content_hash != doc.content_hash:
        scanned_map(doc.id, doc.content_hash, parsed, row)
        return parsed, None
    fold_map(doc.id, doc.content_hash, parsed, row)
    return parsed, row


def index_publication(db, doc, raw, row, previous, block_plan, *, bootstrap=False):
    """Run inside the original's transaction, never in the eventual embedding worker."""
    db.execute(delete(DocumentLink).where(DocumentLink.document_id == doc.id))
    format = EDITABLE.get(PurePosixPath(doc.source_path).suffix.lower())
    if not format or len(raw) > ARTICLE_MAX_BYTES:
        return
    try:
        body = unpack_article(raw, doc.title)["body"] if format == "html" else decode(raw)
        parsed = Parsed(body, format)
    except Problem, RecursionError:
        # Unsupported uploads must still be downloadable. There are no stale outgoing links.
        return
    restored = db.get(DocumentVersion, row.restored_from) if row.restored_from else None
    if restored and restored.document_id == doc.id and restored.content_hash == row.content_hash:
        row.block_map = fold_map(doc.id, doc.content_hash, parsed, restored)
    elif bootstrap:
        row.block_map = fold_map(doc.id, doc.content_hash, parsed, None)
    elif row.kind in {"scan", "baseline"} and (not previous or previous.content_hash != doc.content_hash):
        row.block_map = scanned_map(doc.id, doc.content_hash, parsed, previous)
    else:
        before = previous.block_map if previous else None
        hints = None
        if block_plan and [pair[1] for pair in block_plan] == [b.signature for b in parsed.blocks]:
            hints = [pair[0] for pair in block_plan]
        row.block_map = parsed.assign(doc.id, row.id, before, hints, edited=row.kind == "edit")
    for position, block in enumerate(parsed.blocks):
        for target, anchor, embedded in dict.fromkeys(block.links):
            db.add(
                DocumentLink(
                    document_id=doc.id,
                    content_hash=doc.content_hash,
                    block_id=block.id,
                    position=position,
                    target_id=target,
                    target_block_id=anchor,
                    embedded=embedded,
                )
            )


def check_base(doc, data):
    if (data.expected_hash is not None and doc.content_hash != data.expected_hash) or (
        data.expected_version is not None and doc.lifecycle_version != data.expected_version
    ):
        raise Problem("version_conflict", "原文或设置已变化，请重新读取段落", 409)


def authorized(db, actor, document_id):
    doc = document_get(db, actor, str(document_id))
    actor.check("kb:structure", doc.library_id)
    if machine_reader(actor) and doc.status == "quarantined":
        raise Problem("not_found", "文档不可用", 404)
    return doc


def read_current(db, actor, doc):
    article = read_article(db, actor, ArticleRead(document_id=doc.id))
    parsed, row = parse_current(db, doc, article)
    return article, parsed, row


def focused_ids(actor, doc):
    scope = actor.document_scope or {}
    if scope.get("block_ids"):
        if (
            scope.get("document_ids") != [doc.id]
            or doc.content_hash != scope["expected_hash"]
            or doc.lifecycle_version != scope["expected_version"]
        ):
            raise Problem("version_conflict", "所选原文已变化，请重新选择段落", 409)
        return set(scope["block_ids"])
    return None


@action(
    "kb_read_blocks",
    BlockQuery,
    "kb:structure",
    description="读取授权文章当前段落。可用 block_id 定位，按 next_offset 翻页时保留 expected_hash 和 expected_version。只对 editable 段提出纯文字修改。",
)
def read_blocks(db, actor, data):
    doc = authorized(db, actor, data.document_id)
    check_base(doc, data)
    allowed = focused_ids(actor, doc)
    article, parsed, row = read_current(db, actor, doc)
    anchor = str(data.block_id) if data.block_id else None
    resolved = parsed.aliases.get(anchor, anchor)
    found = [
        (i, b)
        for i, b in enumerate(parsed.blocks)
        if (not allowed or b.id in allowed)
        and (not resolved or resolved == b.id)
        and (not data.query or data.query.casefold() in b.text.casefold())
    ]
    if (data.block_id or allowed) and not found:
        raise Problem("block_not_found", "指定段落已移除、无法定位或不在本轮范围内", 404)
    result = []
    size = 0
    for position, block in found[data.offset : data.offset + data.limit]:
        item = block.exported(doc.id, position)
        if resolved != anchor:
            item["merged_from"] = anchor
        if machine_reader(actor):
            check_secret(item["text"])
            if result and size + len(item["text"]) > 12000:
                break
        size += len(item["text"])
        result.append(item)
    cursor = data.offset + len(result)
    return {
        "document_id": doc.id,
        "title": doc.title,
        "format": article["format"],
        "content_hash": doc.content_hash,
        "lifecycle_version": doc.lifecycle_version,
        "version_id": row.id if row else None,
        "offset": data.offset,
        "items": result,
        "total": len(found),
        "next_offset": cursor if cursor < len(found) else None,
    }


def link_item(db, actor, edge, peer, inbound, cache, anchors):
    anchor = edge.block_id if inbound else edge.target_block_id
    origin = edge.target_block_id if inbound else edge.block_id
    info = {"origin_block_id": origin, "embedded": edge.embedded}
    if not peer:
        return {**info, "status": "unavailable"}
    item = {**info, "document_id": peer.id, "title": peer.title, "block_id": anchor, "status": "ok"}
    if machine_reader(actor):
        check_secret(peer.title)
    if not anchor:
        return item
    # Only the accessible peer is opened. Never copy live target text into the source,
    # an artifact, the vector index or a cache shared across requests.
    try:
        if peer.id not in cache:
            _, parsed, _ = read_current(db, actor, peer)
            wanted = {parsed.aliases.get(key, key) for key in anchors[peer.id]}
            cache[peer.id] = ({b.id: b.text[:600] for b in parsed.blocks if b.id in wanted}, parsed.aliases)
        excerpts, aliases = cache[peer.id]
        if anchor in aliases:
            item["merged_from"] = anchor
            item["block_id"] = anchor = aliases[anchor]
        snippet = excerpts.get(anchor)
        if snippet is None:
            item["status"] = "missing_block"
        else:
            item["excerpt"] = snippet
    except Problem as error:
        if machine_reader(actor):
            return None
        item["status"] = "offline" if error.status == 503 else "unavailable"
    return item


@action(
    "kb_document_links",
    LinkQuery,
    "kb:structure",
    description="查看授权范围内的页面或段落链接。outgoing 是本页引用，incoming 是指向本页的反向链接。",
)
def document_links(db, actor, data):
    doc = authorized(db, actor, data.document_id)
    inbound = data.direction == "incoming"
    machine = machine_reader(actor)
    peer = DocumentLink.document_id if inbound else DocumentLink.target_id
    base = DocumentLink.target_id if inbound else DocumentLink.document_id
    visible = [
        Document.id == peer,
        Document.deleted_at.is_(None),
        scoped_documents(actor),
        Document.library_id.in_(select(Library.id).where(Library.owner_id == actor.user_id)),
    ]
    if machine:
        visible += [Document.search_enabled.is_(True), Document.status != "quarantined"]
        for permission in ("kb:read", "kb:structure"):
            choices = actor.allowed(permission)
            if "*" not in choices:
                visible.append(Document.library_id.in_(choices))
    query = select(DocumentLink, Document).join(Document, and_(*visible), isouter=not inbound and not machine)
    query = query.where(
        base == doc.id, DocumentLink.content_hash == (Document.content_hash if inbound else doc.content_hash)
    )
    if data.block_id:
        current = latest(db, doc.id)
        aliases = (
            (current.block_map or {}).get("merged", {})
            if current and current.content_hash == doc.content_hash
            else {}
        )
        requested = str(data.block_id)
        block = aliases.get(requested, requested)
        if inbound:
            targets = [block, *(old for old, new in aliases.items() if new == block)]
            query = query.where(DocumentLink.target_block_id.in_(targets))
        else:
            query = query.where(DocumentLink.block_id == block)
    edges = db.execute(
        query.order_by(peer, DocumentLink.position, DocumentLink.id).offset(data.offset).limit(data.limit + 1)
    ).all()
    # A page of links can span many large originals. Keep only the requested
    # excerpts and advance the cursor by the number of edges actually examined.
    items, cache, anchors = [], {}, {}
    budget = 32 * 1024 * 1024
    consumed = 0
    for edge, target in edges[: data.limit]:
        anchor = edge.block_id if inbound else edge.target_block_id
        if target and anchor:
            if target.id not in anchors:
                cost = min(target.byte_size or ARTICLE_MAX_BYTES, ARTICLE_MAX_BYTES)
                if consumed and cost > budget:
                    break
                budget -= cost
            anchors.setdefault(target.id, set()).add(anchor)
        consumed += 1
    for edge, target in edges[:consumed]:
        item = link_item(db, actor, edge, target, inbound, cache, anchors)
        if item is not None:
            items.append(item)
    return {
        "document_id": doc.id,
        "direction": data.direction,
        "items": items,
        "next_offset": data.offset + consumed if len(edges) > consumed else None,
    }
