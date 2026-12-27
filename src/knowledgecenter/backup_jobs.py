"""Admin requests are data, never host commands. Only the locked host job claims them."""

from datetime import timedelta

from sqlalchemy import func, select

from . import backup_health
from .common import Problem, audit, expected, fields, idempotent
from .config import settings
from .db import transaction
from .models import BackupDestination, BackupJob, StorageConnection, now, uid
from .storage import fence

ACTIVE = ("queued", "running")


def nas_available():
    return settings().nas_backup_configured or settings().storage_mode == "nas"


def current(db):
    # All callers take the shared storage fence EXCLUSIVELY before initialization.
    row = db.get(BackupDestination, "checkpoints")
    if row is None:
        row = BackupDestination(mode="nas" if nas_available() else "local", namespace="checkpoints/" + uid())
        db.add(row)
        db.flush()
    return row


def public(row):
    return fields(
        row,
        "id",
        "kind",
        "state",
        "destination",
        "result",
        "error_code",
        "version",
        "created_at",
        "started_at",
        "finished_at",
    )


def descriptor(row):
    return fields(row, "mode", "connection_id", "namespace", "version", "updated_at")


def active(db):
    return db.scalar(select(BackupJob).where(BackupJob.state.in_(ACTIVE)).limit(1))


def snapshot(row):
    result = descriptor(row)
    if row.mode == "object":
        with transaction(vault=True) as db:
            conn = db.get(StorageConnection, row.connection_id)
            if not conn or conn.backup_tested_version != conn.version:
                raise Problem("backup_connection_untested", "请先测试备份连接的当前配置", 409)
            result.update(name=conn.name, connection_version=conn.version)
    return result


def status():
    with transaction() as db:
        fence(db, exclusive=True)
        row = current(db)
        return {
            "current": descriptor(row),
            "health": backup_health.summary(db, row, now()),
            "nas_available": nas_available(),
            "jobs": [
                public(job)
                for job in db.scalars(select(BackupJob).order_by(BackupJob.created_at.desc()).limit(30))
            ],
        }


def configure(actor, mode, connection_id, version, key):
    from .storage_config import admin_only

    admin_only(actor)
    with transaction() as db:
        fence(db, exclusive=True)

        def execute():
            row = current(db)
            expected(row, version)
            if active(db) or backup_health.rotating():
                raise Problem("backup_busy", "请等待备份完成，或取消排队任务后修改位置", 409)
            if mode == "nas" and not nas_available():
                raise Problem("backup_nas_unavailable", "此服务器尚未配置 NAS 备份挂载", 409)
            if (mode == "object") != bool(connection_id):
                raise Problem("backup_target_invalid", "请选择正确的备份位置与连接", 422)
            row.mode, row.connection_id = mode, connection_id
            snapshot(row)
            row.version += 1
            row.updated_at = now()
            audit(db, actor, "backup.destination_changed", "checkpoints", mode=mode, version=row.version)
            return descriptor(row)

        return idempotent(
            db,
            actor,
            "backup_configure",
            {"mode": mode, "connection_id": connection_id, "version": version},
            key,
            execute,
        )


def enqueue(actor, kind, version, key):
    from .storage_config import admin_only

    admin_only(actor)
    with transaction() as db:
        fence(db, exclusive=True)

        def execute():
            row = current(db)
            expected(row, version)
            if active(db) or backup_health.rotating():
                raise Problem("backup_busy", "已有备份任务，请等待完成", 409)
            if kind == "sync" and row.mode == "local":
                raise Problem("backup_target_invalid", "请先选择 NAS 或对象存储，再同步副本", 409)
            job = BackupJob(kind=kind, owner_id=actor.user_id, destination=snapshot(row))
            db.add(job)
            db.flush()
            audit(db, actor, "backup.requested", job.id, kind=kind)
            return public(job)

        return idempotent(db, actor, "backup_enqueue", {"kind": kind, "version": version}, key, execute)


def cancel(actor, job_id, version, key):
    from .storage_config import admin_only

    admin_only(actor)
    with transaction() as db:
        fence(db, exclusive=True)

        def execute():
            job = db.get(BackupJob, job_id)
            if not job:
                raise Problem("not_found", "备份任务不存在", 404)
            expected(job, version)
            if job.state != "queued":
                raise Problem("backup_already_started", "任务已开始或结束，不能取消", 409)
            job.state, job.finished_at = "cancelled", now()
            job.version += 1
            audit(db, actor, "backup.cancelled", job.id)
            return public(job)

        return idempotent(db, actor, "backup_cancel", {"id": job_id, "version": version}, key, execute)


def full_due(db, stamp):
    # The minute timer can miss the entire daily UTC slot during a host outage.
    # Catch up once, without retrying a failed or interrupted attempt in this slot.
    slot = stamp.replace(hour=19, minute=0, second=0, microsecond=0)
    if stamp < slot:
        slot -= timedelta(days=1)
    previous = db.scalar(
        select(BackupJob.id)
        .where(
            BackupJob.kind == "full",
            BackupJob.state != "cancelled",
            func.coalesce(BackupJob.started_at, BackupJob.created_at) >= slot,
        )
        .limit(1)
    )
    return previous is None


def claim(*, scheduled=False, full=False, initial_full=False):
    """Host ONLY, under backup.lock. Acquiring that lock proves old work has exited."""
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能运行生产备份任务", 409)
    with transaction() as db:
        fence(db, exclusive=True)
        stamp = now()
        for old in db.scalars(select(BackupJob).where(BackupJob.state == "running")):
            old.state, old.error_code, old.finished_at = "interrupted", "host_interrupted", stamp
            old.version += 1
        job = db.scalar(
            select(BackupJob).where(BackupJob.state == "queued").order_by(BackupJob.created_at).limit(1)
        )
        if full and job and job.kind != "full":
            raise Problem("backup_busy", "请先完成或取消排队的副本同步任务", 409)
        if not job:
            hourly = db.scalar(
                select(BackupJob.id)
                .where(
                    BackupJob.kind != "sync",
                    BackupJob.state != "cancelled",
                    func.coalesce(BackupJob.started_at, BackupJob.created_at)
                    >= stamp.replace(minute=0, second=0, microsecond=0),
                )
                .limit(1)
            )
            due = scheduled and full_due(db, stamp)
            if scheduled and hourly and not due:
                return None
            row = current(db)
            # Record even an untested target as a failed attempt; do not retry every minute.
            job = BackupJob(
                kind="full" if full or due or (initial_full and not scheduled) else "database",
                created_at=stamp,
                destination=descriptor(row),
            )
            db.add(job)
            db.flush()
            try:
                job.destination = snapshot(row)
            except Problem as error:
                job.state, job.error_code, job.finished_at = "failed", error.code, stamp
                return None
        job.state, job.started_at = "running", stamp
        job.version += 1
        db.flush()
        return public(job)


def finish(job_id, result):
    with transaction() as db:
        fence(db, exclusive=True)
        job = db.get(BackupJob, job_id)
        if not job or job.state != "running" or result.get("job_id") != job_id:
            raise Problem("backup_job_changed", "备份任务状态已变化", 409)
        job.result = result
        job.state = "success" if result["status"] == "success" else "failed"
        job.error_code = result.get("error_code") or result.get("error_type")
        job.finished_at = now()
        job.version += 1
