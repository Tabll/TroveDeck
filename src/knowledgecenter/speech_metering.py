"""Private, short-lived transcripts and durable audio-duration accounting."""

from datetime import timedelta

from sqlalchemy import func, select, text, update

from .common import Problem, expected, fields
from .db import transaction
from .membership import account, active_account, admin_only, entitlement, event, usage_period
from .models import SpeechCharge, now

META = ("id", "owner_id", "connection_id", "connection_version", "purpose", "state",
    "byte_size", "duration_ms", "reserved_seconds", "charged_seconds", "provider_duration_ms",
    "provider_request_id", "http_status", "error_code", "dispatched_at", "version", "created_at", "finished_at")


def lock_budget(db):
    # Global budget -> account -> request. No transaction spans provider HTTP.
    db.execute(text("SELECT pg_advisory_xact_lock(84170629)"))


def aggregate(db, *conditions):
    rows = db.execute(select(SpeechCharge.state, func.count(), func.sum(SpeechCharge.charged_seconds),
        func.sum(SpeechCharge.reserved_seconds)).where(*conditions).group_by(SpeechCharge.state)).all()
    confirmed = sum(charged for state, _, charged, _ in rows if state in {"settled", "adjusted"})
    held = sum(reserved for state, _, _, reserved in rows if state in {"reserved", "unknown"})
    return {"confirmed": confirmed, "held": held, "used": confirmed + held,
        "calls": sum(count for _, count, _, _ in rows),
        "unknown": sum(count for state, count, _, _ in rows if state == "unknown")}


def totals(db, owner_id, ent):
    return aggregate(db, SpeechCharge.owner_id == owner_id, SpeechCharge.purpose == "assistant",
        *usage_period(SpeechCharge, ent))


def daily_totals(db, at=None):
    start = (at or now()).replace(hour=0, minute=0, second=0, microsecond=0)
    return aggregate(db, SpeechCharge.created_at >= start, SpeechCharge.created_at < start + timedelta(days=1))


def check_budget(db, user, connection, seconds, *, purpose, exclude=None):
    cfg, at = connection["config"], now()
    conditions = [SpeechCharge.id != exclude] if exclude else []
    start = at.replace(hour=0, minute=0, second=0, microsecond=0)
    usage = aggregate(db, *conditions, SpeechCharge.created_at >= start, SpeechCharge.created_at < start + timedelta(days=1))
    if usage["used"] + seconds > cfg.get("asr_daily_seconds", 3600):
        raise Problem("speech_daily_limit", "今日全站语音识别额度不足", 429)
    pending = select(func.count()).select_from(SpeechCharge).where(*conditions, SpeechCharge.state == "reserved")
    if db.scalar(pending) >= cfg.get("asr_max_concurrent", 2):
        raise Problem("speech_busy", "语音识别服务正在处理其他请求，请稍后再试", 429)
    if db.scalar(pending.where(SpeechCharge.owner_id == user.id)):
        raise Problem("speech_pending", "你还有一条正在处理的识别，请先查看结果", 409)
    if purpose == "assistant":
        ent = entitlement(db, user, at)
        usage = aggregate(db, *conditions, SpeechCharge.owner_id == user.id, SpeechCharge.purpose == "assistant",
            *usage_period(SpeechCharge, ent))
        limit = ent["limits"]["asr_seconds_limit"]
        if limit is not None and usage["used"] + seconds > limit:
            raise Problem("speech_quota_exceeded", "本周期语音识别时长不足，请查看会员用量或联系管理员", 403)


def reserve(db, actor, connection, request_id, source_hash, size, duration_ms, *, purpose="assistant"):
    lock_budget(db)
    user = active_account(db, actor.user_id, lock=True)
    old = db.get(SpeechCharge, request_id, with_for_update=True)
    if old:
        if old.owner_id != user.id:
            raise Problem("not_found", "识别记录不存在", 404)
        if (old.connection_id, old.connection_version, old.source_hash, old.purpose) != (
            connection["id"], connection["version"], source_hash, purpose):
            raise Problem("idempotency_conflict", "同一识别标识不能用于不同的音频或配置", 409)
        return old, False
    seconds = (duration_ms + 999) // 1000
    check_budget(db, user, connection, seconds, purpose=purpose)
    row = SpeechCharge(id=request_id, owner_id=user.id, connection_id=connection["id"],
        connection_version=connection["version"], source_hash=source_hash, byte_size=size,
        duration_ms=duration_ms, reserved_seconds=seconds, charged_seconds=0, purpose=purpose, state="reserved", version=1,
        quota_period_id=entitlement(db, user).get("quota_period_id") if purpose == "assistant" else None)
    db.add(row)
    db.flush()
    return row, True


def public_charge(row, *, result=False):
    value = fields(row, *META)
    if result:
        available = bool(row.result_expires_at and row.result_expires_at > now() and row.result_text is not None)
        value.update(result_available=available, text=row.result_text if available else None,
            result_expires_at=row.result_expires_at.isoformat() if available else None)
    return value


def settle(request_id, seconds, *, text_value=None, status=None, error=None, provider_ms=None, provider_id=None, abort=False):
    with transaction() as db:
        identity = db.get(SpeechCharge, request_id)
        if not identity:
            return
        account(db, identity.owner_id, lock=True)
        row = db.get(SpeechCharge, request_id, with_for_update=True, populate_existing=True)
        if row.state in {"settled", "adjusted"}:
            return
        if abort:
            seconds = None if row.dispatched_at else 0
            error = "result_unknown" if row.dispatched_at else "not_dispatched"
        row.state = "unknown" if seconds is None else "settled"
        row.charged_seconds = seconds or 0
        row.http_status, row.error_code = status, error
        row.provider_duration_ms, row.provider_request_id = provider_ms, provider_id
        row.finished_at, row.version = now(), row.version + 1
        if text_value is not None and row.purpose == "assistant":
            row.result_text, row.result_expires_at = text_value, now() + timedelta(hours=1)
            db.flush()
            # A bounded recovery buffer, never an audio archive or permanent document.
            stale = list(db.scalars(select(SpeechCharge.id).where(SpeechCharge.owner_id == row.owner_id,
                SpeechCharge.result_expires_at.is_not(None)).order_by(SpeechCharge.created_at.desc(), SpeechCharge.id.desc()).offset(5)))
            if stale:
                db.execute(update(SpeechCharge).where(SpeechCharge.id.in_(stale)).values(result_text=None, result_expires_at=None))


def abort(request_id):
    settle(request_id, None, abort=True)


def cleanup(db, *, all_results=False):
    query = update(SpeechCharge)
    if not all_results:
        query = query.where(SpeechCharge.result_expires_at <= now())
    db.execute(query.values(result_text=None, result_expires_at=None))


def fence(db, *, restored=False):
    for row in db.scalars(select(SpeechCharge).where(SpeechCharge.state == "reserved").with_for_update()):
        row.state = "unknown" if row.dispatched_at else "settled"
        row.error_code = "interrupted" if row.dispatched_at else "not_dispatched"
        row.finished_at, row.version = now(), row.version + 1
    cleanup(db, all_results=restored)


def adjust(db, actor, request_id, data):
    admin_only(actor)
    identity = db.get(SpeechCharge, request_id)
    if not identity:
        raise Problem("not_found", "记录不存在", 404)
    account(db, identity.owner_id, lock=True)
    row = db.get(SpeechCharge, request_id, with_for_update=True, populate_existing=True)
    expected(row, data.expected_version)
    if row.state not in {"reserved", "unknown"} or (row.state == "reserved" and row.created_at > now() - timedelta(hours=1)):
        raise Problem("speech_charge_final", "只允许核对未知或超过一小时的预占记录", 409)
    if data.charged_seconds > row.reserved_seconds:
        raise Problem("invalid_speech_seconds", "核对时长不能超过本次已验证音频的预占秒数", 422)
    row.state, row.charged_seconds = "adjusted", data.charged_seconds
    row.finished_at, row.version = now(), row.version + 1
    event(db, actor, row.owner_id, "speech_usage_adjusted", data.reason, request_id=row.id, charged_seconds=row.charged_seconds)
    return public_charge(row)
