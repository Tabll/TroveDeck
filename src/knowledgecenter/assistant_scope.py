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

    @model_validator(mode="after")
    def valid(self):
        if len(set(self.library_ids)) != len(self.library_ids) or len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("资料范围不能重复")
        if (self.mode == "all" and (self.library_ids or self.document_ids)
                or self.mode == "libraries" and (not self.library_ids or self.document_ids)
                or self.mode == "documents" and (not self.document_ids or self.library_ids)):
            raise ValueError("请选择与范围类型匹配的资料")
        return self


def normalized(scope):
    value = SourceScope.model_validate(scope or {}).model_dump(mode="json")
    value["library_ids"].sort()
    value["document_ids"].sort()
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
    return value


def restricted(scope):
    return (scope or {}).get("mode", "all") != "all"


def allowed_tool(scope, name):
    if not restricted(scope):
        return True
    # A narrow-source answer must not indirectly retrieve other business records or remote tools.
    return name in {"kb_list_libraries", "kb_list_documents", "kb_read_document", "kb_read_chunk",
        "kb_read_article", "kb_search", "kb_status", "assistant_propose_document", "assistant_propose_todos"}


def library_ids(db, owner_id, scope):
    value = normalized(scope)
    if value["mode"] == "documents":
        return list(db.scalars(select(Document.library_id).join(Library).where(Library.owner_id == owner_id,
            Document.id.in_(value["document_ids"])).distinct()))
    return value["library_ids"] if value["mode"] == "libraries" else ["*"]
