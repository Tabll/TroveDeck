"""Durable reservations before external model calls, exact reported settlement afterwards."""

import json
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select, text, update

from .common import Problem, expected
from .db import transaction
from .membership import active_account, admin_only, entitlement, event, token_totals
from .models import TokenCharge, now


def estimate(value):
    # Conservative provider-independent reservation, not a reported token count.
    # Base64 is intentionally included: unknown vision tokenizers cannot safely be discounted.
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 256


def reserve(db, owner_id, reference, source, model, amount):
    user = active_account(db, owner_id, lock=True)
    existing = db.scalar(select(TokenCharge).where(TokenCharge.reference == reference))
    if existing:
        raise Problem("model_request_already_started", "此模型请求已开始，不能自动重放；请核对调用记录", 409)
    ent = entitlement(db, user)
    limit = ent["limits"]["token_limit"]
    used = token_totals(db, owner_id, ent)["used"]
    if limit is not None and used + amount > limit:
        raise Problem("token_quota", f"本周期剩余 {max(0, limit - used):,} Token，本次需安全预占 {amount:,}；请减少上下文、降低输出上限或调整套餐", 409,
            remaining=max(0, limit - used), required=amount)
    row = TokenCharge(owner_id=owner_id, reference=reference, source=source, model=model[:200],
        reserved_tokens=amount, charged_tokens=amount, state="reserved", quota_period_id=ent.get("quota_period_id"))
    db.add(row)
    db.flush()
    return row.id


def settle(db, reference, usage, *, complete):
    row = db.scalar(select(TokenCharge).where(TokenCharge.reference == reference))
    if not row:
        return
    # Account first everywhere, so parallel assistant/embedding settlements cannot deadlock.
    from .membership import account
    account(db, row.owner_id, lock=True)
    db.refresh(row, with_for_update=True)
    if row.state in {"settled", "adjusted"}:
        return
    total = usage.get("total_tokens")
    valid = type(total) is int and 0 <= total < 2**63
    row.usage = usage
    row.state = "settled" if complete and valid else "unknown"
    row.charged_tokens = total if complete and valid else max(row.reserved_tokens, total if valid else 0)
    row.finished_at = now()
    row.version += 1


def reserve_assistant(run_id, usage_id, connection, history, tools, effort, *, headroom=0, purpose="answer"):
    from .assistant_budget import reservation_estimate
    from .assistant_runtime import checked_run
    from .membership import check_model
    estimate_data = reservation_estimate(connection, history, tools, effort)
    with transaction() as db:
        from .assistant_context import assert_fresh
        from .models import AssistantRun, AssistantUsage
        run = db.get(AssistantRun, run_id)
        active_account(db, run.owner_id, lock=True)
        run = checked_run(db, run_id)
        assert_fresh(db, run)
        check_model(db, run.owner_id, connection["id"])
        hold = db.scalar(select(TokenCharge).where(TokenCharge.reference == "assistant-hold:" + run_id))
        if purpose == "answer" and hold and hold.state == "reserved":
            hold.state, hold.charged_tokens, hold.finished_at = "settled", 0, now()
            db.flush()
        elif headroom and not hold:
            reserve(db, run.owner_id, "assistant-hold:" + run_id, "assistant_hold", connection["config"]["model"], headroom)
        elif headroom and hold and hold.state == "reserved" and headroom > hold.charged_tokens:
            ent = entitlement(db, active_account(db, run.owner_id))
            limit = ent["limits"]["token_limit"]
            extra = headroom - hold.charged_tokens
            used = token_totals(db, run.owner_id, ent)["used"]
            if limit is not None and used + extra > limit:
                raise Problem("token_quota", "剩余额度不足以同时整理上下文并保留回答额度，请减少输入或调整套餐", 409)
            hold.reserved_tokens = hold.charged_tokens = headroom
            db.flush()
        db.get(AssistantUsage, usage_id).reservation = estimate_data
        return reserve(db, run.owner_id, "assistant:" + usage_id, "assistant" if purpose == "answer" else "assistant_" + purpose,
            connection["config"]["model"], estimate_data["total_tokens"])


def release_assistant_hold(run_id):
    with transaction() as db:
        row = db.scalar(select(TokenCharge).where(TokenCharge.reference == "assistant-hold:" + run_id))
        if row and row.state == "reserved":
            active_account(db, row.owner_id, lock=True)
            row.state, row.charged_tokens, row.finished_at = "settled", 0, now()


def fence_reservations():
    with transaction() as db:
        db.execute(update(TokenCharge).where(TokenCharge.state == "reserved", TokenCharge.source == "assistant_hold").values(
            state="settled", charged_tokens=0, finished_at=now()))
        db.execute(update(TokenCharge).where(TokenCharge.state == "reserved").values(
            state="unknown", finished_at=now(), version=TokenCharge.version + 1))


def adjust(db, actor, charge_id, data):
    from .membership import account
    admin_only(actor)
    row = db.get(TokenCharge, charge_id)
    if not row:
        raise Problem("not_found", "调用记录不存在", 404)
    account(db, row.owner_id, lock=True)
    db.refresh(row, with_for_update=True)
    expected(row, data.expected_version)
    if row.state not in {"unknown", "reserved"} or (row.state == "reserved" and now() - row.created_at < timedelta(hours=1)):
        raise Problem("usage_not_adjustable", "仅可核对结果未知或超过一小时的预占记录", 409)
    previous = row.charged_tokens
    row.charged_tokens, row.state, row.finished_at = data.actual_tokens, "adjusted", now()
    row.version += 1
    event(db, actor, row.owner_id, "usage_reconciled", data.reason, charge_id=row.id,
        previous_tokens=previous, actual_tokens=data.actual_tokens)
    return row


async def cloud_call(owner_id, config, secret, items, purpose, *, reference=None, source="embedding"):
    """Separate transactions survive the enclosing worker/query rollback or process failure."""
    from .embedding_provider import cloud_embed
    reference = reference or "embedding:" + str(uuid4())
    with transaction() as db:
        # On contention a search can still use exact text. Bound only the pre-dispatch
        # wait, never the settlement of usage that the provider may already have billed.
        if source == "embedding" and purpose == "query":
            db.execute(text("SET LOCAL lock_timeout = '2s'"))
        reserve(db, owner_id, reference, source, config["model"], estimate({"items": items, "purpose": purpose,
            "model": config["model"], "task": config.get("query_task" if purpose == "query" else "document_task")}))
    usage, complete = {}, False
    try:
        result = await cloud_embed(config, secret, items, purpose)
        raw = result["usage"]
        input_tokens = raw.get("input_tokens", raw.get("prompt_tokens", raw.get("total_tokens")))
        output_tokens = raw.get("output_tokens", 0)
        computed = input_tokens + output_tokens if type(input_tokens) is int and type(output_tokens) is int else None
        total = raw.get("total_tokens", computed)
        usage = {"input_tokens": input_tokens, "output_tokens": output_tokens,
            "total_tokens": total, "raw_usage": raw}
        complete = type(total) is int and (computed is None or total >= computed)
        return result
    finally:
        with transaction() as db:
            settle(db, reference, usage, complete=complete)
