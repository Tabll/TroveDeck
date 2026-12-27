"""Assistant proposals are inert; only an owner-confirmed request adopts a result."""

import html
import json
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import func, select

from .actions import Input, action
from .assistant_sources import MARKER, article_text, public_source, reference_actor, require_sources
from .common import Actor, Problem, audit, expected, fields, idempotent
from .document_policy import human_only
from .knowledge import document_get, library_get
from .models import AssistantArtifact, AssistantRun, AssistantSource, Library, Link, now, uid

MAX_BODY = 64000


class DocumentProposal(Input):
    title: str = Field(min_length=1, max_length=300)
    body: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=1, max_length=MAX_BODY)
    format: Literal["markdown", "html", "text"] = "markdown"
    document_id: UUID | None = None
    expected_hash: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    expected_version: int | None = Field(default=None, ge=1)
    source_ids: list[UUID] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def target(self):
        if (self.document_id and not (self.expected_hash and self.expected_version)) or (not self.document_id and (self.expected_hash or self.expected_version)):
            raise ValueError("修改文档需要准确的原文哈希与版本；新文档不能指定旧版本")
        if not self.body.strip() or "\n" in self.title or "\r" in self.title:
            raise ValueError("请提供正文及单行标题")
        return self


class TodoSuggestion(Input):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=5000)
    priority: int = Field(default=1, ge=0, le=3)
    due_date: date | None = None
    due_at: datetime | None = None
    timezone: str = "Asia/Shanghai"
    source_ids: list[UUID] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def time(self):
        from .todos import TodoCreate
        TodoCreate.model_validate({**self.model_dump(exclude={"source_ids"}), "list_id": "pending"})
        return self


class TodoProposal(Input):
    title: str = Field(default="待办建议", min_length=1, max_length=300)
    items: list[TodoSuggestion] = Field(min_length=1, max_length=20)


class ArtifactDecision(Input):
    expected_version: int = Field(ge=1)
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    operation: Literal["draft", "todos", "paragraphs", "reject"]
    confirmed: bool = False
    library_id: UUID | None = None
    list_id: UUID | None = None
    selected: list[int] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def valid(self):
        if self.operation != "reject" and not self.confirmed:
            raise ValueError("请先核对并确认")
        if len(set(self.selected)) != len(self.selected) or any(i < 0 for i in self.selected):
            raise ValueError("条目选择无效")
        if self.operation == "paragraphs" and (not self.library_id or self.list_id or not self.selected):
            raise ValueError("请选择资料库和要采纳的段落")
        if self.operation == "draft" and (not self.library_id or self.list_id or self.selected):
            raise ValueError("请选择草稿资料库")
        if self.operation == "todos" and (not self.list_id or not self.selected or self.library_id):
            raise ValueError("请选择待办清单及需要创建的条目")
        if self.operation == "reject" and (self.library_id or self.list_id or self.selected):
            raise ValueError("拒绝不能携带保存目标")
        return self


def signature(row):
    from .assistant_tools import fingerprint
    return fingerprint([row.id, row.kind, row.title, row.payload, row.source_ids, row.version])


def metadata(row):
    return {**fields(row, "id", "run_id", "kind", "title", "state", "version", "receipt", "created_at"),
        "fingerprint": signature(row), "expires_at": (row.created_at + timedelta(days=7)).isoformat()}


def owned(db, actor, artifact_id):
    row = db.get(AssistantArtifact, artifact_id)
    if not row or row.owner_id != actor.user_id:
        raise Problem("not_found", "成果不存在", 404)
    from .assistant_runtime import owned_run
    if row.run_id:
        owned_run(db, actor, row.run_id)
    return row


def proposal_run(db, actor):
    if actor.kind != "assistant" or not actor.id.startswith("assistant:"):
        raise Problem("assistant_required", "成果提案由本轮助手生成", 403)
    from .assistant_runtime import checked_run
    run = checked_run(db, actor.id.removeprefix("assistant:"))
    if run.owner_id != actor.user_id:
        raise Problem("not_found", "执行不存在", 404)
    return run


def check_target(db, actor, data):
    from .articles import ArticleRead, read_article
    doc = document_get(db, actor, str(data["document_id"]))
    if doc.content_hash != data["expected_hash"] or doc.lifecycle_version != data["expected_version"]:
        raise Problem("version_conflict", "原文已变化，请重新读取并生成修改提案；不会覆盖新版本", 409)
    article = read_article(db, actor, ArticleRead(document_id=doc.id))
    if article["format"] != data["format"]:
        raise Problem("format_changed", "修改提案需要保持原文格式", 409)
    return doc, article


def changes(before, after):
    from .document_versions import comparison_content
    left, images_left, truncated_left = comparison_content(before)
    right, images_right, truncated_right = comparison_content(after)
    return {"blocks": [{"kind": tag, "before": left[i:j], "after": right[k:end]}
        for tag, i, j, k, end in SequenceMatcher(None, left, right, autojunk=False).get_opcodes()],
        "title": {"before": before["title"], "after": after["title"]},
        "images_changed": images_left != images_right, "truncated": truncated_left or truncated_right,
        "format": after["format"]}


def create(db, run, kind, title, payload, source_ids, *, proposer=None):
    from .membership import active_account, entitlement, storage_totals
    owner = run.owner_id if run else proposer.user_id
    user = active_account(db, owner, lock=True)
    source_ids = list(dict.fromkeys(source_ids))
    if run:
        require_sources(db, run, source_ids)
    size = len(json.dumps(payload, ensure_ascii=False).encode())
    if size > 256000:
        raise Problem("artifact_size", "成果过大，请拆成更小的提案", 413)
    if run and db.scalar(select(func.count()).select_from(AssistantArtifact).where(AssistantArtifact.run_id == run.id)) >= 12:
        raise Problem("artifact_limit", "本轮最多生成 12 份成果", 409)
    if db.scalar(select(func.count()).select_from(AssistantArtifact).where(AssistantArtifact.owner_id == owner, AssistantArtifact.state == "proposed")) >= 100:
        raise Problem("artifact_limit", "请先保存或拒绝现有待审阅成果", 409)
    limit = entitlement(db, user)["limits"]["storage_bytes"]
    if limit is not None and storage_totals(db, user.id)["bytes"] + size > limit:
        raise Problem("storage_quota", "文档空间不足，无法保留新成果", 409)
    row = AssistantArtifact(id=uid(), owner_id=owner, run_id=run.id if run else None, kind=kind,
        target_document_id=payload["document_id"] if kind == "paragraphs" else None,
        title=title, payload=payload, source_ids=source_ids, byte_size=size, state="proposed", version=1, receipt={}, created_at=now())
    db.add(row)
    db.flush()
    from .assistant_runtime import emit
    if run:
        emit(db, run, "artifact", metadata(row))
    audit(db, proposer or Actor(run.owner_id, "assistant:" + run.id, kind="assistant"), "assistant.artifact_proposed", row.id, kind=kind)
    return {"artifact_id": row.id, "state": "proposed", "notice": "已准备成果，等待本人在成果面板审阅。尚未保存文档或创建待办。"}


@action("assistant_propose_document", DocumentProposal, "kb:read", write=True, mcp=False,
    description="生成可审阅文档或修改提案，source_ids 仅来自实际读取；不会发布或保存私人草稿")
def propose_document(db, actor, data):
    run = proposal_run(db, actor)
    payload = data.model_dump(mode="json")
    if data.document_id:
        doc, before = check_target(db, actor, payload)
        payload["library_id"] = doc.library_id
        payload["source_url"] = before.get("source_url", "")
        # A complete diff must remain reviewable, including unchanged original sections.
        if len(article_text(before)) > 64000:
            raise Problem("artifact_baseline_size", "原文过长，请在文档编辑器分段编辑", 422)
        if changes(before, payload)["truncated"]:
            raise Problem("preview_too_large", "无法完整预览修改，请在文档编辑器分段处理", 422)
    refs = [str(value) for value in data.source_ids]
    refs += MARKER.findall(data.body)
    return create(db, run, "document", data.title, payload, refs)


@action("assistant_propose_todos", TodoProposal, "todo:read", write=True, mcp=False,
    description="准备待办建议，包含标题说明优先级截止时间及来源；本人选择清单和条目并确认后才创建")
def propose_todos(db, actor, data):
    run = proposal_run(db, actor)
    refs = [str(value) for item in data.items for value in item.source_ids]
    return create(db, run, "todos", data.title, data.model_dump(mode="json"), refs)


def read(db, actor, row):
    sources = list(db.scalars(select(AssistantSource).where(AssistantSource.id.in_(row.source_ids), AssistantSource.owner_id == actor.user_id)))
    result = {**metadata(row), "payload": row.payload,
        "sources": [public_source(db, item, reference_actor(actor.user_id)) for item in sources]}
    result["source_unavailable"] = len(sources) != len(row.source_ids) or any(not item["available"] for item in result["sources"])
    if row.kind == "paragraphs" and row.state == "proposed":
        from .document_paragraphs import replay
        try:
            replay(db, row, list(range(len(row.payload["changes"]))))
        except Problem as error:
            result["conflict"] = error.message
    if row.kind == "document" and row.payload.get("document_id") and row.state == "proposed":
        try:
            _, before = check_target(db, reference_actor(actor.user_id), row.payload)
            result["diff"] = changes(before, {**row.payload, "body": source_footer(db, row, row.payload["body"], row.payload["format"])})
        except Problem as error:
            result["conflict"] = error.message
    return result


def source_footer(db, row, body, format):
    from .config import settings
    base = settings().public_base_url.rstrip("/") + "/app/assistant?source="
    refs = list(db.scalars(select(AssistantSource).where(AssistantSource.id.in_(row.source_ids), AssistantSource.owner_id == row.owner_id)))
    order = list(dict.fromkeys([*MARKER.findall(body), *row.source_ids]))
    refs.sort(key=lambda ref: order.index(ref.id))
    by_id = {ref.id: index + 1 for index, ref in enumerate(refs)}
    body = MARKER.sub(lambda m: f"[{by_id[m[1]]}]" if m[1] in by_id else "[未核验引用]", body)
    if not refs:
        return body
    if format == "html":
        return body + "<h2>参考来源</h2><ol>" + "".join(f'<li><a href="{html.escape(base + ref.id)}">{html.escape(ref.reference["title"])}</a></li>' for ref in refs) + "</ol>"
    return body + "\n\n参考来源\n\n" + "\n".join(f'{index + 1}. [{ref.reference["title"].replace("[", "（").replace("]", "）")}]({base + ref.id})' for index, ref in enumerate(refs))


def decide(db, actor, artifact_id, data, key):
    human_only(actor)
    from . import document_policy, embedding
    from .storage import fence
    fence(db, write=False)
    embedding.fence(db)
    document_policy.fence(db)
    row = owned(db, actor, artifact_id)
    if data.operation in {"draft", "paragraphs"}:
        library = library_get(db, actor, str(data.library_id), "kb:write")
        db.get(Library, library.id, with_for_update=True)
    from .membership import active_account
    active_account(db, actor.user_id, lock=True)
    db.refresh(row, with_for_update=True)

    def execute():
        if row.state != "proposed":
            if row.receipt.get("decision") == data.model_dump(mode="json"):
                return {"id": row.id, "state": row.state, "receipt": row.receipt}
            raise Problem("artifact_closed", "此成果已处理或已失效，请刷新核对", 409)
        expected(row, data.expected_version)
        if signature(row) != data.fingerprint:
            raise Problem("approval_changed", "成果内容已变化，请重新核对", 409)
        if data.operation != "reject" and row.created_at + timedelta(days=7) <= now():
            raise Problem("artifact_expired", "成果提案已超过 7 天，请重新生成", 409)
        if data.operation == "reject":
            row.state, row.payload, row.byte_size = "rejected", {}, 0
            receipt = {}
        else:
            run = db.get(AssistantRun, row.run_id) if row.run_id else None
            sources = require_sources(db, run, row.source_ids) if run else []
            if data.operation == "paragraphs":
                from .document_paragraphs import adopt
                receipt = adopt(db, actor, row, data)
            elif data.operation == "draft":
                if row.kind != "document":
                    raise Problem("artifact_kind", "此成果不能保存为文档", 422)
                payload = row.payload
                doc = None
                if payload.get("document_id"):
                    doc, before = check_target(db, reference_actor(actor.user_id), payload)
                    if doc.library_id != str(data.library_id):
                        raise Problem("artifact_target", "修改草稿不能更换资料库", 409)
                    if changes(before, {**payload, "body": source_footer(db, row, payload["body"], payload["format"])})["truncated"]:
                        raise Problem("preview_too_large", "无法完整预览修改，请在文档编辑器分段处理", 422)
                from .article_drafts import DraftSave, save_draft
                row.byte_size = 0
                db.flush()
                draft = save_draft(db, actor, DraftSave(draft_id=uid(), account_id=actor.user_id, expected_version=0,
                    library_id=str(data.library_id), document_id=doc.id if doc else None,
                    title=row.title, format=payload["format"], body=source_footer(db, row, payload["body"], payload["format"]),
                    source_url=payload.get("source_url", ""), search_enabled=doc.search_enabled if doc else True,
                    base_hash=payload.get("expected_hash"), base_version=payload.get("expected_version")))
                receipt = {"draft_id": draft["id"], "library_id": draft["library_id"], "document_id": draft["document_id"]}
            elif data.operation == "todos":
                if row.kind != "todos" or any(i >= len(row.payload["items"]) for i in data.selected):
                    raise Problem("artifact_selection", "待办条目选择无效", 422)
                from .todos import TodoCreate, create_item, get_list
                get_list(db, actor, str(data.list_id), "todo:write")
                created = []
                for index in data.selected:
                    item = row.payload["items"][index]
                    todo = create_item(db, actor, TodoCreate.model_validate({**{k: v for k, v in item.items() if k != "source_ids"}, "list_id": str(data.list_id)}))
                    for document_id in {source.document_id for source in sources if source.document_id and source.id in item["source_ids"]}:
                        db.add(Link(todo_id=todo["id"], target_type="document", target_id=document_id))
                    created.append(todo["id"])
                receipt = {"todo_ids": created, "list_id": str(data.list_id)}
            row.state, row.byte_size = "adopted", 0
            # Adopted content lives in the independent draft/todo, not a second unmetered copy.
            row.payload = {}
        row.version += 1
        row.receipt = {**receipt, "decision": data.model_dump(mode="json")}
        audit(db, actor, "assistant.artifact_" + data.operation, row.id, version=row.version)
        return {"id": row.id, "state": row.state, "receipt": row.receipt}

    return idempotent(db, actor, "assistant.artifact_decision", {"id": row.id, **data.model_dump(mode="json")}, key, execute)
