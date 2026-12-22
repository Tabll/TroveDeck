"""Human administrator endpoints; no MCP exposure or credential responses."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select

from . import embedding
from . import embedding_config as config
from . import embedding_migrations as migrations
from .actions import Input
from .common import Problem, audit, idempotent
from .db import transaction
from .models import EmbeddingMigration
from .storage import fence as storage_fence

router = APIRouter(prefix="/api/v1/embedding")


def identity(request, *, write=False):
    from .app import actor_for

    with transaction() as db:
        actor = actor_for(db, request, write=write)
        config.admin_only(actor)
        return actor


class Version(Input):
    expected_version: int = Field(ge=1)


class Start(Version):
    target_id: UUID | None = None
    confirmed: Literal[True]


class Decision(Version):
    action: Literal["pause", "resume", "cancel", "switch"]
    confirmed: Literal[True]


@router.get("")
def status(request: Request):
    identity(request)
    with transaction() as db:
        storage_fence(db)
        binding = embedding.fence(db)
        migrations.refresh(
            db, db.get(EmbeddingMigration, binding.migration_id) if binding.migration_id else None
        )
        result = {
            "current": binding.current,
            "version": binding.version,
            "cloud_enabled": binding.cloud_enabled,
            "migration_id": binding.migration_id,
            "migrations": [
                migrations.public(db, row)
                for row in db.scalars(
                    select(EmbeddingMigration).order_by(EmbeddingMigration.created_at.desc()).limit(20)
                )
            ],
        }
    result["profiles"] = config.profiles()
    return result


@router.post("/profiles")
def create(data: config.ProfileInput, request: Request):
    return config.save(identity(request, write=True), data, request.headers.get("idempotency-key"))


@router.put("/profiles/{profile_id}/credentials")
def credentials(profile_id: UUID, data: config.CredentialInput, request: Request):
    return config.credentials(
        identity(request, write=True), str(profile_id), data, request.headers.get("idempotency-key")
    )


@router.post("/profiles/{profile_id}/test")
def probe(profile_id: UUID, data: Version, request: Request):
    return config.probe(
        identity(request, write=True),
        str(profile_id),
        data.expected_version,
        request.headers.get("idempotency-key"),
    )


@router.post("/migrations")
def start(data: Start, request: Request):
    return migrations.start(
        identity(request, write=True),
        str(data.target_id) if data.target_id else None,
        data.expected_version,
        request.headers.get("idempotency-key"),
    )


@router.post("/migrations/{migration_id}")
def change(migration_id: UUID, data: Decision, request: Request):
    return migrations.change(
        identity(request, write=True),
        str(migration_id),
        data.action,
        data.expected_version,
        request.headers.get("idempotency-key"),
    )


@router.post("/enable-cloud")
def enable_cloud(data: Start, request: Request):
    actor = identity(request, write=True)
    with transaction() as db:
        storage_fence(db)
        binding = embedding.fence(db, exclusive=True)

        def execute():
            if migrations.settings_restore():
                raise Problem("restore_read_only", "恢复验证环境不启用云访问", 409)
            if binding.version != data.expected_version or binding.migration_id:
                raise Problem("version_conflict", "状态已变化，请刷新", 409)
            binding.cloud_enabled = True
            binding.version += 1
            audit(db, actor, "embedding.cloud_enabled", "knowledge")
            return {"ok": True}

        return idempotent(
            db,
            actor,
            "embedding_enable_cloud",
            data.model_dump(mode="json"),
            request.headers.get("idempotency-key"),
            execute,
        )
