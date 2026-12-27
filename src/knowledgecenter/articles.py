"""Article creation and editing use the same authorization, originals and import queue as files."""

import hashlib
import re
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, StringConstraints
from sqlalchemy import select

from .actions import Input, action
from .article_content import ARTICLE_MAX_BYTES, EDITOR_MAX_BYTES, pack_article, source_url, unpack_article
from .common import Problem, audit
from .document_policy import machine_reader
from .knowledge import (
    document_get,
    document_info,
    ingest_path,
    library_get,
    writable_path,
)
from .models import Library, Revision, now
from .parsers import check_secret, decode
from .storage import archive, check_library, current, library_key, read_original

EDITABLE = {".html": "html", ".htm": "html", ".md": "markdown", ".txt": "text"}


class ArticleRead(Input):
    document_id: str
    revision: str | None = None
    with_blocks: bool = False


class ArticleBody(Input):
    title: str = Field(min_length=1, max_length=300)
    source_url: str = Field(default="", max_length=2000)
    body: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(max_length=EDITOR_MAX_BYTES)
    format: Literal["html", "markdown", "text"] = "html"


class ArticleCreate(ArticleBody):
    library_id: str
    search_enabled: bool = True
    parent_id: str | None = None


class ArticleUpdate(ArticleBody):
    document_id: str
    expected_hash: str = Field(pattern="^[a-f0-9]{64}$")
    expected_version: int | None = Field(default=None, ge=1)


def filename(title, format):
    title = re.sub(r'[/\\<>:"|?*\x00-\x1f\x7f]', " ", title).strip(". ") or "未命名文章"
    stem = title.encode()[:240].decode("utf-8", errors="ignore").rstrip(". ")
    extension = {"html": ".html", "markdown": ".md", "text": ".txt"}[format]
    return stem if stem.lower().endswith(extension) else stem + extension


def encode_article(data):
    if not data.title.strip() or "\n" in data.title or "\r" in data.title:
        raise Problem("invalid_title", "标题请保持在一行")
    if data.format == "html":
        return pack_article(data.title, data.source_url, data.body)
    if not data.body.strip():
        raise Problem("empty_article", "请填写正文")
    if source_url(data.source_url):
        raise Problem("legacy_source", "纯文本或 Markdown 的来源链接请直接保留在正文中")
    content = data.body.replace("\r\n", "\n").replace("\r", "\n")
    result = content.encode()
    if len(result) > ARTICLE_MAX_BYTES:
        raise Problem("article_too_large", "在线编辑的文章最大 20 MiB", 413)
    return result


def save_article(db, actor, data, document=None, *, block_plan=None):
    from .document_versions import snapshot

    store = current(db, write=True)
    library_id = document.library_id if document else data.library_id
    db.scalar(select(Library).where(Library.id == library_id).with_for_update())
    library = library_get(db, actor, library_id, "kb:write")
    if document:
        # Refresh after obtaining the library lock: an editor can have waited behind another write.
        db.refresh(document, with_for_update=True)
        if document.deleted_at or document.content_hash != data.expected_hash or (data.expected_version is not None and document.lifecycle_version != data.expected_version):
            raise Problem(
                "version_conflict", "文章已被其他页面修改，你的内容仍保留；请重新读取最新版后合并", 409
            )
        if EDITABLE.get(PurePosixPath(document.source_path).suffix.lower()) != data.format:
            raise Problem("format_changed", "请保持文章原有格式编辑")
    else:
        from .document_workspace import validate_parent
        validate_parent(db, actor, library_id, data.parent_id)
    raw = encode_article(data)
    if document and data.format == "html" and "data-kc-block" in data.body:
        from .article_content import clean_html
        from .document_block_content import Parsed
        annotated = Parsed(clean_html(data.body, keep_blocks=True), "html")
        block_plan = [(b.hint, b.signature) for b in annotated.blocks]
    checksum = hashlib.sha256(raw).hexdigest()
    name = document.source_path if document else filename(data.title, data.format)
    writable_path(db, library.id, name)
    target = library_key(library, name)
    try:
        check_library(store, library)
        previous = store.read(target, missing=True)
        if document:
            if previous is None:
                raise Problem("source_offline", "文章原件暂不可用", 503)
            previous_hash = hashlib.sha256(previous).hexdigest()
            if previous_hash not in {document.content_hash, checksum}:
                raise Problem("version_conflict", "原件已经变化，请重新读取后核对", 409)
            if previous_hash == document.content_hash:
                archive(db, library, previous, document.content_hash)
            else:
                previous = read_original(db, library, name, checksum=document.content_hash, revision=True)
            snapshot(db, document, previous, actor, kind="baseline")
        elif previous is not None and hashlib.sha256(previous).hexdigest() != checksum:
            raise Problem("filename_conflict", "已有同名文章，请换一个标题后保存", 409)
        from .membership import check_document
        check_document(db, library, name, checksum, len(raw))
        store.put(target, raw)
        doc = ingest_path(db, library, name, checksum, len(raw), search_enabled=document.search_enabled if document else data.search_enabled, parent_id=document.parent_id if document else data.parent_id)
        library.scan_generation += 1
        if doc.title != data.title:
            doc.updated_at = now()
        doc.title = data.title
        if document:
            doc.lifecycle_version += 1
        snapshot(db, doc, raw, actor, kind="edit" if document else "created", block_plan=block_plan)
        audit(db, actor, "kb.article_update" if document else "kb.article_create", doc.id, bytes=len(raw))
        return document_info(doc)
    except OSError:
        raise Problem("source_offline", "保存结果尚未确认，请恢复连接后核对或重试", 503) from None


@action("kb_create_article", ArticleCreate, "kb:write", write=True, mcp=False)
def create_article(db, actor, data):
    return save_article(db, actor, data)


@action("kb_update_article", ArticleUpdate, "kb:write", write=True, mcp=False)
def update_article(db, actor, data):
    return save_article(db, actor, data, document_get(db, actor, data.document_id, "kb:write"))


@action("kb_read_article", ArticleRead, "kb:read", mcp=False)
def read_article(db, actor, data):
    doc = document_get(db, actor, data.document_id)
    library = library_get(db, actor, doc.library_id)
    machine = machine_reader(actor)
    if machine and doc.status == "quarantined":
        raise Problem("quarantined_sensitive", "当前原件已隔离，无法提供给助手", 403)
    article = article_content(db, library, doc, data.revision, for_retrieval=machine)
    if data.with_blocks and not machine and not data.revision and article["format"] == "html":
        from .document_blocks import parse_current
        try:
            parsed, _ = parse_current(db, doc, article)
        except Problem as error:
            if error.code != "block_limit":
                raise
        else:
            article["body"] = parsed.render()
    if machine:
        # The assistant can verify a new original before the background parser sees it.
        # Screen the actual immutable version returned, including metadata and image alt text.
        for field in ("title", "source_url", "source_path", "body"):
            check_secret(article[field])
        for label in article["labels"]:
            check_secret(label)
    return article


def article_content(db, library, doc, revision=None, *, for_retrieval=False):
    format = EDITABLE.get(PurePosixPath(doc.source_path).suffix.lower())
    if not format:
        raise Problem("unsupported_article", "此文件请下载原件后编辑")
    checksum = doc.content_hash
    if revision:
        version = db.scalar(
            select(Revision).where(Revision.document_id == doc.id, Revision.revision == revision)
        )
        if not version or not version.content_hash:
            raise Problem("revision_not_found", "此文章版本不存在", 404)
        checksum = version.content_hash
    try:
        raw = read_original(
            db, library, doc.source_path, checksum=checksum, revision=bool(revision), limit=ARTICLE_MAX_BYTES
        )
        if format == "html":
            article = unpack_article(raw, doc.title, for_retrieval=for_retrieval)
        else:
            body = decode(raw)
            suffix = PurePosixPath(doc.title).suffix
            title = doc.title[: -len(suffix)] if suffix.lower() in {".md", ".txt"} else doc.title
            article = {"title": title, "source_url": "", "body": body, "format": format}
        return {
            **document_info(doc),
            **article,
            "title": doc.title if format == "html" else article["title"],
            "content_hash": checksum,
            "revision": revision,
            "is_current": checksum == doc.content_hash,
        }
    except OSError:
        raise Problem("source_offline", "文章原件暂不可用，请稍后重试", 503) from None
