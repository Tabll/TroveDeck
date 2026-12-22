import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import func, select

from .actions import Input
from .common import Problem, audit
from .config import settings
from .db import transaction
from .models import Library, User
from .storage import current, fence

router = APIRouter(prefix="/api/v1")


class Preferences(Input):
    timezone: str = Field(max_length=80)


@router.patch("/auth/preferences")
def preferences(data: Preferences, request: Request):
    from .app import actor_for

    try:
        ZoneInfo(data.timezone)
    except ZoneInfoNotFoundError:
        raise Problem("invalid_timezone", "时区无效") from None
    with transaction() as db:
        actor = actor_for(db, request, write=True)
        db.get(User, actor.user_id).timezone = data.timezone
        audit(db, actor, "user.preferences", actor.user_id)
    return {"ok": True}


@router.get("/system/status")
def status(request: Request):
    from .app import actor_for

    with transaction() as db:
        actor = actor_for(db, request)
        total = db.scalar(select(func.count()).select_from(Library).where(Library.owner_id == actor.user_id))
        online = db.scalar(
            select(func.count())
            .select_from(Library)
            .where(Library.owner_id == actor.user_id, Library.online.is_(True))
        )
    backup = None
    try:
        record = json.loads((settings().backup_root / "status.json").read_text())
        backup = {k: record.get(k) for k in ["status", "completed_at", "failed_at", "checkpoint_id"]}
        if isinstance(record.get("nas_copy"), dict):
            backup["nas_copy_status"] = record["nas_copy"].get("status")
        backup["destination_mode"] = record.get("destination", {}).get("mode")
        backup["copy_status"] = record.get("copy", record.get("nas_copy", {})).get("status")
        backup["kind"] = record.get("kind")
        backup["local_checkpoint_saved"] = record.get("local_checkpoint_saved", False)
    except OSError, ValueError:
        pass
    source_available = True
    with transaction() as db:
        binding = fence(db)
        storage_mode = "object" if binding.connection_id else settings().storage_mode
        migrating = bool(binding.migration_id)
        try:
            current(db)
        except Problem:
            source_available = False
    return {
        "storage_mode": storage_mode,
        "storage_migrating": migrating,
        "source_available": source_available,
        "libraries_total": total,
        "libraries_online": online if source_available else 0,
        "backup": backup,
    }
