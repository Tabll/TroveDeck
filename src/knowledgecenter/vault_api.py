"""Owner-only recovery handoff. Never cache key material in generic action results."""

import json
from typing import Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import ConfigDict, Field
from sqlalchemy import select

from . import auth, vault
from .actions import Input
from .common import Problem, audit, digest
from .db import transaction
from .models import RecoveryDelivery, User, now

router = APIRouter(prefix="/api/v1/vault/recovery")


class DownloadInput(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    delivery_id: UUID
    current_password: str = Field(min_length=1, max_length=512)


class ConfirmInput(Input):
    delivery_id: UUID
    saved: Literal[True]


def owner(db, request):
    from .app import actor_for
    actor = actor_for(db, request, write=True)
    # No client, delegated assistant or administrator override.
    if actor.kind != "human":
        raise Problem("human_required", "恢复文件只能由本人下载", 403)
    # Compatible with the vault connection's FK key-share checks. Concurrent account
    # disabling/password changes wait until this handoff finishes.
    user = db.scalar(select(User).where(User.id == actor.user_id)
                     .with_for_update(key_share=True).execution_options(populate_existing=True))
    if user.disabled_at:
        raise Problem("account_disabled", "账户已停用", 403)
    return actor, user


def delivery_for(db, actor, delivery_id):
    row = vault.get_vault(db, actor, lock=True)
    delivery = db.scalar(select(RecoveryDelivery).where(
        RecoveryDelivery.vault_id == row.id, RecoveryDelivery.id == str(delivery_id)))
    if not delivery:
        raise Problem("not_found", "恢复文件不存在或不属于此账户", 404)
    return row, delivery


@router.post("/download")
def download(request: Request, data: DownloadInput):
    with transaction() as public_db:
        actor, user = owner(public_db, request)
        auth.rate_limit("vault-recovery:" + actor.id)
        try:
            with auth.kdf_lock:
                auth.hasher.verify(user.password_hash, data.current_password)
        except auth.VerificationError:
            raise Problem("password_incorrect", "当前密码不正确", 403) from None
        with transaction(vault=True) as db:
            row, delivery = delivery_for(db, actor, data.delivery_id)
            if delivery.confirmed_at:
                raise Problem("recovery_already_saved", "恢复材料已确认保存，请使用你离线保管的文件", 409)
            key = vault.unlock(db, row, delivery.key_id)
            try:
                recovery = AESGCM(key).decrypt(delivery.nonce, delivery.ciphertext,
                    vault.aad("recovery-delivery", row.id, actor.user_id, delivery.id,
                              delivery.key_id, delivery.recovery_key_id))
                if len(recovery) != 32:
                    raise InvalidTag
            except InvalidTag:
                raise Problem("vault_integrity_error", "恢复材料认证失败，未返回文件", 503) from None
            payload = {"format_version": 1, "vault_id": row.id, "key_id": delivery.key_id,
                       "recovery_key_id": delivery.recovery_key_id, "key": vault.encoded(recovery)}
            delivery.downloaded_at = now()
            delivery.downloaded_session = digest(request.cookies["kc_session"])
            audit(db, actor, "vault.recovery_downloaded", row.id, delivery_id=delivery.id)
            filename = "knowledgecenter-vault-recovery-" + row.id + ".json"
    return Response(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                 "Cache-Control": "no-store, private", "Pragma": "no-cache"})


@router.post("/confirm")
def confirm(request: Request, data: ConfirmInput):
    with transaction() as public_db:
        actor, _ = owner(public_db, request)
        with transaction(vault=True) as db:
            row, delivery = delivery_for(db, actor, data.delivery_id)
            # Intrinsically idempotent by immutable delivery ID. No secret-bearing cache.
            if not delivery.confirmed_at:
                if not delivery.downloaded_at or delivery.downloaded_session != digest(request.cookies["kc_session"]):
                    raise Problem("download_required", "请先在当前登录会话下载恢复文件，再确认已安全保存", 409)
                vault.unlock(db, row)
                delivery.nonce = delivery.ciphertext = delivery.downloaded_session = None
                delivery.confirmed_at = now()
                audit(db, actor, "vault.recovery_confirmed", row.id, delivery_id=delivery.id)
            return vault.recovery_status(db, row)
