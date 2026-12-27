"""Administrator-only encrypted object storage connections."""

import json
import re
import secrets
from typing import Literal
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import Field, model_validator
from sqlalchemy import select

from . import backup_health
from .actions import Input
from .assistant_network import validate_endpoint
from .common import Problem, audit, expected, fields, idempotent
from .db import transaction
from .models import (
    BackupDestination,
    BackupJob,
    StorageBinding,
    StorageConnection,
    StorageMigration,
    Vault,
    now,
    uid,
)
from .object_store import ObjectStore
from .storage import fence
from .vault import aad, get_vault, unlock


class ConnectionInput(Input):
    name: str = Field(min_length=1, max_length=100)
    provider: Literal["s3", "oss"] = "s3"
    endpoint: str = Field(max_length=1000)
    region: str = Field(pattern=r"^[a-z0-9-]{1,64}$")
    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
    prefix: str = Field(
        default="knowledgecenter", pattern=r"^[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*$", max_length=120
    )
    path_style: bool = True
    allow_private: bool = False
    access_key: str | None = Field(default=None, max_length=256, repr=False)
    secret_key: str | None = Field(default=None, max_length=2048, repr=False)
    session_token: str | None = Field(default=None, max_length=8192, repr=False)
    expected_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def valid(self):
        self.endpoint = validate_endpoint(self.endpoint, self.allow_private)
        if urlsplit(self.endpoint).path not in {"", "/"} or ".." in self.bucket:
            raise ValueError("Endpoint 请只填写服务地址，不含 Bucket、路径或查询参数")
        if self.provider == "oss":
            self.path_style = False
        for value in [self.access_key, self.secret_key, self.session_token]:
            if value is not None and (any(ord(c) < 33 or ord(c) > 126 for c in value)):
                raise ValueError("凭据不能包含空白或非 ASCII 字符")
        if self.access_key and not re.fullmatch(r"[A-Za-z0-9_.-]+", self.access_key):
            raise ValueError("Access Key 格式无效")
        return self


def admin_only(actor):
    if actor.kind != "human" or not actor.admin:
        raise Problem("admin_required", "仅管理员可以管理系统存储与迁移", 403)


def public(row):
    return {
        **fields(row, "id", "name", "version", "tested_version", "backup_tested_version", "tested_at", "updated_at"),
        **row.config,
        "credentials_configured": True,
    }


def decrypt(row, db):
    vault = db.get(Vault, row.vault_id)
    if not vault:
        raise Problem("storage_key_unavailable", "存储恢复密钥不可用", 503)
    try:
        return json.loads(
            AESGCM(unlock(db, vault, row.key_id)).decrypt(
                row.nonce, row.ciphertext, aad("storage", row.id, row.vault_id, row.key_id)
            )
        )
    except InvalidTag, ValueError:
        raise Problem("storage_key_unavailable", "存储凭据解密失败，请检查恢复状态", 503) from None


def connection_store(connection_id, namespace=""):
    with transaction(vault=True) as db:
        row = db.get(StorageConnection, connection_id)
        if not row:
            raise Problem("storage_not_found", "对象存储连接不存在", 404)
        return ObjectStore(row.config, decrypt(row, db), prefix=namespace)


def save(actor, data, key, connection_id=None):
    admin_only(actor)
    # Keep cutover and credentials updates serialized; never hold vault locks while
    # waiting for a source lock (source operations decrypt through another role).
    with transaction() as public_db:
        fence(public_db, exclusive=True)
        active = list(public_db.scalars(select(StorageBinding)))
        active += list(public_db.scalars(select(BackupDestination)))
        rotating = connection_id and any(
            isinstance(row, BackupDestination) and row.connection_id == connection_id for row in active
        ) and backup_health.rotating()
        if rotating or connection_id and public_db.scalar(select(BackupJob).where(
            BackupJob.state.in_(["queued", "running"]),
            BackupJob.destination["connection_id"].astext == connection_id,
        ).limit(1)):
            raise Problem("backup_busy", "此连接有备份任务，请等待完成或取消排队任务后修改", 409)
        migration = public_db.scalar(
            select(StorageMigration).where(StorageMigration.state.not_in(["completed", "cancelled"])).limit(1)
        )
        if migration and connection_id in {
            migration.source.get("connection_id"),
            migration.destination.get("connection_id"),
        }:
            raise Problem("storage_in_use", "迁移期间不能修改参与的连接，请先取消迁移", 409)
        with transaction(vault=True) as db:

            def execute():
                row = (
                    db.get(StorageConnection, connection_id, with_for_update=True) if connection_id else None
                )
                if connection_id and not row:
                    raise Problem("not_found", "连接不存在", 404)
                config = data.model_dump(
                    exclude={"name", "access_key", "secret_key", "session_token", "expected_version"}
                )
                if row:
                    expected(row, data.expected_version)
                    location_changed = any(
                        config[k] != row.config[k]
                        for k in ["provider", "endpoint", "region", "bucket", "prefix", "path_style"]
                    )
                    if location_changed and any(b.connection_id == row.id for b in active):
                        raise Problem("storage_in_use", "使用中的存储地址不能直接更换，请新增连接后迁移", 409)
                    if location_changed and (not data.access_key or not data.secret_key):
                        raise Problem("storage_key_required", "更换存储地址时请重新填写完整凭据", 422)
                    credentials = decrypt(row, db)
                    vault = db.get(Vault, row.vault_id)
                else:
                    vault = get_vault(db, actor, lock=True)
                    row = StorageConnection(id=uid(), vault_id=vault.id, version=0)
                    credentials = {}
                for name in ["access_key", "secret_key", "session_token"]:
                    value = getattr(data, name)
                    if value is not None:
                        credentials[name] = value
                if not credentials.get("access_key") or not credentials.get("secret_key"):
                    raise Problem("storage_key_required", "请填写 Access Key 与 Secret Key", 422)
                row.name, row.config = data.name, config
                row.version += 1
                row.tested_version, row.tested_at = None, None
                row.backup_tested_version = None
                row.key_id, row.nonce = vault.key_id, secrets.token_bytes(12)
                row.ciphertext = AESGCM(unlock(db, vault)).encrypt(
                    row.nonce,
                    json.dumps(credentials).encode(),
                    aad("storage", row.id, row.vault_id, row.key_id),
                )
                row.updated_at = now()
                db.add(row)
                audit(db, actor, "storage.connection_saved", row.id, version=row.version)
                db.flush()
                return public(row)

            return idempotent(
                db,
                actor,
                "storage_connection_save",
                {"id": connection_id, **data.model_dump(mode="json")},
                key,
                execute,
            )


def probe(actor, connection_id, version, key):
    admin_only(actor)
    with transaction() as public_db:
        fence(public_db)
        with transaction(vault=True) as db:

            def execute():
                row = db.get(StorageConnection, connection_id, with_for_update=True)
                if not row:
                    raise Problem("not_found", "连接不存在", 404)
                expected(row, version)
                store = ObjectStore(row.config, decrypt(row, db), prefix="probes")
                name, raw = uid(), secrets.token_bytes(64)
                # Only a unique synthetic probe is deleted. No existing object is touched.
                store.put(name, raw, immutable=True)
                if name not in store.list():
                    raise Problem(
                        "storage_inventory_invalid", "写入成功但无法列举测试对象，请检查 List 权限", 503
                    )
                store.delete(name)
                from .backup_objects import probe_multipart
                probe_multipart(store)
                row.tested_version, row.tested_at = row.version, now()
                row.backup_tested_version = row.version
                audit(db, actor, "storage.connection_tested", row.id, version=row.version)
                return public(row)

            return idempotent(
                db, actor, "storage_connection_test", {"id": connection_id, "version": version}, key, execute
            )
