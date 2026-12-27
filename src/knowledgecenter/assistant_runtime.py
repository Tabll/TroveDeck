"""Durable, user-initiated assistant runs. Streams replay events, never side effects."""

import asyncio
import copy
import json
import threading
import time
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import timedelta

from sqlalchemy import event as sa_event
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import assistant_config as catalog
from . import assistant_images as images
from . import assistant_mcp as remote
from . import assistant_providers as providers
from . import error_reporting
from .actions import invoke
from .assistant_lists import list_request, list_text, list_tool, prefetch_tool
from .assistant_network import ModelSession
from .assistant_routing import LOAD_TOOLS, MAX_TOOLS, load_definitions, tools_for_run
from .assistant_tools import (
    MODULES,
    bounded_result,
    delegated_actor,
    fingerprint,
    internal_tools,
    permitted_names,
    preview_targets,
    validate_arguments,
)
from .common import Problem, audit, fields
from .db import transaction
from .models import (
    AssistantConversation,
    AssistantEvent,
    AssistantRun,
    AssistantToolCall,
    AssistantUsage,
    User,
    WebSession,
    now,
    uid,
)

ACTIVE = {"queued", "running", "awaiting_approval"}
TERMINAL = {"completed", "failed", "canceled", "interrupted"}
METRICS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "uncached_input_tokens",
    "reasoning_tokens",
    "total_tokens",
)
tasks = {}
relaunch = set()
stopping = False
DELTA_FLUSH_SECONDS = 0.12
DELTA_FLUSH_CHARS = 128
_subscriber_lock = threading.Lock()
_subscribers: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}


def notify(run_id: str):
    with _subscriber_lock:
        targets = list(_subscribers.get(run_id, ()))
    for loop, wake in targets:
        if not loop.is_closed():
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(wake.set)


@contextmanager
def subscribe(run_id: str):
    entry = (asyncio.get_running_loop(), asyncio.Event())
    with _subscriber_lock:
        _subscribers.setdefault(run_id, set()).add(entry)
    try:
        yield entry[1]
    finally:
        with _subscriber_lock:
            group = _subscribers.get(run_id)
            if group is not None:
                group.discard(entry)
                if not group:
                    _subscribers.pop(run_id, None)


@sa_event.listens_for(Session, "after_commit")
def _notify_committed(session):
    run_ids = session.info.pop("kc_notify_runs", None)
    if run_ids:
        for run_id in run_ids:
            notify(run_id)


@sa_event.listens_for(Session, "after_rollback")
def _clear_uncommitted(session):
    session.info.pop("kc_notify_runs", None)


def owned_conversation(db, actor, conversation_id, lock=False):
    query = select(AssistantConversation).where(
        AssistantConversation.id == conversation_id,
        AssistantConversation.owner_id == actor.user_id,
        AssistantConversation.deleted_at.is_(None),
    )
    row = db.scalar(query.with_for_update() if lock else query)
    if not row:
        raise Problem("not_found", "对话不存在", 404)
    return row


def owned_run(db, actor, run_id, lock=False):
    query = select(AssistantRun).where(AssistantRun.id == run_id, AssistantRun.owner_id == actor.user_id)
    row = db.scalar(query.with_for_update() if lock else query)
    if not row:
        raise Problem("not_found", "执行不存在", 404)
    owned_conversation(db, actor, row.conversation_id)
    return row


def checked_run(db, run_id, *, lock=True):
    row = db.get(AssistantRun, run_id)
    if row and lock:
        db.get(User, row.owner_id, with_for_update=True)
        db.refresh(row, with_for_update=True)
    if not row or row.state not in ACTIVE or row.cancel_requested:
        raise Problem("run_stopped", "执行已停止", 409)
    from .membership import active_account
    active_account(db, row.owner_id)
    session = db.get(WebSession, row.session_hash)
    if not session or session.user_id != row.owner_id or session.expires_at <= now():
        raise Problem("session_expired", "登录会话已过期，助手已停止，请重新登录后发起请求", 401)
    if now() - row.created_at > timedelta(hours=24):
        raise Problem("run_expired", "此次执行已过期，请重新发起", 409)
    return row


def public_run(row):
    from sqlalchemy.orm import object_session

    from .assistant_sources import for_run
    result = fields(
        row,
        "id",
        "conversation_id",
        "connection_id",
        "prompt",
        "images",
        "model",
        "reasoning",
        "modules",
        "source_scope",
        "external_ids",
        "state",
        "blocks",
        "event_seq",
        "round_count",
        "error",
        "created_at",
        "finished_at",
        "context_info",
        "capability_report",
        "queued_at",
        "started_at",
        "first_event_at",
        "error_code",
    )
    db = object_session(row)
    result["sources"] = for_run(db, row) if db else []
    from .assistant_artifacts import metadata
    from .models import AssistantArtifact
    result["artifacts"] = [metadata(item) for item in db.scalars(select(AssistantArtifact).where(AssistantArtifact.run_id == row.id).order_by(AssistantArtifact.created_at))] if db else []
    return result


def public_tool(row):
    return fields(
        row,
        "id",
        "name",
        "source",
        "arguments",
        "fingerprint",
        "preview",
        "state",
        "result",
        "approval_expires_at",
        "decided_at",
    )


def public_usage(row):
    return fields(
        row,
        "id",
        "run_id",
        "connection_id",
        "model",
        "protocol",
        "round",
        "purpose",
        "reservation",
        "provider_request_id",
        *METRICS,
        "raw_usage",
        "complete",
        "created_at",
        "finished_at",
    )


def _apply_event(db, run, blocks, kind, payload):
    if run.event_seq >= 20000 and kind not in {"status", "tool", "usage"}:
        raise Problem("event_limit", "本次输出已达上限，请缩小请求范围", 409)
    if kind == "delta":
        if run.first_event_at is None:
            run.first_event_at = now()
        key = payload["key"]
        block = next((b for b in blocks if b.get("key") == key), None)
        if block is None:
            block = {"key": key, "kind": payload["type"], "text": ""}
            blocks.append(block)
        block["text"] += payload.get("delta", "")
        if payload.get("name"):
            block["name"] = payload["name"]
        if sum(len(b.get("text", "")) for b in blocks) > 1000000:
            raise Problem("event_limit", "本次输出已达上限，请缩小请求范围", 409)
    elif kind == "tool":
        key = payload["preview"].get("stream_key", payload["id"])
        block = {"kind": "tool", "key": key, **payload}
        index = next((i for i, b in enumerate(blocks) if b.get("key") == key), None)
        if index is None:
            blocks.append(block)
        else:
            blocks[index] = block
    run.event_seq += 1
    run.heartbeat_at = now()
    db.add(AssistantEvent(run_id=run.id, seq=run.event_seq, kind=kind, payload=payload))
    db.info.setdefault("kc_notify_runs", set()).add(run.id)


def emit(db, run, kind, payload):
    blocks = copy.deepcopy(run.blocks)
    _apply_event(db, run, blocks, kind, payload)
    run.blocks = blocks


def _coalesce_delta(pending, item):
    if pending:
        last = pending[-1]
        if (
            last["key"] == item["key"]
            and last["type"] == item["type"]
            and (not item.get("name") or not last.get("name") or last["name"] == item["name"])
        ):
            last["delta"] = last.get("delta", "") + item.get("delta", "")
            if item.get("name") and not last.get("name"):
                last["name"] = item["name"]
            return
    pending.append(dict(item))


def emit_batch(run_id, items):
    if not items:
        return
    with transaction() as db:
        run = checked_run(db, run_id)
        from .assistant_context import assert_fresh
        assert_fresh(db, run)
        blocks = copy.deepcopy(run.blocks)
        for item in items:
            _apply_event(db, run, blocks, "delta", item)
        run.blocks = blocks


def event(run_id, kind, payload):
    with transaction() as db:
        run = checked_run(db, run_id)
        from .assistant_context import assert_fresh
        assert_fresh(db, run)
        emit(db, run, kind, payload)


def start_run(actor, session_hash, data, key, *, probe=False, new_conversation=False):
    if not key or len(key) > 128:
        raise Problem("idempotency_required", "请提供此次请求的幂等键", 422)
    if probe:
        catalog.admin_only(actor)
    payload_hash = fingerprint(data.model_dump(mode="json"))
    with transaction() as db:
        from .assistant_operations import admit, policy
        config = policy(db, lock=True)
        db.get(User, actor.user_id, with_for_update=True)
        old = db.scalar(
            select(AssistantRun).where(
                AssistantRun.owner_id == actor.user_id, AssistantRun.request_key == key
            )
        )
        if old:
            owned_conversation(db, actor, old.conversation_id)
            if old.request_hash != payload_hash:
                raise Problem("idempotency_conflict", "相同请求标识不能用于其他内容", 409)
            return public_run(old)
        admit(db, actor.user_id, config)
        if new_conversation:
            if db.get(AssistantConversation, data.conversation_id):
                raise Problem("idempotency_conflict", "对话已存在，请核对此次请求", 409)
            conversation = AssistantConversation(id=data.conversation_id, owner_id=actor.user_id, title="段落助手")
            db.add(conversation)
            db.flush()
            audit(db, actor, "assistant.conversation_created", conversation.id)
        else:
            conversation = owned_conversation(db, actor, data.conversation_id, lock=True)
        if conversation.archived:
            raise Problem("conversation_archived", "请先恢复此对话", 409)
        if db.scalar(
            select(AssistantRun.id)
            .where(AssistantRun.owner_id == actor.user_id, AssistantRun.state.in_(ACTIVE))
            .limit(1)
        ):
            raise Problem("assistant_busy", "请先处理审批或停止当前执行，再发送新消息", 409)
        if set(data.modules) - MODULES:
            raise Problem("invalid_scope", "不支持的工具范围", 422)
        from .assistant_scope import restricted, validate
        source_scope = validate(db, actor.user_id, data.source_scope.model_dump(mode="json"))
        if source_scope.get("block_ids"):
            from .assistant_sources import reference_actor
            from .document_blocks import authorized, read_current
            reader = reference_actor(actor.user_id, source_scope)
            doc = authorized(db, reader, source_scope["document_ids"][0])
            _, parsed, _ = read_current(db, reader, doc)
            eligible = {b.id for b in parsed.blocks if b.editable or source_scope.get("ask_only")}
            if not set(source_scope["block_ids"]) <= eligible:
                raise Problem("block_not_found", "段落已移除或不支持本次修改，请重新选择", 409)
        if restricted(source_scope) and (data.external_ids or "web" in data.modules):
            raise Problem("source_scope_external", "指定资料模式不联网或调用外部 MCP，请关闭外部工具后发送", 422)
        if data.memory_libraries:
            from .models import Library
            requested = {str(value) for value in data.memory_libraries}
            allowed_libraries = set(db.scalars(select(Library.id).where(Library.owner_id == actor.user_id, Library.id.in_(requested))))
            if requested != allowed_libraries:
                raise Problem("not_found", "所选记忆范围不存在", 404)
        from .membership import check_model
        check_model(db, actor.user_id, data.connection_id)
        connection = catalog.get_connection(data.connection_id, allow_disabled=probe, owner_id=actor.user_id,
            version=data.expected_connection_version)
        if connection["kind"] != "model":
            raise Problem("invalid_model", "请选择模型连接", 422)
        image_ids = [str(value) for value in data.image_ids]
        if image_ids and not connection["config"].get("supports_images", False):
            raise Problem("model_no_images", "当前模型未开启图片支持，请选择支持图片的模型", 422)
        effort = data.reasoning or connection["config"]["default_reasoning"]
        if effort not in connection["config"]["reasoning_options"]:
            raise Problem("invalid_reasoning", "该模型未启用这个思考级别", 422)
        if probe and (not actor.admin or data.modules or data.external_ids):
            raise Problem("forbidden", "连接测试只允许管理员执行且不调用业务工具", 403)
        for connection_id in data.external_ids:
            if catalog.get_connection(connection_id, owner_id=actor.user_id)["kind"] != "mcp":
                raise Problem("invalid_connection", "外部工具连接无效", 422)
        web_connection = None
        if "web" in data.modules:
            from .assistant_web import current_connection
            selected_web = current_connection(actor.user_id)
            web_connection = {"id": selected_web["id"], "version": selected_web["version"]}
        row = AssistantRun(
            id=uid(),
            owner_id=actor.user_id,
            conversation_id=conversation.id,
            request_key=key,
            request_hash=payload_hash,
            prompt=data.prompt,
            connection_id=connection["id"],
            connection_version=connection["version"],
            model={
                "name": connection["name"],
                "model": connection["config"]["model"],
                "protocol": connection["protocol"],
                "probe": probe,
                "capability_checks": data.capability_checks,
                "supports_images": connection["config"].get("supports_images", False),
                "web_connection": web_connection,
            },
            reasoning=effort,
            modules=data.modules,
            source_scope=source_scope,
            external_ids=data.external_ids,
            session_hash=session_hash,
            state="queued",
            context=[{"role": "user", "content": data.prompt, "image_ids": image_ids}],
            blocks=[],
            event_seq=0,
            generation=1,
            round_count=0,
            context_info={"use_memory": data.use_memory, "memory_libraries": [str(v) for v in data.memory_libraries],
                "force_compact": data.force_compact},
            capability_report={"checks": {name: {"state": "queued"} for name in data.capability_checks}} if data.capability_checks else {},
        )
        if not db.scalar(
            select(AssistantRun.id).where(AssistantRun.conversation_id == conversation.id).limit(1)
        ):
            conversation.title = data.prompt[:60] or "图片对话"
        conversation.updated_at = now()
        conversation.version += 1
        db.add(row)
        db.flush()
        row.images = images.claim_images(db, actor.user_id, image_ids, row.id)
        emit(db, row, "status", {"state": "queued"})
        audit(db, actor, "assistant.run_created", row.id, connection_id=connection["id"])
        return public_run(row)


def snapshot(run_id):
    with transaction() as db:
        run = checked_run(db, run_id, lock=False)
        return run


def claim_run(run_id):
    with transaction() as db:
        from .assistant_operations import policy
        config = policy(db, lock=True)
        run = checked_run(db, run_id)
        if run.state != "queued":
            return False
        if (now() - run.queued_at).total_seconds() > config.queue_timeout_seconds:
            raise Problem("assistant_queue_timeout", "等待超时，请稍后再试；未自动重发模型请求", 429)
        running = db.scalar(select(func.count()).select_from(AssistantRun).where(AssistantRun.state == "running"))
        places = config.max_running - running
        if places <= 0:
            return None
        first = list(db.scalars(select(AssistantRun.id).where(AssistantRun.state == "queued")
            .order_by(AssistantRun.queued_at, AssistantRun.id).limit(places)))
        if run.id not in first:
            return None
        run.state = "running"
        run.started_at = run.started_at or now()
        emit(db, run, "status", {"state": run.state})
        return True


@asynccontextmanager
async def execution_slot(run_id):
    while (claimed := await asyncio.to_thread(claim_run, run_id)) is None:
        await asyncio.sleep(.3)
    yield claimed


def interrupt_calls(db, run, *, canceled, unknown):
    """Keep uncertain external effects distinct from discarded read-only search results."""
    for call in db.scalars(select(AssistantToolCall).where(AssistantToolCall.run_id == run.id)):
        if call.state == "executing" and call.source == "internal" and call.name == "kb_search":
            reason = "检索已停止，已发出的请求仍按实际用量计量。"
            complete_call(db, run, call, {"canceled": True, "reason": reason}, "canceled")
        elif call.state == "executing":
            complete_call(db, run, call, {"error": unknown}, "unknown")
        elif call.state in {"proposed", "pending", "approved"}:
            complete_call(db, run, call, {"canceled": True, "reason": canceled}, "canceled")


def finish_run(run_id, state, message=None, error_code=None):
    with transaction() as db:
        run = db.get(AssistantRun, run_id, with_for_update=True)
        if not run or run.state in TERMINAL:
            return
        from .web_metering import fence as fence_web
        fence_web(db, run_id)
        interrupt_calls(
            db, run,
            canceled="本次执行已停止，未执行此工具。",
            unknown="结果未知，可能已经生效；请在外部系统核对，不要自动重试。",
        )
        run.state, run.error, run.finished_at = state, message, now()
        run.error_code = error_code
        if run.capability_report:
            run.capability_report = {**run.capability_report, "checks": {
                key: {"state": "skipped", "reason": "run_ended"} if value.get("state") in {"queued", "running"} else value
                for key, value in run.capability_report.get("checks", {}).items()}}
            emit(db, run, "capability", run.capability_report)
        if run.context_info.get("state") == "compacting":
            run.context_info = {**run.context_info, "state": "failed"}
            emit(db, run, "context", run.context_info)
        run.generation += 1
        emit(
            db, run, "status", {"state": state, "error": message, "finished_at": run.finished_at.isoformat()}
        )


def model_history(run_id, prepared=None):
    if prepared is None:
        from .assistant_context import prepare_snapshot
        run = snapshot(run_id)
        prepared = prepare_snapshot(run_id, catalog.get_connection(run.connection_id), tools_for_run(run))
        if prepared.get("compact"):
            raise Problem("compaction_required", "需要先整理上下文", 409)
    with transaction() as db:
        run = checked_run(db, run_id)
        from .assistant_context import assert_fresh
        assert_fresh(db, run)
        history = prepared["history"]
        run.round_count += 1
        if run.round_count > 8:
            raise Problem("step_limit", "已达到本次 8 轮模型调用上限，请核对结果后继续提问", 409)
        usage = AssistantUsage(
            id=uid(),
            run_id=run.id,
            owner_id=run.owner_id,
            connection_id=run.connection_id,
            model=run.model["model"],
            protocol=run.model["protocol"],
            round=run.round_count,
        )
        db.add(usage)
        db.flush()
        return history, run.round_count, usage.id, prepared["timezone"]


def closed_context(history):
    result, accepted = [], set()
    tool_ids = {m["tool_call_id"] for m in history if m["role"] == "tool"}
    for message in history:
        calls = message.get("tool_calls", [])
        if calls and not all(c["id"] in tool_ids for c in calls):
            # Preserve known effects without replaying malformed/orphan tool messages.
            partial = [
                m["content"]
                for m in history
                if m["role"] == "tool" and m["tool_call_id"] in {c["id"] for c in calls}
            ]
            result.append(
                {
                    "role": "assistant",
                    "content": (
                        message.get("content", "")
                        + "\n此前执行已中断，不要自动重试；已知工具结果："
                        + json.dumps(partial, ensure_ascii=False)
                    ),
                }
            )
            continue
        if message["role"] == "tool" and message["tool_call_id"] not in accepted:
            continue
        accepted.update(c["id"] for c in calls)
        result.append(message)
    return result


def save_usage(usage_id, accumulator, complete):
    with transaction() as db:
        usage = db.get(AssistantUsage, usage_id)
        if not usage:
            return
        for name, value in providers.normalize_usage(accumulator.protocol, accumulator.raw_usage).items():
            setattr(usage, name, value)
        usage.provider_request_id = (accumulator.response_id or "")[:200] or None
        usage.complete = complete and usage.input_tokens is not None and usage.output_tokens is not None
        usage.finished_at = now()
        from .membership import account
        account(db, usage.owner_id, lock=True)
        run = db.get(AssistantRun, usage.run_id, with_for_update=True)
        from .metering import settle
        settle(db, "assistant:" + usage_id, providers.normalize_usage(accumulator.protocol, accumulator.raw_usage), complete=usage.complete)
        if db.get(AssistantConversation, run.conversation_id).deleted_at is None:
            emit(db, run, "usage", public_usage(usage))


def save_response(run_id, message, tools, round_number):
    by_name = {t["name"]: t for t in tools}
    with transaction() as db:
        run = checked_run(db, run_id)
        from .assistant_context import assert_fresh
        assert_fresh(db, run)
        if round_number == 0:
            # A service-planned read has no provider round or token reservation.
            from .membership import check_model
            check_model(db, run.owner_id, run.connection_id)
            if run.round_count or len(run.context) != 1 or run.context_info.get("prefetched_list"):
                raise Problem("context_changed", "执行已发生变化，未重复查询列表", 409)
            if (
                len(tools) != 1 or tools[0]["source"] != "internal" or tools[0]["approval"]
                or tools[0]["name"] != list_tool(run.prompt)
                or len(message["tool_calls"]) != 1 or message["tool_calls"][0]["arguments"] != "{}"
            ):
                raise Problem("tool_forbidden", "预读只允许本次请求对应的单个列表", 403)
            run.context_info = {**run.context_info, "prefetched_list": tools[0]["name"]}
        run.context = [*run.context, message]
        from .assistant_sources import for_run
        sources = for_run(db, run)
        if sources:
            emit(db, run, "sources", {"items": sources})
        ordinal = db.scalar(
            select(func.coalesce(func.max(AssistantToolCall.ordinal), 0)).where(
                AssistantToolCall.run_id == run.id
            )
        )
        used = set(
            db.scalars(select(AssistantToolCall.provider_id).where(AssistantToolCall.run_id == run.id))
        )
        for index, value in enumerate(message["tool_calls"]):
            tool = by_name.get(value["name"])
            if value["id"] in used:
                raise Problem("provider_tool_invalid", "模型工具标识重复，未执行", 502)
            used.add(value["id"])
            if not tool:
                if value["name"] in permitted_names(run.modules, run.source_scope):
                    raise Problem(
                        "tool_forbidden", "本轮未加载模型请求的工具，未执行。请在问题中写明要使用的模块后重试。", 403,
                    )
                raise Problem("tool_forbidden", "模型请求了本轮未授权的工具，未执行。请检查工具范围。", 403)
            arguments = json.loads(value["arguments"])
            loading = tool["source"] == "internal" and tool["name"] == LOAD_TOOLS
            if loading:
                result = load_definitions(run, tool, arguments)
                preview = {"label": tool["label"], "targets": []}
            elif tool["source"] == "internal":
                arguments = validate_arguments(tool["name"], arguments)
                preview = preview_targets(db, run, tool["name"], arguments)
            elif tool.get("web"):
                from .assistant_web import validate
                arguments = validate(tool["name"], arguments)
                preview = {"label": tool["label"], "targets": [],
                    "risk": "将向系统配置的联网服务发送以下搜索词或网址。成功取得非空结果计 1 次，结果不明会保留预占。不要发送隐私或密钥。"}
            else:
                remote.validate_external(tool, arguments)
                preview = {
                    "label": tool["label"],
                    "targets": [],
                    "risk": "将把下面的参数发送给此外部 MCP，并可能修改外部数据。请核对内容和服务。",
                    "original_name": tool["original_name"],
                }
            preview["stream_key"] = f"{round_number}:tool:{value.get('index', index)}"
            preview["approval"] = tool["approval"]
            if round_number == 0:
                preview["planned_by"] = "service"
            call = AssistantToolCall(
                id=uid(),
                run_id=run.id,
                ordinal=ordinal + index + 1,
                provider_id=value["id"],
                name=tool["name"],
                source=tool["source"],
                connection_version=tool.get("connection_version"),
                schema_hash=tool["schema_hash"],
                arguments=arguments,
                preview=preview,
                fingerprint=fingerprint(
                    [tool["name"], arguments, tool["schema_hash"], tool.get("connection_version")]
                ),
                state="proposed",
            )
            db.add(call)
            if loading:
                # A definition request has no external effects. Only the next
                # model request sees more tools, never a sibling in this batch.
                complete_call(db, run, call, result)
            else:
                emit(db, run, "tool", public_tool(call))


def next_call(run_id):
    with transaction() as db:
        run = checked_run(db, run_id)
        call = db.scalar(
            select(AssistantToolCall)
            .where(
                AssistantToolCall.run_id == run.id,
                AssistantToolCall.state.in_(["proposed", "pending", "approved"]),
            )
            .order_by(AssistantToolCall.ordinal)
            .limit(1)
        )
        if call and call.preview["approval"] and call.state == "proposed":
            call.state, call.approval_expires_at = "pending", now() + timedelta(minutes=15)
            run.state = "awaiting_approval"
            emit(db, run, "tool", public_tool(call))
            emit(db, run, "status", {"state": run.state})
        return call


def complete_call(db, run, call, result, state="completed"):
    call.result, call.state = bounded_result(result), state
    run.context = [
        *[m for m in run.context if m.get("tool_call_id") != call.provider_id],
        {
            "role": "tool",
            "tool_call_id": call.provider_id,
            "content": json.dumps(call.result, ensure_ascii=False),
        },
    ]
    emit(db, run, "tool", public_tool(call))


def present_list(run_id, request, empty):
    """Finish only a single successful read. Keep its tool result and a replayable answer."""
    from .assistant_context import assert_fresh

    with transaction() as db:
        run = checked_run(db, run_id)
        call = db.scalar(select(AssistantToolCall).where(
            AssistantToolCall.run_id == run_id, AssistantToolCall.provider_id == request["id"]
        ))
        if (
            not call or call.name != request["name"] or call.source != "internal"
            or call.state != "completed" or call.arguments != {} or call.preview["approval"]
            or run.round_count != (0 if call.preview.get("planned_by") == "service" else 1)
            or len(run.context) != 3
            or run.context[-1].get("tool_call_id") != call.provider_id
        ):
            return False
        text = list_text(call.result, empty)
        if not text:
            return False
        assert_fresh(db, run)
        run.context = [*run.context, {"role": "assistant", "content": text, "tool_calls": []}]
        # All clients fold text in a group containing a tool into the activity
        # panel. Start an answer group without incrementing the billed round.
        key = f"{run.round_count + 1}:text"
        emit(db, run, "delta", {"key": key, "type": "text", "delta": text})
        return True


def decision(actor, session_hash, call_id, allow, expected_fingerprint):
    with transaction() as db:
        identity = db.get(AssistantToolCall, call_id)
        if not identity:
            raise Problem("not_found", "审批不存在", 404)
        db.get(User, actor.user_id, with_for_update=True)
        run = owned_run(db, actor, identity.run_id, lock=True)
        # identity was loaded before the run lock; a concurrent decision may have
        # committed while we waited. Refresh the identity map under the lock.
        call = db.get(AssistantToolCall, call_id, with_for_update=True, populate_existing=True)
        if call.fingerprint != expected_fingerprint:
            raise Problem("approval_changed", "审批内容已变化，请重新核对", 409)
        if call.state != "pending":
            if call.decided_by == actor.id and call.state in (
                {"approved", "executing", "completed"} if allow else {"denied"}
            ):
                return public_run(run)
            raise Problem("approval_expired", "此审批已处理或失效", 409)
        if run.state != "awaiting_approval" or run.cancel_requested:
            raise Problem("run_stopped", "执行已停止，审批无效", 409)
        # Fresh login can decide, but never refresh the approved arguments or versions.
        run.session_hash = session_hash
        checked_run(db, run.id)
        catalog.get_connection(
            run.connection_id, version=run.connection_version, allow_disabled=run.model.get("probe", False)
        )
        if call.source != "internal":
            catalog.get_connection(call.source, version=call.connection_version, owner_id=run.owner_id)
        expired = call.approval_expires_at <= now()
        call.decided_by, call.decided_at = actor.id, now()
        if allow and not expired:
            call.state = "approved"
            emit(db, run, "tool", public_tool(call))
        else:
            complete_call(
                db,
                run,
                call,
                {
                    "denied": True,
                    "reason": "审批已过期，未执行"
                    if expired
                    else "用户拒绝此操作，不要绕过或重复提出同一操作",
                },
                "expired" if expired else "denied",
            )
        run.state = "queued"
        run.queued_at = now()
        emit(db, run, "status", {"state": run.state})
        audit(
            db,
            actor,
            "assistant.tool_decided",
            call.id,
            allowed=allow and not expired,
            fingerprint=call.fingerprint,
        )
        return public_run(run)


def _record_internal(db, run, call, actor, result):
    from .assistant_sources import capture

    result = capture(db, run, call.name, result)
    complete_call(db, run, call, result)
    audit(
        db,
        actor,
        "assistant.tool_completed",
        call.id,
        tool=call.name,
        approval_id=call.id if call.preview["approval"] else None,
    )
    return call.name, result


def _execute_search(started, claimed):
    """Let embedding reserve and settle on independent connections without holding the account row."""
    from .assistant_context import assert_fresh

    def current(db, *, lock):
        run = checked_run(db, started.id, lock=lock)
        call = db.get(AssistantToolCall, claimed.id, with_for_update=lock)
        if (
            run.generation != started.generation
            or run.owner_id != started.owner_id
            or run.source_scope != started.source_scope
        ):
            raise Problem("context_changed", "执行或资料范围已变化，请重新提问", 409)
        if (
            not call
            or call.run_id != run.id
            or call.source != "internal"
            or call.name != "kb_search"
            or call.state != "executing"
            or call.fingerprint != claimed.fingerprint
            or fingerprint([call.name, call.arguments, call.schema_hash, call.connection_version])
            != claimed.fingerprint
        ):
            raise Problem("tool_changed", "检索请求已变化，请重新提问", 409)
        assert_fresh(db, run)
        return run, call, delegated_actor(db, run, call.name)

    with transaction() as db:
        run, call, actor = current(db, lock=False)
        result = invoke(db, actor, call.name, call.arguments)
        # Retain the storage, index and document-policy fences through source capture.
        # Stop, logout and invalidation can commit during I/O. Discard cached ORM rows
        # and recheck under the normal account -> run -> call locks before publishing.
        db.expire_all()
        run, call, actor = current(db, lock=True)
        return _record_internal(db, run, call, actor, result)


def internal_call(run_id, call_id):
    with transaction() as lookup:
        identity = lookup.get(AssistantToolCall, call_id)
        repeatable = identity is not None and identity.name == "finance_statistics"
    with transaction(repeatable_read=repeatable) as db:
        run = checked_run(db, run_id)
        call = db.get(AssistantToolCall, call_id, with_for_update=True)
        if not call or call.run_id != run.id or call.source != "internal":
            raise Problem("tool_forbidden", "工具调用与本次执行不匹配", 403)
        if call.state not in {"proposed", "approved"} or (
            call.preview["approval"] and call.state != "approved"
        ):
            raise Problem("approval_required", "操作尚未得到审批", 403)
        if call.state == "approved" and call.approval_expires_at <= now():
            complete_call(db, run, call, {"error": "审批已过期，未执行"}, "expired")
            return None
        actor = delegated_actor(db, run, call.name)
        if (
            fingerprint([call.name, call.arguments, call.schema_hash, call.connection_version])
            != call.fingerprint
        ):
            raise Problem("approval_changed", "审批内容不匹配，未执行", 409)
        tool = next(iter(internal_tools(run.modules, run.source_scope, names={call.name})), None)
        if not tool or tool["schema_hash"] != call.schema_hash:
            raise Problem("tool_changed", "工具定义已变化，请重新发起请求", 409)
        if call.name == "kb_search" and not tool["approval"]:
            # Commit a single claim before releasing the row locks for the read.
            call.state = "executing"
            emit(db, run, "tool", public_tool(call))
        elif call.name.startswith("secrets_"):
            # Metadata reads use the separate vault role; no assistant tool can read plaintext.
            with transaction(vault=True) as vault_db:
                result = invoke(vault_db, actor, call.name, call.arguments)
            return _record_internal(db, run, call, actor, result)
        else:
            result = invoke(db, actor, call.name, call.arguments, "assistant:" + call.id)
            return _record_internal(db, run, call, actor, result)
    return _execute_search(run, call)


def fail_call(run_id, call_id, error, state="failed"):
    with transaction() as db:
        run = db.get(AssistantRun, run_id, with_for_update=True)
        call = db.get(AssistantToolCall, call_id, with_for_update=True)
        if not run or run.state not in ACTIVE or not call or call.result is not None:
            return
        complete_call(db, run, call, {"error": error}, state)


def mark_external_executing(run_id, call_id):
    with transaction() as db:
        run = checked_run(db, run_id)
        call = db.get(AssistantToolCall, call_id, with_for_update=True)
        if call.state != "approved" or call.approval_expires_at <= now():
            raise Problem("approval_expired", "外部操作审批已过期", 409)
        if (
            fingerprint([call.name, call.arguments, call.schema_hash, call.connection_version])
            != call.fingerprint
        ):
            raise Problem("approval_changed", "审批内容不匹配", 409)
        call.state = "executing"
        emit(db, run, "tool", public_tool(call))


def finish_external(run_id, call_id, result):
    with transaction() as db:
        run = db.get(AssistantRun, run_id, with_for_update=True)
        call = db.get(AssistantToolCall, call_id, with_for_update=True)
        # Preserve a known result even if Stop arrived while the remote side was processing it.
        if call.state in {"executing", "unknown"}:
            complete_call(db, run, call, result)


def check_external_dispatch(run_id, call_id):
    """Discovery can take time; fence revoked credentials immediately before dispatch."""
    try:
        with transaction() as db:
            run = checked_run(db, run_id)
            call = db.get(AssistantToolCall, call_id)
            if not call or call.state != "executing" or call.approval_expires_at <= now():
                raise Problem("approval_expired", "审批已失效", 409)
            catalog.get_connection(call.source, owner_id=run.owner_id, version=call.connection_version)
    except Problem:
        raise Problem("external_not_dispatched", "授权或执行状态已变化，未调用外部工具", 409) from None


async def process_calls(run_id):
    while True:
        call = await asyncio.to_thread(next_call, run_id)
        if not call:
            return True
        if call.state == "pending":
            return False
        run = await asyncio.to_thread(snapshot, run_id)
        await asyncio.to_thread(
            catalog.get_connection,
            run.connection_id,
            version=run.connection_version,
            allow_disabled=run.model.get("probe", False),
        )
        if call.source == "internal":
            try:
                completed = await asyncio.to_thread(internal_call, run_id, call.id)
            except Problem as error:
                error_reporting.capture(error, "assistant", route="internal_tool")
                await asyncio.to_thread(fail_call, run_id, call.id, error.message)
                continue
            if completed and completed[0] in {"kb_purge_document", "kb_purge_documents"}:
                from .document_trash import process_purge

                documents = completed[1].get("items", [completed[1]])
                for item in documents:
                    await asyncio.to_thread(process_purge, item["id"])
        else:
            connection = await asyncio.to_thread(
                catalog.get_connection, call.source, version=call.connection_version, owner_id=run.owner_id
            )
            if connection["kind"] == "web":
                from .assistant_web import execute_call
                from .assistant_web import tools as web_tools
                tool = next((t for t in web_tools(connection) if t["name"] == call.name), None)
                if not tool or tool["schema_hash"] != call.schema_hash:
                    raise Problem("tool_changed", "联网工具已变化，未执行", 409)
                try:
                    await execute_call(run, call, connection)
                except Problem as error:
                    await asyncio.to_thread(fail_call, run_id, call.id, error.message,
                        "unknown" if error.code == "web_result_unknown" else "failed")
                    # No automatic paid retry, including a model loop following an unknown result.
                    raise
                continue
            tool = next((t for t in remote.external_tools(connection) if t["name"] == call.name), None)
            if not tool or tool["schema_hash"] != call.schema_hash:
                raise Problem("tool_changed", "外部工具授权已变化，未执行", 409)
            await asyncio.to_thread(mark_external_executing, run_id, call.id)
            try:

                async def progress(data):
                    await asyncio.to_thread(event, run_id, "tool_progress", {"id": call.id, **data})

                async def before_call():
                    await asyncio.to_thread(check_external_dispatch, run_id, call.id)

                connection["before_call"] = before_call
                result = await remote.call_external(connection, tool, call.arguments, progress)
                await asyncio.to_thread(finish_external, run_id, call.id, result)
            except Problem as error:
                if error.code in {"mcp_tool_changed", "external_not_dispatched"}:
                    await asyncio.to_thread(fail_call, run_id, call.id, error.message)
                else:
                    await asyncio.to_thread(
                        fail_call, run_id, call.id, "外部结果未知，请核对服务，不要自动重试", "unknown"
                    )
                    raise
            except Exception:
                await asyncio.to_thread(
                    fail_call, run_id, call.id, "外部结果未知，请核对服务，不要自动重试", "unknown"
                )
                raise Problem(
                    "external_unknown", "外部工具连接中断，结果可能已经生效；已停止且不会自动重试", 502
                ) from None


async def execute(run_id):
    try:
        async with execution_slot(run_id) as claimed:
            if not claimed:
                return
            async with asyncio.timeout(600), ModelSession() as session:
                initial = await asyncio.to_thread(snapshot, run_id)
                if initial.model.get("capability_checks"):
                    from .assistant_capabilities import execute_tests
                    await execute_tests(run_id)
                    await asyncio.to_thread(finish_run, run_id, "completed")
                    return
                if not await process_calls(run_id):
                    return
                while True:
                    run = await asyncio.to_thread(snapshot, run_id)
                    connection = await asyncio.to_thread(
                        catalog.get_connection,
                        run.connection_id,
                        version=run.connection_version,
                        allow_disabled=run.model.get("probe", False),
                    )
                    # After a prefetch, the complete call/result pair is already
                    # in history. Only request an answer, never a duplicate read.
                    tools = [] if run.context_info.get("prefetched_list") else tools_for_run(run)
                    if "web" in run.modules:
                        from .assistant_web import tools as web_tools
                        selected_web = run.model["web_connection"]
                        tools.extend(web_tools(await asyncio.to_thread(catalog.get_connection,
                            selected_web["id"], version=selected_web["version"], owner_id=run.owner_id)))
                    for connection_id in run.external_ids:
                        tools.extend(
                            remote.external_tools(
                                await asyncio.to_thread(catalog.get_connection, connection_id, owner_id=run.owner_id)
                            )
                        )
                    if len(tools) > MAX_TOOLS:
                        raise Problem("tool_limit", "所选工具超过 100 个，请缩小外部工具范围", 422)
                    from .assistant_context import prepare, suggest_memory
                    prepared = await prepare(run_id, connection, tools)
                    tools = prepared["tools"]
                    if run.context_info.get("force_compact"):
                        refreshed = await asyncio.to_thread(snapshot, run_id)
                        message = "上下文已整理，原始消息仍保留；你保存的对话重点会原样带入后续请求。" if refreshed.context_info.get("compacted") else "当前上下文无需整理，原始消息和对话重点仍保留。"
                        if refreshed.context_info.get("compaction_failed"):
                            message = "本次整理未完成，完整原始上下文仍在预算内，可以继续提问。"
                        await asyncio.to_thread(event, run_id, "delta", {"key": "0:text", "type": "text", "delta": message})
                        await asyncio.to_thread(finish_run, run_id, "completed")
                        return
                    if reader := prefetch_tool(run, prepared, tools):
                        request = {"name": reader["name"], "id": "call_" + uid().replace("-", ""), "arguments": "{}"}
                        message = {"role": "assistant", "content": "", "tool_calls": [request], "planned_by": "service"}
                        await asyncio.to_thread(save_response, run_id, message, [reader], 0)
                        if not await process_calls(run_id):
                            return
                        empty = list_request(run.prompt, reader["name"], standalone=True)
                        if empty and await asyncio.to_thread(present_list, run_id, request, empty):
                            break
                        # Rebuild and budget the real history, including the
                        # bounded result, before requesting a model answer.
                        continue
                    history, round_number, usage_id, _ = await asyncio.to_thread(model_history, run_id, prepared)
                    history = providers.timed_history(history, prepared["timestamps"])
                    accumulator = providers.ResponseAccumulator(
                        connection["protocol"], connection["id"], model=connection["config"]["model"]
                    )
                    from .metering import reserve_assistant
                    await asyncio.to_thread(reserve_assistant, run_id, usage_id, connection, history, tools, run.reasoning)
                    valid = False
                    pending, buffered_chars, last_flush = [], 0, 0.0
                    sent_first = sent_text = False
                    try:
                        async for kind, payload in providers.stream_model(
                            {**connection, "_model_session": session}, history, tools, run.reasoning, accumulator
                        ):
                            if kind == "tool_delta":
                                key, typ = f"{round_number}:tool:{payload['index']}", "tool_stream"
                            else:
                                key, typ = f"{round_number}:{kind}", kind
                            item = {"key": key, "type": typ, **payload}
                            _coalesce_delta(pending, item)
                            buffered_chars += len(item.get("delta", ""))
                            # Empty deltas and reasoning can precede the first
                            # visible text. Don't make that text wait for a batch.
                            first_text = not sent_text and typ == "text" and bool(item.get("delta", "").strip())
                            if (
                                not sent_first
                                or first_text
                                or buffered_chars >= DELTA_FLUSH_CHARS
                                or (time.monotonic() - last_flush) >= DELTA_FLUSH_SECONDS
                            ):
                                batch, pending, buffered_chars = pending, [], 0
                                await asyncio.to_thread(emit_batch, run_id, batch)
                                sent_first = True
                                sent_text |= first_text
                                last_flush = time.monotonic()
                        if pending:
                            batch, pending = pending, []
                            await asyncio.to_thread(emit_batch, run_id, batch)
                        message = accumulator.message()
                        valid = True
                    except Exception:
                        if pending:
                            with suppress(Exception):
                                await asyncio.to_thread(emit_batch, run_id, pending)
                        raise
                    finally:
                        await asyncio.shield(asyncio.to_thread(save_usage, usage_id, accumulator, valid))
                    await asyncio.to_thread(save_response, run_id, message, tools, round_number)
                    calls = message["tool_calls"]
                    if calls:
                        if not await process_calls(run_id):
                            return
                        if (
                            round_number != 1 or len(calls) != 1 or message["content"].strip()
                            or run.images or run.model.get("probe")
                        ):
                            continue
                        empty = list_request(run.prompt, calls[0]["name"], standalone=len(history) == 1)
                        if not empty or not await asyncio.to_thread(present_list, run_id, calls[0], empty):
                            continue
                    break
                await suggest_memory(run_id, connection)
                await asyncio.to_thread(finish_run, run_id, "completed")
    except asyncio.CancelledError:
        await asyncio.to_thread(
            finish_run, run_id, "canceled", "已停止；已开始的工具可能已经生效，请核对执行记录。"
        )
    except Problem as error:
        error_reporting.capture(error, "assistant")
        await asyncio.to_thread(finish_run, run_id, "failed", error.message, error.code)
    except TimeoutError as error:
        error_reporting.capture(error, "assistant")
        await asyncio.to_thread(finish_run, run_id, "failed", "执行超时，未自动重试；请核对已执行的工具。", "timeout")
    except Exception as error:
        error_reporting.capture(error, "assistant")
        await asyncio.to_thread(finish_run, run_id, "failed", "模型或工具响应异常，已保留过程，未自动重试。", "provider_or_tool_error")
    finally:
        from .metering import release_assistant_hold
        await asyncio.to_thread(release_assistant_hold, run_id)
        tasks.pop(run_id, None)


def launch(run_id):
    if stopping:
        return
    if run_id not in tasks:
        tasks[run_id] = asyncio.create_task(execute(run_id))
    elif run_id not in relaunch:
        relaunch.add(run_id)

        def again(_):
            relaunch.discard(run_id)
            launch(run_id)

        tasks[run_id].add_done_callback(again)


def fence_running():
    from .config import settings
    global stopping
    stopping = False
    with transaction() as db:
        from .speech_metering import fence as fence_speech
        from .web_metering import fence as fence_web
        fence_web(db)
        fence_speech(db, restored=settings().environment == "restore")
        ids = list(db.scalars(select(AssistantRun.id).where(AssistantRun.state.in_(ACTIVE))))
    for run_id in ids:
        finish_run(run_id, "interrupted", "服务重启，旧执行和审批已失效；请核对已发生的动作后重新提问。")


async def shutdown():
    global stopping
    stopping = True
    relaunch.clear()
    running = list(tasks.values())
    for task in running:
        task.cancel()
    if running:
        await asyncio.gather(*running, return_exceptions=True)


def stop(actor, run_id):
    with transaction() as db:
        run = owned_run(db, actor, run_id, lock=True)
        if run.state not in ACTIVE:
            return public_run(run)
        run.cancel_requested = True
        audit(db, actor, "assistant.run_stopped", run.id)
    finish_run(run_id, "canceled", "已停止；已开始的操作请核对执行记录，未批准的操作未执行。")
    with transaction() as db:
        return public_run(owned_run(db, actor, run_id))
