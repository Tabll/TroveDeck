"""Privileged host CLI bridge. Not registered as a REST/MCP tool or scheduler."""

import argparse
import json

from sqlalchemy import select, text

from . import backup_jobs
from .backup_copy import CHECKPOINT_NAME, digest
from .backup_objects import publish_checkpoints, publish_file, remote_digest
from .backup_retention import LOCAL_LIMITS, UPGRADE_LIMIT
from .common import Problem
from .config import settings
from .db import transaction
from .models import BackupDestination, BackupJob, StorageConnection
from .storage import LOCK
from .storage_config import connection_store


def publish(job_id, filename=None):
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能发布备份", 409)
    with transaction() as db:
        job = db.get(BackupJob, job_id)
        if not job or job.state != "running" or job.destination["mode"] != "object":
            raise Problem("backup_job_changed", "备份任务状态已变化", 409)
        target = job.destination
    with transaction(vault=True) as db:
        row = db.get(StorageConnection, target["connection_id"])
        if not row or row.version != target["connection_version"]:
            raise Problem("backup_connection_changed", "备份连接已变化，请重新发起任务", 409)
    store = connection_store(target["connection_id"], target["namespace"])
    if job.kind == "sync":
        if filename:
            raise Problem("backup_invalid_file", "同步任务不能指定单个检查点", 422)
        return publish_checkpoints(store, settings().backup_root)
    if not filename or not CHECKPOINT_NAME.fullmatch(filename) or not filename.startswith(job.kind + "-"):
        raise Problem("backup_invalid_file", "备份检查点与任务类型不一致", 422)
    # Scheduled backups publish only the newly completed checkpoint, avoiding a
    # full cloud GET of every historical package each hour. Explicit sync repairs
    # earlier failed copies and copies retained history to a new destination.
    result = publish_file(store, settings().backup_root / filename)
    return {
        "status": "success",
        "copied": int(result["copied"]),
        "verified": int(not result["copied"]),
        "bytes": result["bytes"],
    }


def verify(job_id):
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能访问生产备份位置", 409)
    with transaction() as db:
        job = db.get(BackupJob, job_id)
        if not job or job.state != "success" or job.kind != "full":
            raise Problem("backup_unverified", "请先完成一次完整备份", 409)
        target, record = job.destination, job.result
    name = "full-" + record["checkpoint_id"] + ".kcb"
    if not CHECKPOINT_NAME.fullmatch(name):
        raise Problem("backup_invalid_file", "检查点名称无效", 409)
    path = settings().backup_root / name
    if path.is_symlink():
        raise Problem("backup_invalid_file", "检查点不能是符号链接", 409)
    result = {"filename": name, "sha256": digest(path), "bytes": path.stat().st_size}
    if target["mode"] == "object":
        with transaction(vault=True) as db:
            connection = db.get(StorageConnection, target["connection_id"])
            if not connection or connection.version != target["connection_version"]:
                raise Problem("backup_connection_changed", "请在更新连接后重新备份并核对", 409)
        actual = remote_digest(
            connection_store(target["connection_id"], target["namespace"]), name, limit=result["bytes"]
        )
        if actual != {"sha256": result["sha256"], "bytes": result["bytes"]}:
            raise Problem("backup_integrity", "远端检查点摘要不一致", 503)
    return {**result, "destination": target}


def prune_plan(job_id):
    """Authorize removal only for old local packages read back at THIS destination."""
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能清理生产备份", 409)
    with transaction() as db:
        job = db.get(BackupJob, job_id)
        if not job or job.state != "running" or job.kind == "sync" or job.destination["mode"] != "object":
            raise Problem("backup_job_changed", "备份任务状态已变化", 409)
        target = job.destination
    store = connection_store(target["connection_id"], target["namespace"])
    removable, retained = [], 0
    for kind, keep in LOCAL_LIMITS.items():
        for path in sorted(settings().backup_root.glob(kind + "-*.kcb"), reverse=True)[keep:]:
            if not CHECKPOINT_NAME.fullmatch(path.name) or path.is_symlink() or not path.is_file():
                raise Problem("backup_invalid_file", "备份保留目录中存在无效文件", 409)
            expected = {"sha256": digest(path), "bytes": path.stat().st_size}
            actual = remote_digest(store, path.name, limit=expected["bytes"], missing=True)
            if actual is None:
                retained += 1
            elif actual != expected:
                raise Problem("backup_integrity", "旧检查点副本未通过校验，本机包未清理", 503)
            else:
                removable.append(path.name)
    return {"removable": removable, "retained_unverified": retained}


def inventory():
    """Local host bridge for an explicitly approved NAS enrollment under backup.lock."""
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能清理生产备份", 409)
    with transaction() as db:
        # Wait out configuration transactions that started before the host marker.
        db.execute(text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": LOCK})
        current = db.get(BackupDestination, "checkpoints")
        if not current or current.mode != "nas" or backup_jobs.active(db):
            raise Problem("backup_busy", "需要当前 NAS 目标且无待执行或运行中任务", 409)
        jobs = {}
        for kind, checkpoint, size in db.execute(
            select(
                BackupJob.kind, BackupJob.result["checkpoint_id"].astext, BackupJob.result["bytes"].astext
            ).where(
                BackupJob.state == "success",
                BackupJob.kind.in_(("database", "full")),
                BackupJob.destination["mode"].astext == "nas",
                BackupJob.destination["namespace"].astext == current.namespace,
                BackupJob.destination["version"].astext == str(current.version),
            )
        ):
            name = f"{kind}-{checkpoint}.kcb"
            if not CHECKPOINT_NAME.fullmatch(name) or not size or not size.isdecimal() or name in jobs:
                raise Problem("backup_invalid_file", "任务清单无法核验", 409)
            jobs[name] = int(size)
        return {"destination": backup_jobs.descriptor(current), "jobs": jobs}


def rollback_target(checkpoints):
    """Fence target changes and authenticate the selected object copies without exposing secrets."""
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能清理生产回滚材料", 409)
    names = (checkpoints or "").split(",")
    if not 1 <= len(names) <= UPGRADE_LIMIT or any(
        not CHECKPOINT_NAME.fullmatch(name) or not name.startswith("full-") for name in names
    ):
        raise Problem("backup_invalid_file", "升级检查点清单无效", 409)
    with transaction() as db:
        db.execute(text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": LOCK})
        current = db.get(BackupDestination, "checkpoints")
        if not current or backup_jobs.active(db):
            raise Problem("backup_busy", "请先等待备份任务完成", 409)
        target = backup_jobs.snapshot(current)
    if target["mode"] == "object":
        store = connection_store(target["connection_id"], target["namespace"])
        for name in names:
            path = settings().backup_root / name
            if path.is_symlink() or not path.is_file():
                raise Problem("backup_invalid_file", "升级检查点无效", 409)
            expected = {"sha256": digest(path), "bytes": path.stat().st_size}
            if remote_digest(store, name, limit=expected["bytes"]) != expected:
                raise Problem("backup_integrity", "升级检查点副本摘要不一致", 503)
    return {"destination": target}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=["claim", "publish", "finish", "verify", "prune-plan", "inventory", "rollback-target"],
    )
    parser.add_argument("--job-id")
    parser.add_argument("--checkpoint")
    parser.add_argument("--scheduled", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--initial-full", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "claim":
            result = {
                "job": backup_jobs.claim(
                    scheduled=args.scheduled, full=args.full, initial_full=args.initial_full
                )
            }
        elif args.command == "publish":
            result = publish(args.job_id, args.checkpoint)
        elif args.command == "inventory":
            result = inventory()
        elif args.command == "rollback-target":
            result = rollback_target(args.checkpoint)
        elif args.command == "verify":
            result = verify(args.job_id)
        elif args.command == "prune-plan":
            result = prune_plan(args.job_id)
        else:
            result = json.loads((settings().backup_root / "status.json").read_text())
            backup_jobs.finish(args.job_id, result)
            result = {"ok": True}
        print(json.dumps(result))
    except Exception as error:
        # Never print provider response bodies, signed headers, credentials or SQL parameters.
        print(
            json.dumps({"error_code": error.code if isinstance(error, Problem) else "backup_runner_failed"})
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
