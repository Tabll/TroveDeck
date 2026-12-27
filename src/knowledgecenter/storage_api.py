"""Human administrator controls; no MCP access and no credentials in responses."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select

from . import backup_health
from . import backup_jobs as backups
from . import storage_config as config
from . import storage_migrations as migrations
from .actions import Input
from .common import fields
from .db import transaction
from .models import StorageConnection, StorageMigration
from .storage import descriptor, fence

router = APIRouter(prefix="/api/v1/storage")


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


class BackupConfig(Version):
    mode: Literal["local", "nas", "object"]
    connection_id: UUID | None = None
    confirmed: Literal[True]


class BackupRequest(Version):
    kind: Literal["full", "sync"]
    confirmed: Literal[True]


@router.get("/backup/health")
def backup_status(request: Request):
    identity(request)
    return backup_health.check()


@router.get("")
def status(request: Request):
    identity(request)
    with transaction() as db:
        binding = fence(db)
        result = {
            "current": {**descriptor(binding), **fields(binding, "version", "migration_id")},
            "migrations": [
                migrations.public(row)
                for row in db.scalars(
                    select(StorageMigration).order_by(StorageMigration.created_at.desc()).limit(30)
                )
            ],
        }
    with transaction(vault=True) as db:
        result["connections"] = [
            config.public(row)
            for row in db.scalars(select(StorageConnection).order_by(StorageConnection.name))
        ]
    result["backup"] = backups.status()
    return result


@router.put("/backup")
def configure_backup(data: BackupConfig, request: Request):
    return backups.configure(identity(request, write=True), data.mode,
        str(data.connection_id) if data.connection_id else None,
        data.expected_version, request.headers.get("idempotency-key"))


@router.post("/backup/jobs")
def request_backup(data: BackupRequest, request: Request):
    return backups.enqueue(identity(request, write=True), data.kind, data.expected_version, request.headers.get("idempotency-key"))


@router.post("/backup/jobs/{job_id}/cancel")
def cancel_backup(job_id: UUID, data: Version, request: Request):
    return backups.cancel(identity(request, write=True), str(job_id), data.expected_version, request.headers.get("idempotency-key"))


@router.post("/connections")
def create(data: config.ConnectionInput, request: Request):
    return config.save(identity(request, write=True), data, request.headers.get("idempotency-key"))


@router.put("/connections/{connection_id}")
def update(connection_id: UUID, data: config.ConnectionInput, request: Request):
    return config.save(
        identity(request, write=True), data, request.headers.get("idempotency-key"), str(connection_id)
    )


@router.post("/connections/{connection_id}/test")
def test(connection_id: UUID, data: Version, request: Request):
    return config.probe(
        identity(request, write=True),
        str(connection_id),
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
