"""Explicit source restrictions are independent of model-authored tool parameters."""

from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import select

from .actions import Input
from .common import Problem
from .models import Document, Library


class SourceScope(Input):
    mode: Literal["all", "libraries", "documents"] = "all"
    library_ids: list[UUID] = Field(default_factory=list, max_length=20)
    document_ids: list[UUID] = Field(default_factory=list, max_length=20)

    ask_only: bool = Field(default=False, exclude_if=lambda v: not v)
    block_ids: list[UUID] = Field(default_factory=list, max_length=20, exclude_if=lambda v: not v)
    expected_hash: str | None = Field(default=None, pattern="^[a-f0-9]{64}$", exclude_if=lambda v: v is None)
    expected_version: int | None = Field(default=None, ge=1, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def valid(self):
        if len(set(self.library_ids)) != len(self.library_ids) or len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("资料范围不能重复")
        if (self.mode == "all" and (self.library_ids or self.document_ids)
                or self.mode == "libraries" and (not self.library_ids or self.document_ids)
                or self.mode == "documents" and (not self.document_ids or self.library_ids)):
            raise ValueError("请选择与范围类型匹配的资料")
        if self.ask_only or self.block_ids or self.expected_hash or self.expected_version:
            if (self.mode != "documents" or len(self.document_ids) != 1 or not self.block_ids
                    or len(set(self.block_ids)) != len(self.block_ids) or not self.expected_hash or not self.expected_version):
                raise ValueError("请选择同一文档的段落并提供读取时的版本")
        return self


def normalized(scope):
    value = SourceScope.model_validate(scope or {}).model_dump(mode="json")
    value["library_ids"].sort()
    value["document_ids"].sort()
    if value.get("block_ids"):
        value["block_ids"].sort()
    return value


def validate(db, owner_id, scope):
    value = normalized(scope)
    if value["mode"] == "libraries":
        ids = set(db.scalars(select(Library.id).where(Library.owner_id == owner_id, Library.id.in_(value["library_ids"]))))
        if ids != set(value["library_ids"]):
            raise Problem("source_scope_invalid", "所选资料库不存在或无权访问", 404)
    elif value["mode"] == "documents":
        ids = set(db.scalars(select(Document.id).join(Library).where(Library.owner_id == owner_id,
            Document.id.in_(value["document_ids"]), Document.deleted_at.is_(None), Document.search_enabled.is_(True))))
        if ids != set(value["document_ids"]):
            raise Problem("source_scope_invalid", "所选文档不存在、已删除或已设为仅阅读，请重新选择", 409)
        if value.get("block_ids"):
            row = db.get(Document, value["document_ids"][0], populate_existing=True)
            if (not row or row.content_hash != value["expected_hash"] or row.lifecycle_version != value["expected_version"]
                    or row.status == "quarantined" or not row.search_enabled or row.deleted_at):
                raise Problem("version_conflict", "选定段落对应的文章已变化或不可用，请重新选择", 409)
    return value


def restricted(scope):
    return (scope or {}).get("mode", "all") != "all"


def allowed_tool(scope, name):
    if (scope or {}).get("block_ids"):
        return name == "kb_read_blocks" or (name == "assistant_propose_paragraphs" and not scope.get("ask_only"))
    if not restricted(scope):
        return True
    # A narrow-source answer must not indirectly retrieve other business records or remote tools.
    return name in {"kb_list_libraries", "kb_list_documents", "kb_read_document", "kb_read_chunk",
        "kb_read_blocks", "kb_document_links", "assistant_propose_paragraphs",
        "kb_read_article", "kb_search", "kb_status", "assistant_propose_document", "assistant_propose_todos"}


def library_ids(db, owner_id, scope):
    value = normalized(scope)
    if value["mode"] == "documents":
        return list(db.scalars(select(Document.library_id).join(Library).where(Library.owner_id == owner_id,
            Document.id.in_(value["document_ids"])).distinct()))
    return value["library_ids"] if value["mode"] == "libraries" else ["*"]
