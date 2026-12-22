"""Immutable model semantics, replaceable encrypted credentials, explicit probes."""

import base64
import hashlib
import io
import json
import secrets
from typing import Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image
from pydantic import Field, model_validator
from sqlalchemy import select

from .actions import Input
from .assistant_network import validate_endpoint
from .common import Problem, audit, expected, fields, idempotent
from .db import transaction
from .models import EmbeddingProfile, Vault, now, uid
from .vault import aad, get_vault, unlock


class ProfileInput(Input):
    name: str = Field(min_length=1, max_length=100)
    protocol: Literal["openai", "dashscope", "jina"]
    endpoint: str = Field(max_length=1000)
    model: str = Field(min_length=1, max_length=150, pattern=r"^[a-zA-Z0-9_./:@-]+$")
    dimensions: int = Field(ge=32, le=8192)
    supports_images: bool = False
    send_dimensions: bool = False
    query_task: str = Field(default="", max_length=300)
    document_task: str = Field(default="", max_length=300)
    allow_private: bool = False
    api_key: str = Field(min_length=1, max_length=4096, repr=False)

    @model_validator(mode="after")
    def valid(self):
        self.endpoint = validate_endpoint(self.endpoint, self.allow_private)
        if self.protocol == "openai" and self.supports_images:
            raise ValueError("OpenAI 兼容文本协议不支持图片，请选择图文协议")
        if self.protocol == "openai" and (self.query_task or self.document_task):
            raise ValueError("OpenAI 文本协议不接受 task 参数")
        if any(ord(c) < 33 or ord(c) > 126 for c in self.api_key):
            raise ValueError("API Key 格式无效")
        return self


class CredentialInput(Input):
    expected_version: int = Field(ge=1)
    api_key: str = Field(min_length=1, max_length=4096, repr=False, pattern=r"^[!-~]+$")


def admin_only(actor):
    if actor.kind != "human" or not actor.admin:
        raise Problem("admin_required", "仅管理员可以配置检索模型与迁移索引", 403)


def public(row):
    return {
        **fields(row, "id", "name", "version", "tested_version", "tested_at", "updated_at"),
        **row.config,
        "credentials_configured": True,
    }


def descriptor(row, collection=""):
    fingerprint = hashlib.sha256((row.id + json.dumps(row.config, sort_keys=True)).encode()).hexdigest()
    return {
        "profile_id": row.id,
        "name": row.name,
        "protocol": row.config["protocol"],
        "model": row.config["model"],
        "dimensions": row.config["dimensions"],
        "supports_images": row.config["supports_images"],
        "sparse": False,
        "revision": fingerprint,
        "collection": collection,
        "parser_version": "kc-parse-vision-1" if row.config["supports_images"] else "kc-parse-1",
    }


def decrypt(db, row):
    vault = db.get(Vault, row.vault_id)
    if not vault:
        raise Problem("embedding_key_unavailable", "检索模型恢复密钥不可用", 503)
    try:
        return (
            AESGCM(unlock(db, vault, row.key_id))
            .decrypt(row.nonce, row.ciphertext, aad("embedding", row.id, row.vault_id, row.key_id))
            .decode()
        )
    except InvalidTag, ValueError:
        raise Problem("embedding_key_unavailable", "检索模型凭据解密失败", 503) from None


def runtime_profile(target):
    with transaction(vault=True) as db:
        row = db.get(EmbeddingProfile, target["profile_id"])
        if not row or descriptor(row)["revision"] != target["revision"]:
            raise Problem("model_mismatch", "模型配置与索引版本不匹配", 503)
        if row.tested_version != row.version:
            raise Problem("embedding_not_tested", "请先测试当前检索模型凭据", 503)
        return row.config, decrypt(db, row)


def save(actor, data, key):
    admin_only(actor)
    with transaction(vault=True) as db:

        def execute():
            vault = get_vault(db, actor, lock=True)
            row = EmbeddingProfile(
                id=uid(),
                name=data.name,
                config=data.model_dump(exclude={"name", "api_key"}),
                vault_id=vault.id,
                key_id=vault.key_id,
                nonce=secrets.token_bytes(12),
            )
            row.ciphertext = AESGCM(unlock(db, vault)).encrypt(
                row.nonce, data.api_key.encode(), aad("embedding", row.id, row.vault_id, row.key_id)
            )
            db.add(row)
            db.flush()
            audit(db, actor, "embedding.profile_created", row.id)
            return public(row)

        return idempotent(db, actor, "embedding_profile_create", data.model_dump(), key, execute)


def credentials(actor, profile_id, data, key):
    admin_only(actor)
    with transaction(vault=True) as db:

        def execute():
            row = db.get(EmbeddingProfile, profile_id, with_for_update=True)
            if not row:
                raise Problem("not_found", "检索模型不存在", 404)
            expected(row, data.expected_version)
            vault = db.get(Vault, row.vault_id)
            row.key_id, row.nonce = vault.key_id, secrets.token_bytes(12)
            row.ciphertext = AESGCM(unlock(db, vault)).encrypt(
                row.nonce, data.api_key.encode(), aad("embedding", row.id, row.vault_id, row.key_id)
            )
            row.version += 1
            row.tested_version = None
            row.tested_at = None
            row.updated_at = now()
            audit(db, actor, "embedding.credentials_replaced", row.id)
            return public(row)

        return idempotent(
            db, actor, "embedding_credentials", {"id": profile_id, **data.model_dump()}, key, execute
        )


def probe(actor, profile_id, version, key):
    import asyncio

    from .common import digest
    from .metering import cloud_call

    admin_only(actor)
    probe_reference = f"embedding-probe:{profile_id}:{version}:{digest(key or '')[:32]}"
    with transaction(vault=True) as db:

        def execute():
            row = db.get(EmbeddingProfile, profile_id, with_for_update=True)
            if not row:
                raise Problem("not_found", "检索模型不存在", 404)
            expected(row, version)
            secret = decrypt(db, row)
            asyncio.run(
                cloud_call(actor.user_id, row.config, secret, [{"text": "KnowledgeCenter synthetic search probe"}], "query", reference=probe_reference+":query", source="embedding_probe")
            )
            asyncio.run(
                cloud_call(
                    actor.user_id, row.config, secret, [{"text": "KnowledgeCenter synthetic document probe"}], "document", reference=probe_reference+":document", source="embedding_probe"
                )
            )
            if row.config["supports_images"]:
                output = io.BytesIO()
                Image.new("RGB", (224, 224), (35, 98, 76)).save(output, format="PNG")
                asyncio.run(
                    cloud_call(
                        actor.user_id, row.config,
                        secret,
                        [{"image": "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()}],
                        "document", reference=probe_reference+":image", source="embedding_probe",
                    )
                )
            row.tested_version, row.tested_at = row.version, now()
            audit(db, actor, "embedding.profile_tested", row.id, version=row.version)
            return public(row)

        return idempotent(
            db, actor, "embedding_profile_test", {"id": profile_id, "version": version}, key, execute
        )


def profiles():
    with transaction(vault=True) as db:
        return [public(row) for row in db.scalars(select(EmbeddingProfile).order_by(EmbeddingProfile.name))]
