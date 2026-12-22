"""Owner-scoped conversation lifecycle with atomic batches and durable deletion fences."""

from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator
from sqlalchemy import delete, select, update

from .actions import Input
from .assistant_runtime import ACTIVE
from .common import Problem, audit, expected, idempotent
from .db import transaction
from .models import (
    AssistantConversation,
    AssistantEvent,
    AssistantImage,
    AssistantRun,
    AssistantToolCall,
    User,
    now,
)

MAX_BATCH = 100


class ConversationTarget(Input):
    id: UUID
    expected_version: int = Field(ge=1)


class ConversationBatch(Input):
    operation: Literal["archive", "restore", "delete"]
    items: list[ConversationTarget] = Field(min_length=1, max_length=MAX_BATCH)
    confirm_delete: bool = False
    keep_confirmed_memories: bool = False

    @field_validator("items")
    @classmethod
    def unique(cls, items):
        if len({item.id for item in items}) != len(items):
            raise ValueError("不能重复选择对话")
        return items

    @model_validator(mode="after")
    def confirmed(self):
        if self.operation == "delete" and not self.confirm_delete:
            raise ValueError("请先确认彻底删除所选对话")
        return self


def change_conversations(actor, data, key):
    actor.human()
    with transaction() as db:
        # Same owner lock as run creation and image claims; a new run cannot start
        # between the active-state check and this batch committing.
        db.get(User, actor.user_id, with_for_update=True)

        def execute():
            targets = {str(item.id): item.expected_version for item in data.items}
            rows = list(
                db.scalars(
                    select(AssistantConversation)
                    .where(
                        AssistantConversation.owner_id == actor.user_id,
                        AssistantConversation.id.in_(targets),
                        AssistantConversation.deleted_at.is_(None),
                    )
                    .order_by(AssistantConversation.id)
                    .with_for_update()
                )
            )
            if len(rows) != len(targets):
                raise Problem("not_found", "部分对话不存在，请刷新列表后重试", 404)
            for row in rows:
                expected(row, targets[row.id])
            if db.scalar(
                select(AssistantRun.id)
                .where(AssistantRun.conversation_id.in_(targets), AssistantRun.state.in_(ACTIVE))
                .limit(1)
            ):
                raise Problem("assistant_busy", "所选对话仍在执行或等待审批，请先停止或完成审批", 409)
            if data.operation == "delete":
                if any(not row.archived for row in rows):
                    raise Problem("conversation_not_archived", "只能彻底删除已归档的对话", 409)
                run_ids = select(AssistantRun.id).where(AssistantRun.conversation_id.in_(targets))
                # Fence late provider accounting before clearing child records.
                # Otherwise it could append a usage event after the DELETE scan
                # while the run update waits for that writer to finish.
                list(db.scalars(run_ids.order_by(AssistantRun.id).with_for_update()))
                from .assistant_memory import invalidate
                from .models import AssistantContext, AssistantContextSegment, AssistantMemory
                for memory in db.scalars(select(AssistantMemory).where(AssistantMemory.owner_id == actor.user_id,
                        AssistantMemory.source_conversation_id.in_(targets))):
                    if data.keep_confirmed_memories and memory.state == "active":
                        memory.source_conversation_id, memory.source_run_id = None, None
                    else:
                        memory.envelope, memory.dependencies, memory.byte_size, memory.state = {}, {}, 0, "deleted"
                    memory.version += 1
                invalidate(db, actor.user_id)
                db.execute(delete(AssistantContextSegment).where(AssistantContextSegment.conversation_id.in_(targets)))
                db.execute(delete(AssistantContext).where(AssistantContext.conversation_id.in_(targets)))
                from .models import AssistantArtifact, AssistantSource
                # Saved drafts/todos stand alone. Retain only their source references, no chat body.
                adopted_sources = set()
                for artifact in db.scalars(select(AssistantArtifact).where(AssistantArtifact.run_id.in_(run_ids))):
                    if artifact.state == "adopted":
                        adopted_sources.update(artifact.source_ids)
                    artifact.payload, artifact.byte_size, artifact.title = {}, 0, "已删除对话的成果"
                    if artifact.state == "proposed":
                        artifact.state = "expired"
                    artifact.version += 1
                db.execute(delete(AssistantSource).where(AssistantSource.run_id.in_(run_ids), AssistantSource.id.not_in(adopted_sources)))
                for model in (AssistantImage, AssistantEvent, AssistantToolCall):
                    db.execute(delete(model).where(model.run_id.in_(run_ids)))
                # Retain only execution identity and accounting. Keeping the old
                # request key prevents an uncertain send retry from replaying it.
                db.execute(
                    update(AssistantRun)
                    .where(AssistantRun.conversation_id.in_(targets))
                    .values(
                        prompt="",
                        images=[],
                        context=[],
                        context_info={},
                        source_scope={},
                        blocks=[],
                        error=None,
                        request_hash="",
                        session_hash="",
                        cancel_requested=True,
                        generation=AssistantRun.generation + 1,
                    )
                )
            changed_at = now()
            for row in rows:
                row.archived = data.operation != "restore"
                if data.operation == "delete":
                    row.title, row.deleted_at = "已删除对话", changed_at
                row.version += 1
                row.updated_at = changed_at
                audit(db, actor, "assistant.conversation_" + data.operation, row.id)
            # No title or message content in persisted idempotency results.
            return {
                "operation": data.operation,
                "count": len(rows),
                "items": [{"id": row.id, "version": row.version} for row in rows],
            }

        return idempotent(
            db, actor, "assistant.conversations_" + data.operation, data.model_dump(mode="json"), key, execute
        )
