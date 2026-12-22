"""Post-restore fencing; restricted to explicitly named isolated restore databases."""

from sqlalchemy import delete, inspect, select

from .config import settings
from .db import engine, transaction
from .models import (
    AssistantConnection,
    CalendarSchedule,
    Client,
    Job,
    Todo,
    TodoEvent,
    TodoRun,
    WebSession,
    now,
)


def fence_restored_work():
    if settings().environment != "restore" or "restore" not in engine().url.database:
        raise SystemExit("Refusing to fence a database outside the isolated restore environment.")
    with transaction() as db:
        db.execute(delete(WebSession))
        for client in db.scalars(select(Client).where(Client.revoked_at.is_(None))):
            client.revoked_at = now()
        tasks = db.scalars(select(Todo).where(Todo.current_run_id.is_not(None)).with_for_update()).all()
        for item in tasks:
            run = db.get(TodoRun, item.current_run_id)
            if run:
                run.state = "restore_needs_review"
            item.generation += 1
            item.version += 1
            item.status = "blocked"
            item.updated_at = now()
            db.add(
                TodoEvent(
                    todo_id=item.id,
                    actor_id="system:restore",
                    kind="restore_review",
                    version=item.version,
                    text="从备份恢复：旧执行许可已作废。请核对外部动作后由本人重新安排。",
                )
            )
        for job in db.scalars(select(Job).where(Job.state == "running")):
            job.state, job.lease_token, job.lease_until = "queued", None, None
        if inspect(db.connection()).has_table("calendar_schedules"):
            for schedule in db.scalars(
                select(CalendarSchedule).where(
                    CalendarSchedule.action_kind != "event", CalendarSchedule.archived_at.is_(None)
                )
            ):
                schedule.paused = True
                schedule.pause_reason = "从备份恢复：请核对恢复点之后的记账，再手动恢复计划"
                schedule.version += 1
    if inspect(engine()).has_table("token_charges"):
        from .metering import fence_reservations
        fence_reservations()
    if inspect(engine()).has_table("billing_events"):
        from .billing_runtime import fence
        fence(restored=True)
    if inspect(engine()).has_table("assistant_runs"):
        from .assistant_runtime import fence_running

        fence_running()
        with transaction(vault=True) as db:
            for connection in db.scalars(select(AssistantConnection)):
                connection.enabled = False
                connection.version += 1
                connection.updated_at = now()
    if inspect(engine()).has_table("assistant_memory_settings"):
        from .models import (
            AssistantContext,
            AssistantContextSegment,
            AssistantMemory,
            AssistantMemorySettings,
        )
        with transaction() as db:
            for pref in db.scalars(select(AssistantMemorySettings)):
                pref.enabled, pref.suggestions = False, False
                pref.epoch, pref.version = pref.epoch + 1, pref.version + 1
            # Retain confirmed memories for owner review, never restore old inference state.
            for item in db.scalars(select(AssistantMemory).where(AssistantMemory.state == "pending")):
                item.state, item.envelope, item.byte_size = "rejected", {}, 0
                item.version += 1
            db.execute(delete(AssistantContextSegment))
            db.execute(delete(AssistantContext))
    if inspect(engine()).has_table("assistant_artifacts"):
        from .models import AssistantArtifact
        with transaction() as db:
            for item in db.scalars(select(AssistantArtifact).where(AssistantArtifact.state == "proposed")):
                item.state, item.payload, item.byte_size = "expired", {}, 0
                item.version += 1
    if inspect(engine()).has_table("storage_bindings"):
        from .models import StorageBinding, StorageMigration

        with transaction() as db:
            for binding in db.scalars(select(StorageBinding)):
                binding.connection_id, binding.namespace, binding.migration_id = None, "", None
                binding.version += 1
            for migration in db.scalars(
                select(StorageMigration).where(StorageMigration.state.not_in(["completed", "cancelled"]))
            ):
                migration.state, migration.error_code = "cancelled", "restore_fenced"
                migration.version += 1
        with transaction(vault=True) as db:
            from .models import StorageConnection

            for connection in db.scalars(select(StorageConnection)):
                connection.tested_version, connection.tested_at = None, None
                if inspect(engine()).has_table("backup_destinations"):
                    connection.backup_tested_version = None
    if inspect(engine()).has_table("backup_destinations"):
        from .models import BackupDestination, BackupJob, uid

        with transaction() as db:
            for destination in db.scalars(select(BackupDestination)):
                destination.mode, destination.connection_id = "local", None
                destination.namespace = "checkpoints/" + uid()
                destination.version += 1
            for job in db.scalars(select(BackupJob).where(BackupJob.state.in_(["queued", "running"]))):
                job.state, job.error_code, job.finished_at = "cancelled", "restore_fenced", now()
                job.version += 1
    if inspect(engine()).has_table("embedding_bindings"):
        from .models import Document, EmbeddingBinding, EmbeddingMigration, EmbeddingProfile

        with transaction() as db:
            for binding in db.scalars(select(EmbeddingBinding)):
                binding.cloud_enabled, binding.migration_id = False, None
                binding.version += 1
            for migration in db.scalars(
                select(EmbeddingMigration).where(EmbeddingMigration.state.not_in(["completed", "cancelled"]))
            ):
                migration.state, migration.error_code = "cancelled", "restore_fenced"
                migration.version += 1
            for job in db.scalars(select(Job).where(Job.state.in_(["queued", "running"]))):
                if job.embedding_migration_id:
                    job.state = "cancelled"
                elif (job.embedding_context or {}).get("target", {}).get("profile_id"):
                    job.state = "failed"
                    doc = db.get(Document, job.document_id)
                    if doc and not doc.deleted_at:
                        doc.status, doc.error_code = "failed", "restore_fenced"
                job.lease_token, job.lease_until, job.error_code = None, None, "restore_fenced"
                if not job.embedding_migration_id:
                    job.embedding_context = None
        with transaction(vault=True) as db:
            for profile in db.scalars(select(EmbeddingProfile)):
                profile.tested_version, profile.tested_at = None, None
    return len(tasks)


if __name__ == "__main__":
    print("Restore fencing completed:", fence_restored_work(), "tasks require review.")
