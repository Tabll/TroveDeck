"""Human-only administration of encrypted billing and recovery-mail connections."""

import json
import re
import secrets
from typing import Literal

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import Field, model_validator
from sqlalchemy import select

from .actions import Input
from .common import Problem, audit, expected, fields, idempotent
from .config import settings
from .db import transaction
from .membership import admin_only
from .models import ServiceIntegration, Vault, now
from .vault import aad, get_vault, unlock


class IntegrationInput(Input):
    enabled: bool = False
    expected_version: int = 0
    bundle_id: str = Field(default="cn.tabll.knowledgecenter", max_length=200, pattern=r"^[A-Za-z0-9.-]+$")
    app_apple_id: int | None = Field(default=None, gt=0)
    issuer_id: str = Field(default="", max_length=80)
    key_id: str = Field(default="", max_length=80)
    private_key: str | None = Field(default=None, max_length=8192, repr=False)
    api_key: str | None = Field(default=None, max_length=8192, repr=False)
    webhook_secret: str | None = Field(default=None, max_length=8192, repr=False)
    checkout_url: str = Field(default="", max_length=500)
    smtp_host: str = Field(default="", max_length=253)
    smtp_port: Literal[465, 587] = 465
    smtp_username: str = Field(default="", max_length=254)
    smtp_password: str | None = Field(default=None, max_length=8192, repr=False)
    from_email: str = Field(default="", max_length=254)

    @model_validator(mode="after")
    def clean(self):
        for value in (self.smtp_host, self.smtp_username, self.from_email, self.key_id, self.issuer_id):
            if any(ord(c) < 32 for c in value):
                raise ValueError("配置不能包含控制字符")
        if self.smtp_host and not re.fullmatch(r"[a-zA-Z0-9.-]+", self.smtp_host):
            raise ValueError("请填写 SMTP 主机名")
        if self.from_email and not re.fullmatch(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+", self.from_email):
            raise ValueError("发件地址格式无效")
        return self


KEYS = {"apple": ("private_key",), "paddle": ("api_key", "webhook_secret"), "mail": ("smtp_password",)}
PUBLIC = {
    "apple": ("bundle_id", "app_apple_id", "issuer_id", "key_id"),
    "paddle": ("checkout_url",),
    "mail": ("smtp_host", "smtp_port", "smtp_username", "from_email"),
}


def public(row):
    if not row:
        return None
    return {
        **fields(row, "id", "enabled", "config", "version", "updated_at"),
        "environment": "sandbox" if row.id != "mail" else None,
        "live_payments_enabled": False,
    }


def read_all():
    with transaction(vault=True) as db:
        return [public(row) for row in db.scalars(select(ServiceIntegration))]


def get(kind, *, allow_disabled=False):
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境禁止支付与邮件连接", 409)
    with transaction(vault=True) as db:
        row = db.get(ServiceIntegration, kind)
        if not row or not row.enabled and not allow_disabled:
            raise Problem("integration_unavailable", "此服务尚未配置或未启用", 409)
        vault = db.get(Vault, row.vault_id)
        try:
            private = json.loads(
                AESGCM(unlock(db, vault)).decrypt(
                    row.nonce, row.ciphertext, aad("service-integration", row.id, row.vault_id, row.key_id)
                )
            )
        except Exception as exc:
            if isinstance(exc, Problem):
                raise
            raise Problem("integration_key_unavailable", "连接密钥不可用，请重新配置", 503) from None
        return {**row.config, **private, "version": row.version, "enabled": row.enabled}


def save(actor, kind, data, request_key):
    admin_only(actor)
    if kind not in KEYS or settings().environment == "restore":
        raise Problem("integration_unavailable", "不能在此环境配置该连接", 409)
    with transaction(vault=True) as db:

        def execute():
            row = db.get(ServiceIntegration, kind, with_for_update=True)
            private = {}
            if row:
                expected(row, data.expected_version)
                vault = db.get(Vault, row.vault_id)
                private = json.loads(
                    AESGCM(unlock(db, vault)).decrypt(
                        row.nonce,
                        row.ciphertext,
                        aad("service-integration", row.id, row.vault_id, row.key_id),
                    )
                )
                if (
                    kind == "mail"
                    and (
                        data.smtp_host != row.config.get("smtp_host")
                        or data.smtp_username != row.config.get("smtp_username")
                    )
                    and data.smtp_password is None
                ):
                    raise Problem("key_required_for_endpoint", "更换邮件主机或用户名时请重新填写密码", 422)
            else:
                if data.expected_version != 0:
                    raise Problem("version_conflict", "请刷新连接配置", 409)
                vault = get_vault(db, actor, lock=True)
                row = ServiceIntegration(id=kind, vault_id=vault.id, version=0)
            encryption_key = unlock(db, vault)
            for key in KEYS[kind]:
                if getattr(data, key) is not None:
                    private[key] = getattr(data, key)
            config = {key: getattr(data, key) for key in PUBLIC[kind]}
            if data.enabled:
                if not all(private.get(key) for key in KEYS[kind]):
                    raise Problem("key_required", "启用前请填写所需密钥", 422)
                if kind == "apple":
                    from cryptography.hazmat.primitives import serialization
                    from cryptography.hazmat.primitives.asymmetric import ec

                    try:
                        material = serialization.load_pem_private_key(private["private_key"].encode(), None)
                        if not isinstance(material, ec.EllipticCurvePrivateKey) or not isinstance(
                            material.curve, ec.SECP256R1
                        ):
                            raise ValueError()
                    except Exception:
                        raise Problem("invalid_apple_key", "需要 Apple P-256 App 内购买私钥", 422) from None
                    if not data.issuer_id or not data.key_id:
                        raise Problem("apple_identifiers_required", "请填写 Issuer ID 和 Key ID", 422)
                elif kind == "paddle":
                    if not private["api_key"].startswith("pdl_sdbx_apikey_"):
                        raise Problem("sandbox_key_required", "这里只接受 Paddle sandbox API Key", 422)
                    from .billing_paddle import validate_checkout_url

                    validate_checkout_url(data.checkout_url)
                elif not data.smtp_host or not data.from_email:
                    raise Problem("mail_settings_required", "请填写邮件主机和发件地址", 422)
            config["credentials_configured"] = all(bool(private.get(k)) for k in KEYS[kind])
            row.config, row.enabled, row.key_id = config, data.enabled, vault.key_id
            row.nonce = secrets.token_bytes(12)
            row.ciphertext = AESGCM(encryption_key).encrypt(
                row.nonce,
                json.dumps(private).encode(),
                aad("service-integration", row.id, row.vault_id, row.key_id),
            )
            row.version += 1
            row.updated_at = now()
            db.add(row)
            db.flush()
            audit(db, actor, "billing.integration_saved", kind, enabled=row.enabled, version=row.version)
            return public(row)

        return idempotent(
            db, actor, "integration_save", {"kind": kind, **data.model_dump()}, request_key, execute
        )
