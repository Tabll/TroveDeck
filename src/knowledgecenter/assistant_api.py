"""Cookie-authenticated assistant control and replayable SSE; no model secrets reach browsers."""

import asyncio
import base64
import json
import time
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import unquote
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import Field, field_validator, model_validator
from sqlalchemy import func, select

from . import assistant_artifacts as artifacts
from . import assistant_config as catalog
from . import assistant_history as history
from . import assistant_images as images
from . import assistant_mcp
from . import assistant_operations as operations
from . import assistant_runtime as runtime
from .actions import Input
from .assistant_scope import SourceScope
from .common import Problem, audit, digest, expected, fields
from .db import transaction
from .models import (
    AssistantArtifact,
    AssistantConversation,
    AssistantEvent,
    AssistantRun,
    AssistantUsage,
    User,
    now,
)

router = APIRouter(prefix="/api/v1/assistant")


def identity(request, write=False, admin=False):
    from .app import actor_for

    with transaction() as db:
        actor = actor_for(db, request, write)
        actor.human()
        if admin:
            catalog.admin_only(actor)
        return actor


class ConversationInput(Input):
    id: UUID
    title: str = Field(default="新对话", min_length=1, max_length=100)


class ConversationChange(Input):
    title: str = Field(min_length=1, max_length=100)
    archived: bool = False
    expected_version: int


class RunInput(Input):
    source_scope: SourceScope = Field(default_factory=SourceScope)
    use_memory: bool = True
    memory_libraries: list[UUID] = Field(default_factory=list, max_length=20)
    force_compact: bool = False
    conversation_id: str = Field(min_length=36, max_length=36)
    connection_id: str = Field(min_length=36, max_length=36)
    prompt: str = Field(default="", max_length=16000)
    image_ids: list[UUID] = Field(default_factory=list, max_length=images.MAX_PER_MESSAGE)
    reasoning: str | None = None
    modules: list[str] = Field(
        default_factory=lambda: ["knowledge", "todos", "finance", "calendar"], max_length=6
    )
    external_ids: list[str] = Field(default_factory=list, max_length=8)
    probe: bool = False
    expected_connection_version: int | None = Field(default=None, ge=1)
    capability_checks: list[Literal["text", "tools", "images", "reasoning", "structured"]] = Field(default_factory=list, max_length=5)

    @field_validator("modules", "external_ids", "image_ids", "capability_checks")
    @classmethod
    def unique(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("不能重复选择")
        return value

    @model_validator(mode="after")
    def meaningful(self):
        self.prompt = self.prompt.strip()
        if self.capability_checks and (not self.probe or self.modules or self.external_ids or self.image_ids or self.memory_libraries or self.force_compact or self.source_scope.mode != "all"):
            raise ValueError("能力测试仅使用合成样例，不能携带业务工具、附件或整理任务")
        if self.capability_checks:
            self.use_memory = False
        if not self.prompt and not self.image_ids:
            raise ValueError("请输入消息或添加图片")
        return self


class ParagraphRun(Input):
    document_id: UUID
    block_ids: list[UUID] = Field(min_length=1, max_length=20)
    expected_hash: str = Field(pattern="^[a-f0-9]{64}$")
    expected_version: int = Field(ge=1)
    connection_id: UUID
    instruction: str = Field(min_length=1, max_length=4000)
    ask_only: bool = False

    @field_validator("block_ids")
    @classmethod
    def unique_blocks(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("请勿重复选择同一段落")
        return value


class ApprovalInput(Input):
    allow: bool
    fingerprint: str = Field(min_length=64, max_length=64)


class VersionInput(Input):
    expected_version: int


class ImageEstimateInput(Input):
    connection_id: UUID
    image_ids: list[UUID] = Field(min_length=1, max_length=images.MAX_PER_MESSAGE)


@router.get("/sources/{source_id}")
def source_read(request: Request, source_id: UUID):
    from .assistant_sources import read_source
    actor = identity(request)
    with transaction() as db:
        return read_source(db, actor, str(source_id))


@router.get("/conversations/{conversation_id}/artifacts")
def artifact_list(request: Request, conversation_id: UUID, offset: Annotated[int, Query(ge=0, le=10000)] = 0):
    actor = identity(request)
    with transaction() as db:
        runtime.owned_conversation(db, actor, str(conversation_id))
        rows = list(db.scalars(select(AssistantArtifact).join(AssistantRun).where(
            AssistantRun.conversation_id == str(conversation_id), AssistantArtifact.owner_id == actor.user_id)
            .order_by(AssistantArtifact.created_at.desc(), AssistantArtifact.id).offset(offset).limit(51)))
        return {"items": [artifacts.metadata(row) for row in rows[:50]], "has_more": len(rows) > 50}


@router.get("/artifacts/{artifact_id}")
def artifact_read(request: Request, artifact_id: UUID):
    actor = identity(request)
    with transaction() as db:
        from .document_policy import fence
        from .storage import fence as storage_fence
        storage_fence(db)
        fence(db)
        return artifacts.read(db, actor, artifacts.owned(db, actor, str(artifact_id)))


@router.post("/artifacts/{artifact_id}/decision")
def artifact_decision(request: Request, artifact_id: UUID, data: artifacts.ArtifactDecision):
    actor = identity(request, True)
    with transaction() as db:
        return artifacts.decide(db, actor, str(artifact_id), data, request.headers.get("idempotency-key"))


@router.post("/image-estimate")
def image_estimate(request: Request, data: ImageEstimateInput):
    from .assistant_budget import image_estimate as estimate
    from .membership import check_model
    actor = identity(request)
    connection = catalog.get_connection(str(data.connection_id), actor=actor)
    if connection["kind"] != "model" or not connection["config"].get("supports_images"):
        raise Problem("model_no_images", "请选择支持图片的模型", 422)
    with transaction() as db:
        check_model(db, actor.user_id, connection["id"])
        items = [images.owned_image(db, actor.user_id, str(id)) for id in data.image_ids]
        values = [estimate(connection, {"width": row.width, "height": row.height,
            "data": base64.b64encode(row.content).decode("ascii")}) for row in items]
    return {"image_tokens": sum(item[0] for item in values), "image_count": len(items),
        "policies": sorted({item[1] for item in values}), "estimated": True}


@router.get("/operations")
def operational_overview(request: Request, days: Annotated[int, Query(ge=1, le=90)] = 7, connection_id: UUID | None = None):
    return operations.overview(identity(request, admin=True), days, str(connection_id) if connection_id else None)


@router.put("/operations/policy")
def operational_policy(request: Request, data: operations.PolicyInput):
    return operations.save_policy(identity(request, True, admin=True), data, request.headers.get("idempotency-key"))


@router.get("/connections/{connection_id}/capabilities")
def capability_report(request: Request, connection_id: UUID):
    from .assistant_capabilities import latest
    return latest(identity(request, admin=True), str(connection_id))


def conversation_fields(row):
    return fields(row, "id", "title", "archived", "version", "created_at", "updated_at")


@router.put("/images/{image_id}")
async def upload_image(request: Request, image_id: UUID):
    actor = await asyncio.to_thread(identity, request, True)
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > images.MAX_UPLOAD:
            raise Problem("image_size", "每张图片需在 5 MiB 以内", 413)
    name = unquote(request.headers.get("x-file-name", "图片"))[:160]
    return await asyncio.to_thread(images.save_image, actor, str(image_id), bytes(raw), name)


@router.get("/attachments")
def attachment_storage(request: Request):
    return images.attachment_storage(identity(request))


@router.get("/images/{image_id}")
def read_image(request: Request, image_id: UUID):
    actor = identity(request)
    with transaction() as db:
        row = images.owned_image(db, actor.user_id, str(image_id))
        return Response(row.content, media_type=row.mime, headers={"Content-Disposition": "inline"})


@router.delete("/images/{image_id}")
def remove_image(request: Request, image_id: UUID):
    return images.delete_draft(identity(request, True), str(image_id))


@router.get("/connections")
def connections(request: Request, admin: bool = False, personal: bool = False):
    return catalog.list_connections(identity(request, admin=admin), admin=admin, personal=personal)


@router.post("/connections")
def add_connection(request: Request, data: catalog.ConnectionInput):
    return catalog.save_connection(
        identity(request, True), data, key=request.headers.get("idempotency-key")
    )


@router.put("/connections/{connection_id}")
def update_connection(request: Request, connection_id: UUID, data: catalog.ConnectionInput):
    return catalog.save_connection(
        identity(request, True), data, str(connection_id), request.headers.get("idempotency-key")
    )


@router.post("/connections/{connection_id}/discover")
async def discover(request: Request, connection_id: UUID, data: VersionInput):
    actor = await asyncio.to_thread(identity, request, True)
    return await assistant_mcp.discover(actor, str(connection_id), data.expected_version)


@router.get("/conversations")
def conversations(
    request: Request, archived: bool = False, offset: Annotated[int, Query(ge=0, le=100000)] = 0
):
    actor = identity(request)
    with transaction() as db:
        query = (
            select(AssistantConversation)
            .where(
                AssistantConversation.owner_id == actor.user_id,
                AssistantConversation.archived == archived,
                AssistantConversation.deleted_at.is_(None),
            )
            .order_by(AssistantConversation.updated_at.desc(), AssistantConversation.id)
        )
        items = list(db.scalars(query.offset(offset).limit(41)))
        active = db.scalar(
            select(AssistantRun)
            .where(AssistantRun.owner_id == actor.user_id, AssistantRun.state.in_(runtime.ACTIVE))
            .limit(1)
        )
        return {
            "items": [conversation_fields(r) for r in items[:40]],
            "has_more": len(items) > 40,
            "active_run": runtime.public_run(active) if active else None,
        }


@router.post("/conversations")
def create_conversation(request: Request, data: ConversationInput):
    actor = identity(request, True)
    with transaction() as db:
        db.get(User, actor.user_id, with_for_update=True)
        old = db.get(AssistantConversation, str(data.id))
        if old:
            if old.owner_id != actor.user_id or old.deleted_at is not None:
                raise Problem("not_found", "对话不存在", 404)
            return conversation_fields(old)
        row = AssistantConversation(id=str(data.id), owner_id=actor.user_id, title=data.title)
        db.add(row)
        db.flush()
        audit(db, actor, "assistant.conversation_created", row.id)
        return conversation_fields(row)


@router.post("/conversations/batch")
def batch_conversations(request: Request, data: history.ConversationBatch):
    return history.change_conversations(identity(request, True), data, request.headers.get("idempotency-key"))


@router.get("/conversations/{conversation_id}")
def get_conversation(request: Request, conversation_id: UUID, before: datetime | None = None):
    actor = identity(request)
    with transaction() as db:
        row = runtime.owned_conversation(db, actor, str(conversation_id))
        query = select(AssistantRun).where(AssistantRun.conversation_id == row.id)
        if before:
            query = query.where(AssistantRun.created_at < before)
        runs = list(db.scalars(query.order_by(AssistantRun.created_at.desc()).limit(31)))
        result = [runtime.public_run(run) for run in reversed(runs[:30])]
        usage = list(
            db.scalars(
                select(AssistantUsage)
                .where(AssistantUsage.run_id.in_([r["id"] for r in result]))
                .order_by(AssistantUsage.created_at)
            )
        )
        return {
            **conversation_fields(row),
            "runs": result,
            "has_more": len(runs) > 30,
            "usage": [runtime.public_usage(u) for u in usage],
        }


@router.put("/conversations/{conversation_id}")
def edit_conversation(request: Request, conversation_id: UUID, data: ConversationChange):
    actor = identity(request, True)
    with transaction() as db:
        row = runtime.owned_conversation(db, actor, str(conversation_id), lock=True)
        expected(row, data.expected_version)
        if db.scalar(
            select(AssistantRun.id)
            .where(AssistantRun.conversation_id == row.id, AssistantRun.state.in_(runtime.ACTIVE))
            .limit(1)
        ):
            raise Problem("assistant_busy", "请先停止执行或完成审批，再整理对话", 409)
        row.title, row.archived, row.updated_at = data.title, data.archived, now()
        row.version += 1
        audit(db, actor, "assistant.conversation_updated", row.id, archived=row.archived)
        return conversation_fields(row)


@router.post("/paragraph-runs")
async def paragraph_run(request: Request, data: ParagraphRun):
    """Open a fresh conversation with only a selected-block reader and optional proposal tool."""
    actor = await asyncio.to_thread(identity, request, True)
    key = request.headers.get("idempotency-key")
    scope = SourceScope(mode="documents", document_ids=[data.document_id], block_ids=data.block_ids,
        expected_hash=data.expected_hash, expected_version=data.expected_version, ask_only=data.ask_only)
    task = "只依据所选段落回答，标注来源" if data.ask_only else "读取所选段落，提出逐段文字修改建议"
    payload = RunInput(conversation_id=str(uuid5(NAMESPACE_URL, f"paragraph:{actor.user_id}:{key}")),
        connection_id=str(data.connection_id), use_memory=False, modules=["knowledge"], source_scope=scope,
        prompt=f"{data.instruction}\n\n{task}。请先调用 kb_read_blocks，document_id 为 {data.document_id}。")
    row = await asyncio.to_thread(runtime.start_run, actor, digest(request.cookies["kc_session"]),
                                  payload, key, new_conversation=True)
    runtime.launch(row["id"])
    return row


@router.post("/runs")
async def run(request: Request, data: RunInput):
    actor = await asyncio.to_thread(identity, request, True)
    row = await asyncio.to_thread(
        runtime.start_run,
        actor,
        digest(request.cookies["kc_session"]),
        data,
        request.headers.get("idempotency-key"),
        probe=data.probe,
    )
    runtime.launch(row["id"])
    return row


@router.get("/runs/{run_id}")
def get_run(request: Request, run_id: UUID):
    actor = identity(request)
    with transaction() as db:
        row = runtime.owned_run(db, actor, str(run_id))
        return {
            **runtime.public_run(row),
            "usage": [
                runtime.public_usage(u)
                for u in db.scalars(
                    select(AssistantUsage)
                    .where(AssistantUsage.run_id == row.id)
                    .order_by(AssistantUsage.round)
                )
            ],
        }


@router.post("/runs/{run_id}/stop")
async def stop(request: Request, run_id: UUID):
    actor = await asyncio.to_thread(identity, request, True)
    row = await asyncio.to_thread(runtime.stop, actor, str(run_id))
    task = runtime.tasks.get(str(run_id))
    if task:
        task.cancel()
    return row


@router.post("/approvals/{call_id}")
async def approve(request: Request, call_id: UUID, data: ApprovalInput):
    actor = await asyncio.to_thread(identity, request, True)
    row = await asyncio.to_thread(
        runtime.decision,
        actor,
        digest(request.cookies["kc_session"]),
        str(call_id),
        data.allow,
        data.fingerprint,
    )
    runtime.launch(row["id"])
    return row


@router.get("/runs/{run_id}/events")
async def events(request: Request, run_id: UUID, after: Annotated[int, Query(ge=0)] = 0):
    actor = await asyncio.to_thread(identity, request)
    try:
        cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        raise Problem("invalid_cursor", "事件游标无效", 422) from None

    def page(after_seq):
        from .app import actor_for

        # Revocation/expiry are checked on every read, in the same transaction as events.
        with transaction() as db:
            fresh = actor_for(db, request)
            fresh.human()
            if fresh.user_id != actor.user_id:
                raise Problem("unauthorized", "登录状态已改变", 401)
            row = runtime.owned_run(db, actor, str(run_id))
            if after_seq > row.event_seq:
                raise Problem("invalid_cursor", "事件游标超出已保存范围，请重新载入对话", 422)
            rows = list(
                db.scalars(
                    select(AssistantEvent)
                    .where(AssistantEvent.run_id == row.id, AssistantEvent.seq > after_seq)
                    .order_by(AssistantEvent.seq)
                    .limit(100)
                )
            )
            return [(r.seq, r.kind, r.payload) for r in rows], row.state, row.event_seq

    first = await asyncio.to_thread(page, cursor)

    async def stream():
        nonlocal cursor
        batch, state, latest = first
        heartbeat = time.monotonic()
        with runtime.subscribe(str(run_id)) as wake:
            primed = False
            while True:
                if await request.is_disconnected():
                    return
                for seq, kind, payload in batch:
                    yield f"id: {seq}\ndata: {json.dumps({'seq': seq, 'kind': kind, 'payload': payload}, ensure_ascii=False)}\n\n"
                    cursor = seq
                if state in runtime.TERMINAL | {"awaiting_approval"} and (cursor >= latest or not batch):
                    return
                if time.monotonic() - heartbeat >= 10:
                    yield ": heartbeat\n\n"
                    heartbeat = time.monotonic()
                if len(batch) < 100 and primed:
                    try:
                        await asyncio.wait_for(wake.wait(), timeout=5.0)
                    except TimeoutError:
                        pass
                primed = True
                wake.clear()
                try:
                    batch, state, latest = await asyncio.to_thread(page, cursor)
                except Problem:
                    yield "event: auth-expired\ndata: {}\n\n"
                    return

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


@router.get("/usage")
def usage(
    request: Request,
    admin: bool = False,
    offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    since: datetime | None = None,
    until: datetime | None = None,
    owner_id: UUID | None = None,
    connection_id: UUID | None = None,
):
    actor = identity(request, admin=admin)
    conditions = [] if admin else [AssistantUsage.owner_id == actor.user_id]
    if owner_id:
        if str(owner_id) != actor.user_id and not admin:
            raise Problem("forbidden", "不能查看其他用户的用量", 403)
        conditions.append(AssistantUsage.owner_id == str(owner_id))
    if connection_id:
        conditions.append(AssistantUsage.connection_id == str(connection_id))
    if since:
        conditions.append(AssistantUsage.created_at >= since)
    if until:
        conditions.append(AssistantUsage.created_at < until)
    with transaction(repeatable_read=True) as db:
        totals = {}
        for metric in runtime.METRICS:
            column = getattr(AssistantUsage, metric)
            value, known, count = db.execute(
                select(func.sum(column), func.count(column), func.count())
                .select_from(AssistantUsage)
                .where(*conditions)
            ).one()
            totals[metric] = {"value": value, "known_requests": known, "unknown_requests": count - known}
        rows = list(
            db.scalars(
                select(AssistantUsage)
                .where(*conditions)
                .order_by(AssistantUsage.created_at.desc())
                .offset(offset)
                .limit(51)
            )
        )
        return {
            "totals": totals,
            "items": [
                {**runtime.public_usage(row), **({"owner_id": row.owner_id} if admin else {})}
                for row in rows[:50]
            ],
            "has_more": len(rows) > 50,
        }
