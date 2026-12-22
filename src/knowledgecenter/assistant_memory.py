"""Account-owned, encrypted memory. No plaintext in audit or idempotency records."""

import base64
import json
import re
import secrets
from datetime import datetime
from typing import Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from .actions import Input
from .common import Problem, audit, expected, fields, idempotent
from .db import transaction
from .models import (
    AssistantContext,
    AssistantContextSegment,
    AssistantMemory,
    AssistantMemorySettings,
    AssistantPolicy,
    AssistantRun,
    AssistantToolCall,
    Document,
    Library,
    User,
    Vault,
    now,
    uid,
)
from .vault import aad, unlock


def seal(owner, namespace, identity, value):
    with transaction(vault=True) as db:
        vault = db.scalar(select(Vault).where(Vault.owner_id == owner))
        if not vault:
            raise Problem("vault_not_initialized", "请先完成保险库初始化", 409)
        nonce = secrets.token_bytes(12)
        body = AESGCM(unlock(db, vault)).encrypt(nonce, json.dumps(value, ensure_ascii=False).encode(),
            aad("assistant_private", namespace, owner, identity, vault.key_id))
        return {"vault": vault.id, "key": vault.key_id,
            "nonce": base64.b64encode(nonce).decode(), "body": base64.b64encode(body).decode()}


def unseal(owner, namespace, identity, envelope, default=None):
    if not envelope:
        return default
    return unseal_many(owner, namespace, [(identity, envelope)])[identity]


def unseal_many(owner, namespace, items):
    """Decrypt multiple envelopes for one owner in a single vault transaction, caching DEKs per call."""
    if not items:
        return {}
    vault_ids = {env["vault"] for _, env in items if env}
    if not vault_ids:
        return {identity: None for identity, _ in items}
    with transaction(vault=True) as db:
        vaults = {
            row.id: row
            for row in db.scalars(select(Vault).where(Vault.owner_id == owner, Vault.id.in_(vault_ids)))
        }
        keys = {}
        results = {}
        for identity, envelope in items:
            if not envelope:
                results[identity] = None
                continue
            vault = vaults.get(envelope.get("vault"))
            if not vault:
                raise Problem("memory_key_unavailable", "记忆恢复密钥不可用", 503)
            cache_key = (vault.id, envelope.get("key"))
            if cache_key not in keys:
                keys[cache_key] = unlock(db, vault, envelope["key"])
            try:
                results[identity] = json.loads(
                    AESGCM(keys[cache_key]).decrypt(
                        base64.b64decode(envelope["nonce"]),
                        base64.b64decode(envelope["body"]),
                        aad("assistant_private", namespace, owner, identity, envelope["key"]),
                    )
                )
            except (InvalidTag, ValueError, KeyError):
                raise Problem("memory_integrity", "记忆认证失败，未返回内容", 503) from None
        return results


def preferences(db, owner):
    existing = db.get(AssistantMemorySettings, owner)
    if existing:
        return existing
    db.execute(insert(AssistantMemorySettings).values(owner_id=owner, enabled=False, suggestions=False,
        version=1, epoch=1).on_conflict_do_nothing(index_elements=[AssistantMemorySettings.owner_id]))
    return db.get(AssistantMemorySettings, owner)


def policy(db):
    existing = db.get(AssistantPolicy, "global")
    if existing:
        return existing
    db.execute(insert(AssistantPolicy).values(id="global", memory_allowed=True, compaction_allowed=True,
        version=1).on_conflict_do_nothing(index_elements=[AssistantPolicy.id]))
    return db.get(AssistantPolicy, "global")


def context_row(db, owner, conversation_id):
    existing = db.get(AssistantContext, conversation_id)
    if existing:
        if existing.owner_id != owner:
            raise Problem("not_found", "对话不存在", 404)
        return existing
    db.execute(insert(AssistantContext).values(conversation_id=conversation_id, owner_id=owner, version=1,
        pins={}, checkpoint={}, covered_ids=[], dependencies={}, memory_epoch=preferences(db, owner).epoch,
        updated_at=now()).on_conflict_do_nothing(index_elements=[AssistantContext.conversation_id]))
    row = db.get(AssistantContext, conversation_id)
    if row.owner_id != owner:
        raise Problem("not_found", "对话不存在", 404)
    return row


def document_dependencies(db, owner, run_ids):
    from .assistant_document_context import references
    values = list(db.scalars(select(AssistantToolCall.result).where(AssistantToolCall.run_id.in_(run_ids),
        AssistantToolCall.name.like("kb_%"), AssistantToolCall.result.is_not(None))))
    identities = set().union(*(references(value) for value in values)) if values else set()
    rows = list(db.scalars(select(Document).join(Library).where(Document.id.in_(identities), Library.owner_id == owner)))
    return {identity: next(({"lifecycle_version": row.lifecycle_version, "content_hash": row.content_hash} for row in rows if row.id == identity and row.search_enabled and not row.deleted_at), None)
        for identity in identities}


def documents_valid(db, owner, dependencies, *, preloaded=None):
    if not dependencies:
        return True
    if preloaded is not None:
        return all(preloaded.get(doc_id) == expected_meta for doc_id, expected_meta in dependencies.items())
    rows = list(db.scalars(select(Document).join(Library).where(Document.id.in_(dependencies),
        Library.owner_id == owner, Document.search_enabled.is_(True), Document.deleted_at.is_(None))))
    return len(rows) == len(dependencies) and all({"lifecycle_version": row.lifecycle_version, "content_hash": row.content_hash} == dependencies[row.id] for row in rows)


def _preload_dependencies(db, owner, rows):
    library_ids = {row.library_id for row in rows if row.library_id}
    owned_libraries = (
        set(db.scalars(select(Library.id).where(Library.owner_id == owner, Library.id.in_(library_ids))))
        if library_ids
        else set()
    )
    doc_ids = {doc_id for row in rows for doc_id in (row.dependencies or {})}
    doc_state = {}
    if doc_ids:
        for doc in db.scalars(
            select(Document)
            .join(Library)
            .where(
                Document.id.in_(doc_ids),
                Library.owner_id == owner,
                Document.search_enabled.is_(True),
                Document.deleted_at.is_(None),
            )
        ):
            doc_state[doc.id] = {"lifecycle_version": doc.lifecycle_version, "content_hash": doc.content_hash}
    return owned_libraries, doc_state


def valid_memory(db, row, *, owned_libraries=None, doc_state=None):
    scope_allowed = not row.library_id or (
        row.library_id in owned_libraries
        if owned_libraries is not None
        else bool(db.scalar(select(Library.id).where(Library.id == row.library_id, Library.owner_id == row.owner_id)))
    )
    return (
        row.state == "active"
        and scope_allowed
        and (not row.expires_at or row.expires_at > now())
        and documents_valid(db, row.owner_id, row.dependencies, preloaded=doc_state)
    )


def owned(db, owner, identity):
    row = db.scalar(select(AssistantMemory).where(AssistantMemory.id == identity, AssistantMemory.owner_id == owner,
        AssistantMemory.state.in_(["active", "pending"])))
    if not row:
        raise Problem("not_found", "记忆不存在", 404)
    return row


def public_memory(db, row, *, content=None, available=None, docs_ok=None):
    result = fields(row, "id", "state", "category", "library_id", "source_run_id", "source_conversation_id",
        "version", "expires_at", "created_at", "updated_at")
    result["available"] = valid_memory(db, row) if available is None else available
    ok = documents_valid(db, row.owner_id, row.dependencies) if docs_ok is None else docs_ok
    # Withdrawn document evidence is never exposed via a derived memory either.
    if not ok:
        result["content"] = "来源资料已变化或不可访问，请重新确认此记忆。"
    elif content is not None:
        result["content"] = content
    else:
        result["content"] = unseal(row.owner_id, "memory", row.id, row.envelope, "")
    return result


def totals(db, owner):
    rows = list(db.scalars(select(AssistantMemory).where(AssistantMemory.owner_id == owner,
        AssistantMemory.state.in_(["active", "pending"]))))
    return {"count": len(rows), "bytes": sum(row.byte_size for row in rows)}


def limits(db, owner):
    from .membership import active_account, entitlement
    ent = entitlement(db, active_account(db, owner))["limits"]
    return {"count": ent.get("memory_limit", 200), "bytes": ent.get("memory_bytes", 256000)}


def invalidate(db, owner):
    """Fence late model writes and discard derived summaries; retain raw chat records."""
    from .assistant_runtime import ACTIVE, complete_call, emit
    pref = preferences(db, owner)
    pref.epoch += 1
    for ctx in db.scalars(select(AssistantContext).where(AssistantContext.owner_id == owner)):
        ctx.checkpoint, ctx.covered_ids, ctx.dependencies = {}, [], {}
        ctx.memory_epoch, ctx.version = pref.epoch, ctx.version + 1
    db.execute(delete(AssistantContextSegment).where(AssistantContextSegment.owner_id == owner))
    for run in db.scalars(select(AssistantRun).where(AssistantRun.owner_id == owner, AssistantRun.state.in_(ACTIVE)).with_for_update()):
        for call in db.scalars(select(AssistantToolCall).where(AssistantToolCall.run_id == run.id)):
            if call.state == "executing":
                complete_call(db, run, call, {"error": "上下文已变化；此前操作结果未知，请核对后再决定，不能自动重试。"}, "unknown")
            elif call.state in {"proposed", "pending", "approved"}:
                complete_call(db, run, call, {"canceled": True, "reason": "记忆变化，旧审批已撤销"}, "canceled")
        run.cancel_requested, run.state, run.finished_at = True, "interrupted", now()
        run.generation += 1
        run.error = "记忆设置或内容已变化，此次执行已停止；已发送的模型请求可能仍计费。"
        emit(db, run, "status", {"state": run.state, "error": run.error, "finished_at": run.finished_at.isoformat()})


class MemoryInput(Input):
    content: str = Field(min_length=1, max_length=4000)
    category: Literal["preference", "convention", "background"] = "preference"
    library_id: UUID | None = None
    source_run_id: UUID | None = None
    expires_at: datetime | None = None
    expected_version: int | None = None

    @model_validator(mode="after")
    def safe_content(self):
        self.content = self.content.strip()
        if not self.content:
            raise ValueError("请填写记忆内容")
        if self.expires_at and (self.expires_at.tzinfo is None or self.expires_at <= now()):
            raise ValueError("有效期需为带时区的未来时间")
        if re.search(r"-----BEGIN .*PRIVATE KEY|\bsk-[A-Za-z0-9_-]{16,}|(?:密码|password|api[_ -]?key|恢复密钥)\s*[:：=]\s*\S+", self.content, re.I):
            raise ValueError("请勿将密码、API Key 或恢复材料保存为记忆")
        return self


class MemoryTarget(Input):
    id: UUID
    expected_version: int


class MemoryBatch(Input):
    items: list[MemoryTarget] = Field(min_length=1, max_length=200)
    operation: Literal["delete", "approve", "reject"] = "delete"
    confirm: bool = False


class PreferenceInput(Input):
    enabled: bool
    suggestions: bool = False
    expected_version: int


def list_memories(actor):
    with transaction() as db:
        pref = preferences(db, actor.user_id)
        rows = list(db.scalars(select(AssistantMemory).where(AssistantMemory.owner_id == actor.user_id,
            AssistantMemory.state.in_(["active", "pending"])).order_by(AssistantMemory.updated_at.desc())))
        owned_libraries, doc_state = _preload_dependencies(db, actor.user_id, rows)
        valid_docs = {row.id: documents_valid(db, actor.user_id, row.dependencies, preloaded=doc_state) for row in rows}
        decrypted = unseal_many(
            actor.user_id,
            "memory",
            [(row.id, row.envelope) for row in rows if valid_docs[row.id] and row.envelope],
        )
        items = [
            public_memory(
                db,
                row,
                content=decrypted.get(row.id, ""),
                available=valid_memory(db, row, owned_libraries=owned_libraries, doc_state=doc_state),
                docs_ok=valid_docs[row.id],
            )
            for row in rows
        ]
        return {"settings": fields(pref, "enabled", "suggestions", "version", "epoch"), "allowed": policy(db).memory_allowed,
            "items": items, "usage": totals(db, actor.user_id), "limits": limits(db, actor.user_id)}


def save(actor, data, key, identity=None):
    with transaction() as db:
        db.get(User, actor.user_id, with_for_update=True)

        def execute():
            if data.library_id and not db.scalar(select(Library.id).where(Library.id == str(data.library_id), Library.owner_id == actor.user_id)):
                raise Problem("not_found", "资料库不存在", 404)
            row = owned(db, actor.user_id, identity) if identity else AssistantMemory(id=uid(), owner_id=actor.user_id,
                version=0, state="active", dependencies={})
            if identity:
                expected(row, data.expected_version)
            if data.source_run_id and not identity:
                from .assistant_runtime import owned_run
                source = owned_run(db, actor, str(data.source_run_id))
                if db.scalar(select(AssistantMemory.id).where(AssistantMemory.owner_id == actor.user_id, AssistantMemory.source_run_id == source.id)):
                    raise Problem("memory_source_used", "此消息已处理过记忆；如需重新保存，请从记忆管理中手动创建", 409)
                row.source_run_id, row.source_conversation_id = source.id, source.conversation_id
                ids = list(db.scalars(select(AssistantRun.id).where(AssistantRun.conversation_id == source.conversation_id, AssistantRun.created_at <= source.created_at)))
                row.dependencies = document_dependencies(db, actor.user_id, ids)
            if not documents_valid(db, actor.user_id, row.dependencies):
                raise Problem("memory_source_changed", "来源资料已变化，请重新核对内容后手动创建", 409)
            usage, cap = totals(db, actor.user_id), limits(db, actor.user_id)
            size = len(data.content.encode())
            if usage["count"] + (0 if identity else 1) > cap["count"] or usage["bytes"] - (row.byte_size or 0) + size > cap["bytes"]:
                raise Problem("memory_quota", "记忆容量已满，请整理旧记忆或调整套餐", 409)
            row.version += 1
            row.category, row.library_id, row.expires_at = data.category, str(data.library_id) if data.library_id else None, data.expires_at
            row.envelope, row.byte_size = seal(actor.user_id, "memory", row.id, data.content), size
            row.updated_at = now()
            db.add(row)
            if row.state == "active":
                invalidate(db, actor.user_id)
            audit(db, actor, "assistant.memory_saved", row.id, version=row.version, state=row.state)
            db.flush()
            return {"id": row.id, "version": row.version}

        return idempotent(db, actor, "assistant.memory_save", {"id": identity, **data.model_dump(mode="json")}, key, execute)


def change_preferences(actor, data, key):
    with transaction() as db:
        db.get(User, actor.user_id, with_for_update=True)

        def execute():
            row = preferences(db, actor.user_id)
            expected(row, data.expected_version)
            if data.enabled and not policy(db).memory_allowed:
                raise Problem("memory_disabled", "管理员已暂停长期记忆", 409)
            row.enabled, row.suggestions = data.enabled, data.suggestions
            row.version += 1
            invalidate(db, actor.user_id)
            audit(db, actor, "assistant.memory_settings", actor.user_id, enabled=row.enabled, suggestions=row.suggestions)
            return fields(row, "enabled", "suggestions", "version")

        return idempotent(db, actor, "assistant.memory_settings", data.model_dump(), key, execute)


def batch(actor, data, key):
    if not data.confirm:
        raise Problem("confirmation_required", "请先确认此操作", 422)
    with transaction() as db:
        db.get(User, actor.user_id, with_for_update=True)

        def execute():
            if len({str(item.id) for item in data.items}) != len(data.items):
                raise Problem("invalid_input", "不能重复选择记忆", 422)
            rows = [owned(db, actor.user_id, str(item.id)) for item in data.items]
            for row, target in zip(rows, data.items, strict=True):
                expected(row, target.expected_version)
                if data.operation in {"approve", "reject"} and row.state != "pending":
                    raise Problem("memory_not_pending", "此候选已处理，请刷新", 409)
                if data.operation == "approve" and not documents_valid(db, actor.user_id, row.dependencies):
                    raise Problem("memory_source_changed", "来源资料已变化，不能保存候选", 409)
            for row in rows:
                row.state = {"delete": "deleted", "approve": "active", "reject": "rejected"}[data.operation]
                if data.operation != "approve":
                    row.envelope, row.byte_size, row.dependencies = {}, 0, {}
                row.version += 1
                row.updated_at = now()
                if row.source_run_id:
                    run = db.get(AssistantRun, row.source_run_id)
                    if run:
                        run.context_info = {**run.context_info, "candidate_id": None}
                audit(db, actor, "assistant.memory_" + data.operation, row.id, version=row.version)
            invalidate(db, actor.user_id)
            return {"count": len(rows)}

        return idempotent(db, actor, "assistant.memories_batch", data.model_dump(mode="json"), key, execute)


def query_terms(text):
    """Overlapping Chinese 2-grams plus alphanumeric tokens to avoid parity-shift misses."""
    lower = text.lower()
    terms = set(re.findall(r"[a-z0-9_]{2,}", lower))
    for run in re.findall(r"[\u4e00-\u9fff]+", lower):
        if len(run) == 1:
            terms.add(run)
        else:
            terms.update(run[i : i + 2] for i in range(len(run) - 1))
    return terms


def retrieve(db, owner, prompt, library_ids, use_memory):
    from .assistant_context import estimate
    pref = preferences(db, owner)
    if not use_memory or not pref.enabled or not policy(db).memory_allowed:
        return []
    words = query_terms(prompt)
    rows = list(
        db.scalars(
            select(AssistantMemory).where(
                AssistantMemory.owner_id == owner, AssistantMemory.state == "active"
            )
        )
    )
    if not rows:
        return []
    owned_libraries, doc_state = _preload_dependencies(db, owner, rows)
    eligible = [
        row
        for row in rows
        if (not row.library_id or row.library_id in library_ids)
        and valid_memory(db, row, owned_libraries=owned_libraries, doc_state=doc_state)
    ]
    if not eligible:
        return []
    decrypted = unseal_many(owner, "memory", [(row.id, row.envelope) for row in eligible if row.envelope])
    candidates = []
    for row in eligible:
        content = decrypted.get(row.id) or ""
        lower_content = content.lower()
        score = sum(word in lower_content for word in words) + (2 if row.category in {"preference", "convention"} else 0)
        if score or row.library_id:
            candidates.append((score, row.updated_at, {"id": row.id, "version": row.version, "content": content}))
    selected = []
    for _, _, item in sorted(candidates, key=lambda value: (value[0], value[1]), reverse=True):
        # Keep whole memories; never truncate a constraint halfway through.
        if estimate([*selected, item]) <= 1500 and len(selected) < 20:
            selected.append(item)
    return selected
