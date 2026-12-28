"""Persistent copy/verify/cutover tasks, advanced in bounded steps by the main service."""

import asyncio
import logging
import re

from sqlalchemy import delete, select, text, update

from . import backup_health, error_reporting
from .common import Actor, Problem, audit, fields, idempotent
from .db import transaction
from .models import (
    Document,
    DocumentVersion,
    Library,
    Revision,
    StorageConnection,
    StorageMigration,
    StorageMigrationFile,
    now,
    uid,
)
from .object_store import MAX_OBJECT, sha
from .storage import (
    LOCK,
    MARKER,
    check_identity,
    check_library,
    descriptor,
    fence,
    from_descriptor,
    library_key,
)
from .storage_config import admin_only

log = logging.getLogger(__name__)
ACTIVE = ["inventory", "copying", "verifying", "switching"]


def public(row):
    return fields(
        row,
        "id",
        "scope",
        "source",
        "destination",
        "state",
        "phase",
        "version",
        "error_code",
        "total_files",
        "total_bytes",
        "copied_files",
        "verified_files",
        "created_at",
        "updated_at",
    )


def inventory(db, store):
    result = {}
    for library in db.scalars(select(Library).order_by(Library.id)):
        check_library(store, library)
        for key, size in store.list(library.directory + "/").items():
            relative = key.removeprefix(library.directory + "/")
            if relative == ".kb-source-id" or re.fullmatch(r"\.versions/[a-f0-9]{64}/original", relative):
                pass
            elif any(part.startswith(".") for part in relative.split("/")):
                continue
            if size > MAX_OBJECT:
                raise Problem("storage_object_too_large", "迁移范围内有超过 50 MiB 的原件，请先核对", 413)
            result[key] = size
        for doc in db.scalars(select(Document).where(Document.library_id == library.id)):
            if (not doc.deleted_at or doc.trashed_at) and not doc.purge_requested_at:
                if library_key(library, doc.source_path) not in result:
                    raise Problem("migration_original_missing", "有原件缺失，迁移未切换，请先恢复源文件", 409)
        for checksum in db.scalars(
            select(Revision.content_hash)
            .join(Document)
            .where(Document.library_id == library.id, Revision.content_hash.is_not(None))
        ):
            if library_key(library, ".versions/" + checksum + "/original") not in result:
                raise Problem("migration_revision_missing", "有历史原件缺失，迁移未切换，请先核对", 409)
        for checksum in db.scalars(select(DocumentVersion.content_hash).join(Document).where(Document.library_id == library.id).distinct()):
            if library_key(library, ".versions/" + checksum + "/original") not in result:
                raise Problem("migration_revision_missing", "有已发布版本原件缺失，迁移未切换，请先核对", 409)
    if len(result) > 200000:
        raise Problem("migration_limit", "迁移超过 200000 个文件，请通过运维流程分批处理", 409)
    return result


def start(actor, target, expected_version, key):
    admin_only(actor)
    with transaction() as db:
        binding = fence(db, exclusive=True)
        from .embedding import fence as embedding_fence
        embedding_fence(db, write=True)

        def execute():
            if backup_health.rotating():
                raise Problem("backup_busy", "请等待备份轮换结束后再启动存储迁移", 409)
            if binding.version != expected_version or binding.migration_id:
                raise Problem("version_conflict", "存储状态已经变化或已有迁移，请刷新后重试", 409)
            if target:
                with transaction(vault=True) as secret_db:
                    row = secret_db.get(StorageConnection, target)
                    if not row or row.tested_version != row.version:
                        raise Problem("storage_test_required", "请先成功测试目标连接的当前配置", 409)
            if target == binding.connection_id:
                raise Problem("storage_same_target", "目标与当前存储相同", 409)
            job_id = uid()
            source = descriptor(binding)
            destination = {"connection_id": target, "namespace": "generations/" + job_id}
            check_identity(from_descriptor(source), source["namespace"])
            job = StorageMigration(id=job_id, owner_id=actor.user_id, source=source, destination=destination)
            db.add(job)
            binding.migration_id, binding.version = job_id, binding.version + 1
            audit(db, actor, "storage.migration_started", job_id, target=target)
            db.flush()
            return public(job)

        return idempotent(
            db,
            actor,
            "storage_migration_start",
            {"target": target, "version": expected_version},
            key,
            execute,
        )


def change(actor, migration_id, decision, version, key):
    admin_only(actor)
    with transaction() as db:
        binding = fence(db, exclusive=True)

        def execute():
            row = db.get(StorageMigration, migration_id, with_for_update=True)
            if not row:
                raise Problem("not_found", "迁移任务不存在", 404)
            if row.version != version or binding.migration_id != row.id:
                raise Problem("version_conflict", "迁移状态已变化，请刷新后操作", 409)
            if decision == "cancel":
                row.state = "cancelled"
                binding.migration_id = None
                binding.version += 1
            elif decision == "pause" and row.state in ACTIVE:
                row.phase, row.state = row.state, "paused"
            elif decision == "resume" and row.state == "paused":
                row.state = row.phase
            elif decision == "resume" and row.state == "failed":
                # Resume the exact unfinished step. Never replace a conflicting target.
                row.state = row.phase
                row.error_code = None
            elif decision == "switch" and row.state == "ready":
                row.state = row.phase = "switching"
                row.verified_files = 0
                db.execute(
                    update(StorageMigrationFile)
                    .where(StorageMigrationFile.migration_id == row.id)
                    .values(verified=False)
                )
            else:
                raise Problem("migration_state_changed", "当前迁移状态不支持此操作", 409)
            row.version += 1
            row.updated_at = now()
            audit(db, actor, "storage.migration_" + decision, row.id)
            return public(row)

        return idempotent(
            db,
            actor,
            "storage_migration_change",
            {"id": migration_id, "decision": decision, "version": version},
            key,
            execute,
        )


def step():
    try:
        with transaction() as db:
            candidate = db.scalar(
                select(StorageMigration.id)
                .where(StorageMigration.state.in_(ACTIVE))
                .order_by(StorageMigration.created_at)
                .limit(1)
            )
            if not candidate or not db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK}):
                return
            binding = fence(db)
            row = db.get(StorageMigration, candidate, with_for_update=True)
            if row.state not in ACTIVE or binding.migration_id != row.id:
                return
            try:
                # Savepoints keep an error record while rolling back partial SQL progress.
                with db.begin_nested():
                    advance(db, binding, row)
            except Exception as error:
                error_reporting.capture(error, "storage", route="migration")
                db.refresh(row)
                row.phase, row.state = row.state, "failed"
                row.error_code = error.code if isinstance(error, Problem) else "storage_unavailable"
                row.updated_at = now()
                row.version += 1
                log.warning("storage_migration_wait id=%s code=%s", row.id, row.error_code)
            return True
    except Exception as error:
        error_reporting.capture(error, "storage", route="migration")
        log.warning("storage_migration_deferred type=%s", type(error).__name__)


def advance(db, binding, row):
    source, target = from_descriptor(row.source), from_descriptor(row.destination)
    previous_state = row.state
    check_identity(source, row.source["namespace"])
    if row.state == "inventory":
        entries = inventory(db, source)
        target.put(MARKER, row.destination["namespace"].encode(), immutable=True)
        db.execute(delete(StorageMigrationFile).where(StorageMigrationFile.migration_id == row.id))
        checksums = {}
        for document in db.scalars(select(Document)):
            library = db.get(Library, document.library_id)
            if not document.deleted_at or document.trashed_at:
                checksums[library_key(library, document.source_path)] = document.content_hash
        for key, size in entries.items():
            expected_hash = checksums.get(key)
            if re.search(r"/\.versions/[a-f0-9]{64}/original$", key):
                expected_hash = key.split("/")[-2]
            db.add(
                StorageMigrationFile(migration_id=row.id, path=key, byte_size=size, checksum=expected_hash)
            )
        row.total_files, row.total_bytes = len(entries), sum(entries.values())
        row.state = row.phase = "copying"
    else:
        check_identity(target, row.destination["namespace"])
        copying = row.state == "copying"
        pending = StorageMigrationFile.copied if copying else StorageMigrationFile.verified
        item = db.scalar(
            select(StorageMigrationFile)
            .where(StorageMigrationFile.migration_id == row.id, pending.is_(False))
            .order_by(StorageMigrationFile.path)
            .limit(1)
        )
        if item:
            raw = source.read(item.path)
            checksum = sha(raw)
            if len(raw) != item.byte_size or (item.checksum and item.checksum != checksum):
                raise Problem(
                    "migration_source_changed", "源文件已变化，迁移已停止，请核对后取消并重新迁移", 409
                )
            if copying:
                target.put(item.path, raw, immutable=True)
                item.checksum, item.copied = checksum, True
                row.copied_files += 1
            else:
                if sha(target.read(item.path)) != checksum:
                    raise Problem("migration_integrity", "迁移副本摘要不符，尚未切换", 503)
                item.verified = True
                row.verified_files += 1
        else:
            manifest = {
                f.path: f.byte_size
                for f in db.scalars(
                    select(StorageMigrationFile).where(StorageMigrationFile.migration_id == row.id)
                )
            }
            if inventory(db, source) != manifest or inventory(db, target) != manifest:
                raise Problem("migration_inventory_changed", "源或目标清单已变化，尚未切换", 409)
            if copying:
                row.state = row.phase = "verifying"
            elif row.state == "verifying":
                row.state, row.phase = "ready", "verifying"
            else:
                binding.connection_id = row.destination["connection_id"]
                binding.namespace = row.destination["namespace"]
                binding.migration_id = None
                binding.version += 1
                for library in db.scalars(select(Library)):
                    library.scan_generation += 1
                row.state = row.phase = "completed"
                audit(
                    db,
                    Actor(row.owner_id, "system:storage-migration"),
                    "storage.migration_completed",
                    row.id,
                    files=row.total_files,
                    bytes=row.total_bytes,
                )
    row.updated_at = now()
    if row.state != previous_state:
        row.version += 1


async def loop():
    while True:
        progressed = await asyncio.to_thread(step)
        await asyncio.sleep(0.1 if progressed else 2)
