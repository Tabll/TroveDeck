"""Owner-only memory and working-context controls, separate from system policy."""

from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import delete, select

from . import assistant_memory as memory
from .actions import Input
from .assistant_api import identity
from .assistant_runtime import ACTIVE, owned_conversation, owned_run
from .common import Problem, audit, expected, fields, idempotent
from .db import transaction
from .models import (
    AssistantContextSegment,
    AssistantMemory,
    AssistantMemorySettings,
    AssistantRun,
    User,
    now,
)

router = APIRouter(prefix="/api/v1/assistant")


def summary_target(db, actor):
    from .assistant_config import list_connections
    selected = memory.policy(db).summary_connection_id
    if not selected:
        return {"name": "当前对话模型", "available": True, "separate": False}
    row = next((item for item in list_connections(actor)["items"] if item["id"] == selected), None)
    return {"name": row["name"] if row else "管理员指定的整理模型（当前不可用）",
        "available": bool(row), "separate": True}


@router.get("/memories")
def get_memories(request: Request):
    return memory.list_memories(identity(request))


@router.post("/memories")
def add_memory(request: Request, data: memory.MemoryInput):
    return memory.save(identity(request, True), data, request.headers.get("idempotency-key"))


@router.put("/memories/{memory_id}")
def update_memory(request: Request, memory_id: UUID, data: memory.MemoryInput):
    return memory.save(identity(request, True), data, request.headers.get("idempotency-key"), str(memory_id))


@router.post("/memories/batch")
def batch_memories(request: Request, data: memory.MemoryBatch):
    return memory.batch(identity(request, True), data, request.headers.get("idempotency-key"))


@router.put("/memory-settings")
def memory_settings(request: Request, data: memory.PreferenceInput):
    return memory.change_preferences(identity(request, True), data, request.headers.get("idempotency-key"))


@router.get("/memory-settings")
def get_memory_settings(request: Request):
    actor = identity(request)
    with transaction() as db:
        return {**fields(memory.preferences(db, actor.user_id), "enabled", "suggestions", "version", "epoch"),
            "allowed": memory.policy(db).memory_allowed, "summary_target": summary_target(db, actor)}


class ClearInput(Input):
    confirm: bool
    expected_epoch: int


@router.post("/memories/clear")
def clear_memories(request: Request, data: ClearInput):
    actor = identity(request, True)
    if not data.confirm:
        raise Problem("confirmation_required", "请先确认清空全部记忆", 422)
    with transaction() as db:
        db.get(User, actor.user_id, with_for_update=True)
        def execute():
            pref = memory.preferences(db, actor.user_id)
            if pref.epoch != data.expected_epoch:
                raise Problem("version_conflict", "记忆已变化，请刷新后确认", 409)
            count = 0
            for row in db.scalars(select(AssistantMemory).where(AssistantMemory.owner_id == actor.user_id, AssistantMemory.state.in_(["active", "pending"]))):
                row.envelope, row.dependencies, row.byte_size, row.state = {}, {}, 0, "deleted"
                row.version += 1
                row.updated_at = now()
                if row.source_run_id:
                    run = db.get(AssistantRun, row.source_run_id)
                    if run:
                        run.context_info = {**run.context_info, "candidate_id": None}
                count += 1
            memory.invalidate(db, actor.user_id)
            audit(db, actor, "assistant.memories_cleared", actor.user_id, count=count)
            return {"count": count}

        return idempotent(db, actor, "assistant.memories_clear", data.model_dump(), request.headers.get("idempotency-key"), execute)


@router.get("/runs/{run_id}/memories")
def used_memories(request: Request, run_id: UUID):
    actor = identity(request)
    with transaction() as db:
        run = owned_run(db, actor, str(run_id))
        items = []
        for ref in (run.context_info or {}).get("memories", []):
            row = db.get(AssistantMemory, ref["id"])
            if row and row.owner_id == actor.user_id and row.version == ref["version"] and memory.valid_memory(db, row):
                items.append(memory.public_memory(db, row))
            else:
                items.append({**ref, "content": "此版本已修改、删除或失效，不再提供内容。", "available": False})
        return {"items": items}


@router.get("/conversations/{conversation_id}/context")
def get_context(request: Request, conversation_id: UUID):
    actor = identity(request)
    with transaction() as db:
        conv = owned_conversation(db, actor, str(conversation_id))
        row = memory.context_row(db, actor.user_id, conv.id)
        valid = row.memory_epoch == memory.preferences(db, actor.user_id).epoch and memory.documents_valid(db, actor.user_id, row.dependencies)
        summary = memory.unseal(actor.user_id, "context", conv.id, row.checkpoint, None) if valid else None
        return {"version": row.version, "summary": summary, "covered_turns": len(row.covered_ids) if valid else 0,
            "source_ids": row.covered_ids if valid else [], "valid": valid,
            "summary_target": summary_target(db, actor), "compaction_allowed": memory.policy(db).compaction_allowed,
            "pins": memory.unseal(actor.user_id, "pins", conv.id, row.pins, ""),
            "updated_at": row.updated_at.isoformat()}


class ContextInput(Input):
    pins: str = Field(default="", max_length=2000)
    rebuild: bool = False
    expected_version: int


@router.put("/conversations/{conversation_id}/context")
def save_context(request: Request, conversation_id: UUID, data: ContextInput):
    actor = identity(request, True)
    with transaction() as db:
        db.get(User, actor.user_id, with_for_update=True)
        conv = owned_conversation(db, actor, str(conversation_id))

        def execute():
            if db.scalar(select(AssistantRun.id).where(AssistantRun.conversation_id == conv.id, AssistantRun.state.in_(ACTIVE)).limit(1)):
                raise Problem("assistant_busy", "请先停止执行或完成审批，再更改对话重点", 409)
            row = memory.context_row(db, actor.user_id, conv.id)
            expected(row, data.expected_version)
            if len(data.pins.encode()) > 4000:
                raise Problem("pins_budget", "对话重点最多 4000 字节，请保留最重要的约定", 422)
            row.pins = memory.seal(actor.user_id, "pins", conv.id, data.pins)
            if data.rebuild:
                row.checkpoint, row.covered_ids, row.dependencies = {}, [], {}
                db.execute(delete(AssistantContextSegment).where(AssistantContextSegment.conversation_id == conv.id))
            row.version, row.updated_at = row.version + 1, now()
            audit(db, actor, "assistant.context_updated", conv.id, version=row.version, rebuild=data.rebuild)
            return {"version": row.version}

        return idempotent(db, actor, "assistant.context_save", {"conversation": conv.id, **data.model_dump()}, request.headers.get("idempotency-key"), execute)


class PolicyInput(Input):
    memory_allowed: bool
    compaction_allowed: bool
    summary_connection_id: UUID | None = None
    expected_version: int


@router.get("/memory-policy")
def get_policy(request: Request):
    identity(request, admin=True)
    with transaction() as db:
        return fields(memory.policy(db), "memory_allowed", "compaction_allowed", "summary_connection_id", "version")


@router.put("/memory-policy")
def save_policy(request: Request, data: PolicyInput):
    actor = identity(request, True, True)
    if data.summary_connection_id:
        from .assistant_config import get_connection
        if get_connection(str(data.summary_connection_id))["kind"] != "model":
            raise Problem("invalid_model", "请选择已启用的模型连接", 422)
    with transaction() as db:
        def execute():
            row = memory.policy(db)
            db.refresh(row, with_for_update=True)
            expected(row, data.expected_version)
            if row.memory_allowed and not data.memory_allowed:
                owners = list(db.scalars(select(AssistantMemorySettings.owner_id).order_by(AssistantMemorySettings.owner_id)))
                for owner in owners:
                    db.get(User, owner, with_for_update=True)
                    memory.invalidate(db, owner)
            row.memory_allowed, row.compaction_allowed = data.memory_allowed, data.compaction_allowed
            row.summary_connection_id = str(data.summary_connection_id) if data.summary_connection_id else None
            row.version += 1
            audit(db, actor, "assistant.memory_policy", "global", version=row.version)
            return fields(row, "memory_allowed", "compaction_allowed", "summary_connection_id", "version")

        return idempotent(db, actor, "assistant.memory_policy", data.model_dump(mode="json"), request.headers.get("idempotency-key"), execute)
