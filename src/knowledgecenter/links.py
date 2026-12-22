from typing import Literal

from sqlalchemy import select

from .actions import Input, action
from .common import Problem, audit, fields
from .db import transaction
from .knowledge import document_get
from .ledger import get_transaction
from .models import LedgerAttachment, Link
from .todos import TodoCreate, TodoID, create_item, get_item
from .vault import get_secret, metadata


class NewLink(Input):
    todo_id: str
    target_type: Literal["document", "transaction", "secret"]
    target_id: str


class RemoveLink(Input):
    link_id: str


class TodoFromDocument(Input):
    document_id: str
    list_id: str


class ReferenceTarget(Input):
    target_type: Literal["document", "transaction", "secret"]
    target_id: str


@action("link_references", ReferenceTarget, "todo:read", mcp=False, description="查询指向指定文档、交易或凭据目录的反向关联待办与交易")
def references(db, actor, data):
    target(db, actor, data.target_type, data.target_id)
    result = []
    for link in db.scalars(
        select(Link).where(Link.target_type == data.target_type, Link.target_id == data.target_id)
    ):
        try:
            item = get_item(db, actor, link.todo_id)
            result.append({"id": item.id, "title": item.title, "page": "todos", "kind": "待办"})
        except Problem:
            continue
    if data.target_type == "document":
        for link in db.scalars(
            select(LedgerAttachment).where(LedgerAttachment.document_id == data.target_id)
        ):
            try:
                item = get_transaction(db, actor, link.transaction_id)
                result.append(
                    {
                        "id": item.id,
                        "title": f"{item.business_date} {item.merchant or item.category}",
                        "page": "finance",
                        "kind": "交易",
                    }
                )
            except Problem:
                continue
    return {"items": result}


@action("todo_from_document", TodoFromDocument, "todo:write", write=True, mcp=False, description="从文档快速创建一条带文档关联的待办（需同时开放知识库权限）")
def todo_from_document(db, actor, data):
    document = document_get(db, actor, data.document_id)
    item = create_item(
        db,
        actor,
        TodoCreate(
            list_id=data.list_id,
            title=("阅读：" + document.title)[:300],
            description="资料：" + document.title,
        ),
    )
    db.add(Link(todo_id=item["id"], target_type="document", target_id=document.id))
    return item


def target(db, actor, kind, item_id):
    if kind == "document":
        row = document_get(db, actor, item_id)
        return {"title": row.title, "page": "knowledge"}
    if kind == "transaction":
        row = get_transaction(db, actor, item_id)
        return {"title": f"{row.business_date} {row.merchant or row.category}", "page": "finance"}
    with transaction(vault=True) as secret_db:
        row = get_secret(secret_db, actor, item_id)
        return {"title": metadata(row)["name"], "page": "secrets"}


@action("link_create", NewLink, "todo:write", write=True, mcp=False, description="为待办建立到文档、交易或凭据目录的关联（需对应模块读权限）")
def create(db, actor, data):
    item = get_item(db, actor, data.todo_id, "todo:write", lock=True)
    target(db, actor, data.target_type, data.target_id)
    row = db.scalar(
        select(Link).where(
            Link.todo_id == item.id, Link.target_type == data.target_type, Link.target_id == data.target_id
        )
    )
    if not row:
        row = Link(**data.model_dump())
        db.add(row)
        db.flush()
        audit(db, actor, "todo.linked", item.id, link_id=row.id)
    return fields(row, "id", "todo_id", "target_type", "target_id")


@action("link_list", TodoID, "todo:read", mcp=False, description="列出指定待办已关联的文档、交易与凭据目录")
def list_links(db, actor, data):
    get_item(db, actor, data.item_id)
    result = []
    for row in db.scalars(select(Link).where(Link.todo_id == data.item_id)):
        try:
            value = target(db, actor, row.target_type, row.target_id)
        except Problem:
            continue
        result.append({**fields(row, "id", "target_type", "target_id"), **value})
    return {"items": result}


@action("link_delete", RemoveLink, "todo:write", write=True, mcp=False, description="移除一条待办的跨模块关联")
def delete(db, actor, data):
    row = db.get(Link, data.link_id)
    if not row:
        raise Problem("not_found", "关联不存在", 404)
    get_item(db, actor, row.todo_id, "todo:write", lock=True)
    db.delete(row)
    return {"ok": True}


class AttachmentInput(Input):
    transaction_id: str
    document_id: str
    expected_version: int


@action("finance_attach_document", AttachmentInput, "finance:write", write=True, mcp=False, description="将知识库文档作为凭证关联到账本交易，expected_version 为交易当前版本")
def attach_document(db, actor, data):
    from .common import expected
    from .models import LedgerAttachment

    row = get_transaction(db, actor, data.transaction_id, "finance:write", lock=True)
    expected(row, data.expected_version)
    document_get(db, actor, data.document_id)
    existing = db.scalar(
        select(LedgerAttachment).where(
            LedgerAttachment.transaction_id == row.id, LedgerAttachment.document_id == data.document_id
        )
    )
    if not existing:
        db.add(LedgerAttachment(transaction_id=row.id, document_id=data.document_id))
        row.version += 1
        audit(db, actor, "finance.attachment_added", row.id, version=row.version)
    return {"transaction_id": row.id, "version": row.version}


def attachments(db, actor, transaction_id):
    from .models import LedgerAttachment

    result = []
    for link in db.scalars(select(LedgerAttachment).where(LedgerAttachment.transaction_id == transaction_id)):
        try:
            doc = document_get(db, actor, link.document_id)
            result.append({"id": link.id, "document_id": doc.id, "title": doc.title})
        except Problem:
            continue
    return result
