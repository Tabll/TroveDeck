"""Admission limits and content-free operational reporting for the shared assistant."""

from datetime import timedelta

from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from .actions import Input
from .assistant_config import admin_only
from .common import Problem, audit, expected, fields, idempotent
from .db import transaction
from .models import AssistantRun, AssistantServicePolicy, AssistantToolCall, AssistantUsage, TokenCharge, now

POLICY_FIELDS = ("max_running", "max_queued", "user_requests_per_minute", "queue_timeout_seconds", "version")


class PolicyInput(Input):
    max_running: int = Field(ge=1, le=16)
    max_queued: int = Field(ge=1, le=200)
    user_requests_per_minute: int = Field(ge=1, le=120)
    queue_timeout_seconds: int = Field(ge=15, le=600)
    expected_version: int


def policy(db, *, lock=False):
    if db.get(AssistantServicePolicy, "global") is None:
        db.execute(insert(AssistantServicePolicy).values(id="global", max_running=2, max_queued=20,
            user_requests_per_minute=12, queue_timeout_seconds=180, version=1).on_conflict_do_nothing())
    return db.scalar(select(AssistantServicePolicy).where(AssistantServicePolicy.id == "global")
        .with_for_update() if lock else select(AssistantServicePolicy).where(AssistantServicePolicy.id == "global"))


def admit(db, owner_id, config):
    recent = db.scalar(select(func.count()).select_from(AssistantRun).where(AssistantRun.owner_id == owner_id,
        AssistantRun.created_at >= now() - timedelta(minutes=1)))
    if recent >= config.user_requests_per_minute:
        raise Problem("assistant_rate_limit", "请求过于频繁，请稍后再试", 429, retry_after=60)
    queued = db.scalar(select(func.count()).select_from(AssistantRun).where(AssistantRun.state == "queued"))
    if queued >= config.max_queued:
        raise Problem("assistant_queue_full", "助手等待队列已满，请稍后再试；尚未调用模型或扣费", 429, retry_after=10)


def save_policy(actor, data, key):
    admin_only(actor)
    with transaction() as db:
        def execute():
            row = policy(db, lock=True)
            expected(row, data.expected_version)
            for name in POLICY_FIELDS[:-1]:
                setattr(row, name, getattr(data, name))
            row.version += 1
            audit(db, actor, "assistant.runtime_policy", row.id, version=row.version)
            return fields(row, *POLICY_FIELDS)
        return idempotent(db, actor, "assistant.runtime_policy", data.model_dump(), key, execute)


def overview(actor, days=7, connection_id=None):
    admin_only(actor)
    since = now() - timedelta(days=days)
    run_filters = [AssistantRun.created_at >= since]
    usage_filters = [AssistantUsage.created_at >= since]
    if connection_id:
        run_filters.append(AssistantRun.connection_id == connection_id)
        usage_filters.append(AssistantUsage.connection_id == connection_id)
    with transaction(repeatable_read=True) as db:
        cfg = fields(policy(db), *POLICY_FIELDS)
        states = dict(db.execute(select(AssistantRun.state, func.count()).where(*run_filters).group_by(AssistantRun.state)).all())
        current = dict(db.execute(select(AssistantRun.state, func.count()).where(AssistantRun.state.in_(
            ["queued", "running", "awaiting_approval"])).group_by(AssistantRun.state)).all())
        seconds = func.extract("epoch", AssistantRun.first_event_at - AssistantRun.started_at)
        queue_seconds = func.extract("epoch", AssistantRun.started_at - AssistantRun.created_at)
        duration = func.extract("epoch", AssistantRun.finished_at - AssistantRun.created_at)
        latency = db.execute(select(func.percentile_cont(.5).within_group(seconds),
            func.percentile_cont(.95).within_group(seconds), func.avg(queue_seconds), func.avg(duration),
            func.count(AssistantRun.first_event_at)).where(*run_filters)).one()
        models = db.execute(select(AssistantUsage.connection_id, AssistantUsage.model, AssistantUsage.purpose,
            func.count(), func.sum(AssistantUsage.input_tokens), func.sum(AssistantUsage.output_tokens),
            func.sum(AssistantUsage.cache_read_tokens), func.sum(AssistantUsage.cache_write_tokens),
            func.sum(AssistantUsage.reasoning_tokens), func.sum(AssistantUsage.total_tokens),
            func.count().filter(AssistantUsage.complete.is_(False)),
            func.count().filter(AssistantUsage.total_tokens.is_(None)))
            .where(*usage_filters).group_by(AssistantUsage.connection_id, AssistantUsage.model, AssistantUsage.purpose)).all()
        tool_states = dict(db.execute(select(AssistantToolCall.state, func.count()).join(
            AssistantRun, AssistantToolCall.run_id == AssistantRun.id).where(*run_filters).group_by(AssistantToolCall.state)).all())
        errors = dict(db.execute(select(AssistantRun.error_code, func.count()).where(*run_filters,
            AssistantRun.error_code.is_not(None)).group_by(AssistantRun.error_code)).all())
        day = func.date_trunc("day", AssistantRun.created_at)
        daily = db.execute(select(day, func.count(), func.count().filter(AssistantRun.state == "completed"),
            func.count().filter(AssistantRun.state == "failed")).where(*run_filters).group_by(day).order_by(day)).all()
        # No prompts, attachments, argument/results, memory text or connection secrets are selected.
        unresolved = db.execute(select(func.count(), func.coalesce(func.sum(TokenCharge.charged_tokens), 0)).where(
            TokenCharge.state == "unknown", TokenCharge.source.like("assistant%"))).one()
        return {"generated_at": now().isoformat(), "since": since.isoformat(), "days": days, "policy": cfg,
            "states": states, "current": current, "tools": tool_states, "errors": errors,
            "latency": {"first_event_p50_seconds": latency[0], "first_event_p95_seconds": latency[1],
                "queue_average_seconds": latency[2], "duration_average_seconds": latency[3], "samples": latency[4]},
            "models": [dict(zip(("connection_id", "model", "purpose", "calls", "input_tokens", "output_tokens",
                "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "total_tokens", "incomplete", "unknown"), row, strict=True)) for row in models],
            "daily": [{"date": row[0].isoformat(), "total": row[1], "completed": row[2], "failed": row[3]} for row in daily],
            "unresolved": {"calls": unresolved[0], "held_tokens": int(unresolved[1])}}
