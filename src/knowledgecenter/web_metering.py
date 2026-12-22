"""Durable web request reservations, separate from model tokens and chat retention."""

from datetime import timedelta

from sqlalchemy import func, select, text

from .common import Problem, expected, fields
from .db import transaction
from .membership import account, active_account, admin_only, entitlement, event, usage_period
from .models import WebToolCharge, now, uid

LABELS = {"search": "网页搜索", "fetch": "网页抓取"}


def lock_budget(db):
    # Order: global budget -> account -> run -> charge. Never hold across HTTP.
    db.execute(text("SELECT pg_advisory_xact_lock(84170627)"))


def aggregate(db, *conditions):
    rows = db.execute(select(WebToolCharge.operation, WebToolCharge.state,
        func.count(), func.sum(WebToolCharge.charged_count)).where(*conditions)
        .group_by(WebToolCharge.operation, WebToolCharge.state)).all()
    result = {}
    for operation in LABELS:
        subset = [(state, count, charged) for op, state, count, charged in rows if op == operation]
        confirmed = sum(charged for state, _, charged in subset if state in {"settled", "adjusted"})
        held = sum(count for state, count, _ in subset if state in {"reserved", "unknown"})
        result[operation] = {"confirmed": confirmed, "held": held, "used": confirmed + held,
            "calls": sum(count for _, count, _ in subset),
            "unknown": sum(count for state, count, _ in subset if state == "unknown")}
    return result


def totals(db, owner_id, ent):
    return aggregate(db, WebToolCharge.owner_id == owner_id, WebToolCharge.purpose == "assistant",
        *usage_period(WebToolCharge, ent))


def daily_totals(db, at=None):
    start = (at or now()).replace(hour=0, minute=0, second=0, microsecond=0)
    return aggregate(db, WebToolCharge.created_at >= start, WebToolCharge.created_at < start + timedelta(days=1))


def check_budget(db, user, connection, operation, *, purpose="assistant", exclude=None):
    config = connection["config"]
    if operation not in LABELS or not config.get(operation + "_enabled", True):
        raise Problem("web_tool_disabled", "此联网功能已停用", 409)
    at = now()
    midnight = at.replace(hour=0, minute=0, second=0, microsecond=0)
    conditions = [WebToolCharge.id != exclude] if exclude else []
    daily = aggregate(db, *conditions, WebToolCharge.created_at >= midnight,
        WebToolCharge.created_at < midnight + timedelta(days=1))[operation]
    if daily["used"] + 1 > config.get("daily_" + operation + "_limit", 1000):
        raise Problem("web_daily_limit", LABELS[operation] + "今日全站额度已用完，请稍后再试", 429)
    if purpose == "assistant":
        ent = entitlement(db, user, at)
        limit = ent["limits"]["web_" + operation + "_limit"]
        usage = aggregate(db, *conditions, WebToolCharge.owner_id == user.id,
            WebToolCharge.purpose == "assistant", *usage_period(WebToolCharge, ent))[operation]
        if limit is not None and usage["used"] + 1 > limit:
            raise Problem("web_quota_exceeded", LABELS[operation] + "本周期次数不足，请查看会员用量或联系管理员", 403)


def reserve(db, owner_id, connection, operation, reference, *, run_id=None, purpose="assistant"):
    lock_budget(db)
    user = active_account(db, owner_id, lock=True)
    if db.scalar(select(WebToolCharge.id).where(WebToolCharge.reference == reference)):
        raise Problem("web_already_reserved", "此联网调用已有记录，不会重复发送，请核对记录", 409)
    check_budget(db, user, connection, operation, purpose=purpose)
    if run_id:
        count = db.scalar(select(func.count()).select_from(WebToolCharge).where(WebToolCharge.run_id == run_id))
        if count >= connection["config"].get("web_max_calls_per_run", 8):
            raise Problem("web_run_limit", "本次回答的联网调用已达上限，请核对已有结果", 409)
    row = WebToolCharge(id=uid(), owner_id=owner_id, reference=reference, run_id=run_id,
        connection_id=connection["id"], connection_version=connection["version"],
        operation=operation, purpose=purpose, state="reserved", charged_count=0, version=1,
        quota_period_id=entitlement(db, user).get("quota_period_id") if purpose == "assistant" else None)
    db.add(row)
    db.flush()
    return row.id


def settle(db, charge_id, count, *, status=None, result_count=None, error=None):
    identity = db.get(WebToolCharge, charge_id)
    if not identity:
        return
    account(db, identity.owner_id, lock=True)
    row = db.get(WebToolCharge, charge_id, with_for_update=True, populate_existing=True)
    if row.state in {"settled", "adjusted"}:
        return
    row.state = "unknown" if count is None else "settled"
    row.charged_count = count or 0
    row.http_status, row.result_count, row.error_code = status, result_count, error
    row.finished_at = now()
    row.version += 1


def settlement(charge_id, count, **details):
    with transaction() as db:
        settle(db, charge_id, count, **details)


def abort_before_dispatch(charge_id):
    with transaction() as db:
        identity = db.get(WebToolCharge, charge_id)
        if not identity:
            return
        account(db, identity.owner_id, lock=True)
        row = db.get(WebToolCharge, charge_id, with_for_update=True, populate_existing=True)
        if row.state != "reserved":
            return  # A replay cannot release or revise a prior request's unknown usage.
        settle(db, charge_id, None if row.dispatched_at else 0,
            error="result_unknown" if row.dispatched_at else "not_dispatched")


def fence(db, run_id=None):
    query = select(WebToolCharge).where(WebToolCharge.state == "reserved")
    if run_id:
        query = query.where(WebToolCharge.run_id == run_id)
    for row in db.scalars(query.with_for_update()):
        row.state = "unknown" if row.dispatched_at else "settled"
        row.error_code = "interrupted" if row.dispatched_at else "not_dispatched"
        row.finished_at = now()
        row.version += 1


def public_charge(row):
    return fields(row, "id", "owner_id", "run_id", "connection_id", "connection_version", "operation",
        "purpose", "state", "charged_count", "http_status", "result_count", "error_code", "dispatched_at",
        "version", "created_at", "finished_at")


def adjust(db, actor, charge_id, data):
    admin_only(actor)
    identity = db.get(WebToolCharge, charge_id)
    if not identity:
        raise Problem("not_found", "记录不存在", 404)
    account(db, identity.owner_id, lock=True)
    row = db.get(WebToolCharge, charge_id, with_for_update=True, populate_existing=True)
    expected(row, data.expected_version)
    if row.state not in {"unknown", "reserved"} or (row.state == "reserved" and row.created_at > now() - timedelta(hours=1)):
        raise Problem("web_charge_final", "只允许核对未知或超过一小时的预占记录", 409)
    row.state, row.charged_count = "adjusted", data.charged_count
    row.finished_at = now()
    row.version += 1
    event(db, actor, row.owner_id, "web_usage_adjusted", data.reason,
        charge_id=row.id, operation=row.operation, charged_count=row.charged_count)
    return public_charge(row)
