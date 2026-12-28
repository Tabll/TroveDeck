"""Backup freshness is independent of HTTP liveness and the host's own timer."""

import asyncio
import json
import logging
import time
from contextlib import suppress
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on

from . import error_reporting
from .config import settings
from .db import transaction
from .models import BackupDestination, BackupJob, now

LOG = logging.getLogger(__name__)
DATABASE_LIMIT = timedelta(hours=2)
FULL_LIMIT = timedelta(hours=26)
HEARTBEAT_LIMIT = timedelta(minutes=5)
RUN_LIMIT = timedelta(minutes=30)
QUEUE_LIMIT = timedelta(minutes=10)
_last_check = None
_started = None


def _read(name):
    try:
        file = settings().backup_root / name
        if file.is_symlink() or not file.is_file() or file.stat().st_size > 4096:
            return None
        record = json.loads(file.read_bytes())
        stamp = datetime.fromisoformat(record["at"])
        if stamp.tzinfo is not None:
            return record, stamp
    except OSError, KeyError, TypeError, ValueError:
        pass
    return None


def rotating():
    stamp = now()
    return any(
        record and record[0].get("status") == "running" and timedelta(0) <= stamp - record[1] <= RUN_LIMIT
        for record in (
            _read("retention.json"),
            _read("rollback-retention.json"),
            _read("special-retention.json"),
        )
    )


def _jobs(target):
    return (
        BackupJob.destination["namespace"].astext == target.namespace,
        BackupJob.destination["version"].astext == str(target.version),
        BackupJob.destination["mode"].astext == target.mode,
    )


def _last_gap(db, target, stamp):
    # Include the point preceding the lookback window, even after a long outage.
    successes = (
        select(
            BackupJob.finished_at.label("end"),
            func.lag(BackupJob.finished_at).over(order_by=BackupJob.finished_at).label("start"),
        )
        .where(
            *_jobs(target),
            BackupJob.state == "success",
            BackupJob.kind == "full",
            BackupJob.finished_at.is_not(None),
        )
        .subquery()
    )
    gap = db.execute(
        select(successes)
        .where(
            successes.c.end >= stamp - timedelta(days=90), successes.c.end - successes.c.start > FULL_LIMIT
        )
        .order_by(successes.c.end.desc())
        .limit(1)
    ).first()
    if gap:
        return {
            "start": gap.start,
            "end": gap.end,
            "hours": round((gap.end - gap.start).total_seconds() / 3600, 1),
        }


def _special(stamp, retention, alerts):
    materials = _read("special-retention.json")
    if not materials:
        if (settings().backup_root / "special-retention.json").exists() or (
            retention and retention[0].get("special_required") is True
        ):
            alerts.append("special_failed")
        return None
    record, at = materials
    age = stamp - at
    state = record.get("status")
    if state == "running" and timedelta(0) <= age <= RUN_LIMIT:
        return {"status": state, "at": at}
    if -timedelta(minutes=1) <= age <= DATABASE_LIMIT:
        if state == "review":
            return {"status": state, "at": at}
        fields = ("models", "model_tags", "migration_tags", "migrations", "awaiting", "observing", "approved")
        if (
            state == "success"
            and all(type(record.get(k)) is int and record[k] >= 0 for k in fields)
            and record["models"] <= 1
            and sum(record[k] for k in ("migrations", "awaiting", "observing", "approved")) <= 3
        ):
            if record["awaiting"]:
                alerts.append("special_acceptance_required")
            return {"status": state, "at": at, **{k: record[k] for k in fields}}
    alerts.append("special_failed")
    return None


def summary(db, target, stamp):
    alerts = []
    last_sql = last_full = gap = None
    running = False
    if target is not None:
        last_sql, last_full = db.execute(
            select(
                func.max(BackupJob.finished_at),
                func.max(BackupJob.finished_at).filter(BackupJob.kind == "full"),
            ).where(*_jobs(target), BackupJob.state == "success", BackupJob.kind.in_(("database", "full")))
        ).one()
        for _, state, started, created in db.execute(
            select(BackupJob.kind, BackupJob.state, BackupJob.started_at, BackupJob.created_at).where(
                *_jobs(target), BackupJob.state.in_(("queued", "running"))
            )
        ):
            if state == "running":
                running = True
                if stamp - (started or created) > RUN_LIMIT:
                    alerts.append("job_stalled")
            elif stamp - created > QUEUE_LIMIT:
                alerts.append("queue_stalled")
        # A new hourly dump must not clear a failed full backup or failed explicit sync.
        for kind, state, finished in db.execute(
            select(BackupJob.kind, BackupJob.state, BackupJob.finished_at)
            .where(*_jobs(target), BackupJob.state.in_(("success", "failed", "interrupted")))
            .order_by(BackupJob.kind, BackupJob.finished_at.desc())
            .ext(distinct_on(BackupJob.kind))
        ):
            if state != "success" and kind in {"database", "full", "sync"}:
                if kind == "database" and last_sql and finished and last_sql >= finished:
                    continue
                alerts.append(kind + "_failed")
        gap = _last_gap(db, target, stamp)
    pulse = _read("heartbeat.json")
    retention = _read("retention.json")
    materials = _read("rollback-retention.json")
    rollback = None
    if materials:
        record, at = materials
        state = record.get("status")
        age = stamp - at
        if state == "running" and timedelta(0) <= age <= RUN_LIMIT:
            rollback = {"status": state, "at": at}
        elif state == "review" and age >= -timedelta(minutes=1):
            rollback = {"status": state, "at": at}
        elif (
            state == "success"
            and -timedelta(minutes=1) <= age <= DATABASE_LIMIT
            and type(record.get("upgrades")) is int
            and 1 <= record["upgrades"] <= 3
            and all(
                type(record.get(k)) is int and record[k] >= 0 for k in ("archives_removed", "tags_removed")
            )
        ):
            rollback = {
                key: record[key] for key in ("status", "upgrades", "archives_removed", "tags_removed")
            }
            rollback["at"] = at
        else:
            alerts.append("rollback_failed")
    elif (settings().backup_root / "rollback-retention.json").exists() or (
        retention and retention[0].get("rollback_required") is True
    ):
        alerts.append("rollback_failed")
    special = _special(stamp, retention, alerts)
    rotating_now = bool(
        retention
        and retention[0].get("status") == "running"
        and timedelta(0) <= stamp - retention[1] <= RUN_LIMIT
        or rollback
        and rollback["status"] == "running"
        or special
        and special["status"] == "running"
    )
    for value, limit, code in (
        (last_sql, DATABASE_LIMIT, "database_overdue"),
        (last_full, FULL_LIMIT, "full_overdue"),
        (pulse[1] if pulse else None, HEARTBEAT_LIMIT, "timer_stale"),
    ):
        if value and value > stamp + timedelta(minutes=1):
            alerts.append("clock_skew")
        if (not value or stamp - value > limit) and not (code == "timer_stale" and (running or rotating_now)):
            alerts.append(code)
    # A new install has no heartbeat until the first scheduled poll. A stale
    # existing heartbeat after downtime must still alert immediately.
    if not pulse and _started is not None and time.monotonic() - _started < 90 and "timer_stale" in alerts:
        alerts.remove("timer_stale")
    rotation = None
    if retention:
        record, at = retention
        if record.get("status") == "running":
            if not timedelta(0) <= stamp - at <= RUN_LIMIT:
                alerts.append("retention_failed")
        elif record.get("status") != "success":
            alerts.append("retention_failed")
        else:
            rotation = {
                key: record[key]
                for key in (
                    "server_removed",
                    "nas_removed",
                    "server_database",
                    "server_full",
                    "nas_database",
                    "nas_full",
                    "server_protected",
                    "nas_protected",
                    "unmanaged",
                )
                if type(record.get(key)) is int and record[key] >= 0
            }
            nas_enabled = record.get("nas_enabled") is True
            rotation.update(
                at=at,
                nas_enabled=nas_enabled,
                upgrade_review=nas_enabled and record.get("upgrade_review") is not False,
            )
    elif (settings().backup_root / "retention.json").exists():
        alerts.append("retention_failed")
    return {
        "monitoring": settings().environment == "production",
        "alerts": sorted(set(alerts)),
        "last_database_at": last_sql,
        "last_full_at": last_full,
        "last_heartbeat_at": pulse[1] if pulse else None,
        "last_full_gap": gap,
        "retention_running": rotating_now,
        "retention": rotation,
        "rollback": rollback,
        "special": special,
    }


def check():
    with transaction(repeatable_read=True) as db:
        return summary(db, db.get(BackupDestination, "checkpoints"), now())


def healthy():
    # A public probe must not run a database query or leak any details.
    return bool(_last_check and _last_check[1] and time.monotonic() - _last_check[0] < 150)


def observe(previous):
    global _last_check
    try:
        active = set(check()["alerts"])
    except Exception:
        active = {"monitor_unavailable"}
    _last_check = time.monotonic(), not active
    for code in sorted(active - previous):
        LOG.error("backup_alert code=%s", code)
        with suppress(Exception):
            error_reporting.backup_alert(code)
    for code in sorted(previous - active):
        LOG.info("backup_recovered code=%s", code)
    return active


async def loop():
    global _started
    _started = time.monotonic()
    previous = set()
    while True:
        previous = await asyncio.to_thread(observe, previous)
        await asyncio.sleep(60)
