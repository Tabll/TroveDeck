"""Verified email recovery with single-use challenges and encrypted, bounded mail delivery."""

import ipaddress
import json
import re
import secrets
import smtplib
import socket
import ssl
from datetime import timedelta
from email.message import EmailMessage

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import delete, select

from . import auth, integrations
from .billing import lock
from .common import Actor, Problem, audit, digest, fields
from .config import settings
from .db import transaction
from .models import (
    AccountChallenge,
    AccountContact,
    Client,
    MailDelivery,
    PublicRateLimit,
    User,
    WebSession,
    now,
    uid,
)
from .vault import read_machine


def email_address(value):
    value = value.strip().casefold()
    if len(value) > 254 or not re.fullmatch(
        r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}", value
    ):
        raise Problem("invalid_email", "请输入有效邮箱地址", 422)
    return value


def throttle(key, maximum, seconds):
    # Separate transaction intentionally retains attempts even when the request fails.
    with transaction() as db:
        key = digest("account-rate:" + key)
        lock(db, key)
        row = db.get(PublicRateLimit, key)
        if row is None:
            row = PublicRateLimit(key=key, window_start=now(), count=0)
            db.add(row)
        if now() - row.window_start >= timedelta(seconds=seconds):
            row.window_start, row.count = now(), 0
        if row.count >= maximum:
            return False
        row.count += 1
        return True


def protect(payload, identity):
    _, machine = read_machine()
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"kc-recovery-mail-v1").derive(machine)
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, json.dumps(payload).encode(), identity.encode())


def unprotect(payload, identity):
    _, machine = read_machine()
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"kc-recovery-mail-v1").derive(machine)
    return json.loads(AESGCM(key).decrypt(payload[:12], payload[12:], identity.encode()))


def verify_password(user, password):
    try:
        with auth.kdf_lock:
            auth.hasher.verify(user.password_hash, password)
    except auth.VerificationError:
        raise Problem("password_incorrect", "当前密码不正确", 403) from None


def issue(db, user, email, purpose):
    token, moment = secrets.token_urlsafe(32), now()
    # A replacement challenge invalidates older messages, even if they arrive late.
    for old in db.scalars(
        select(AccountChallenge).where(
            AccountChallenge.owner_id == user.id,
            AccountChallenge.purpose == purpose,
            AccountChallenge.used_at.is_(None),
        )
    ):
        old.used_at = moment
    challenge = AccountChallenge(
        id=digest(token),
        owner_id=user.id,
        purpose=purpose,
        email=email,
        password_fingerprint=digest(user.password_hash),
        expires_at=moment + timedelta(minutes=20),
    )
    db.add(challenge)
    db.flush()
    delivery = MailDelivery(id=uid(), owner_id=user.id, challenge_id=challenge.id)
    # Fragment keeps recovery tokens out of reverse proxy access logs and HTTP Referer.
    url = settings().public_base_url.rstrip("/") + "/app/recover#" + purpose + ":" + token
    delivery.payload = protect({"to": email, "purpose": purpose, "url": url}, delivery.id)
    db.add(delivery)


def contact(db, owner_id):
    row = db.get(AccountContact, owner_id)
    return (
        fields(row, "email", "verified_at", "version")
        if row
        else {"email": None, "verified_at": None, "version": 0}
    )


def bind(db, actor, email, password, version):
    user = db.scalar(select(User).where(User.id == actor.user_id).with_for_update())
    verify_password(user, password)
    current = db.get(AccountContact, user.id)
    if version != (current.version if current else 0):
        raise Problem("version_conflict", "邮箱设置已改变，请刷新", 409)
    # Mail connection is tested outside the account transaction by the caller.
    email = email_address(email)
    issue(db, user, email, "verify")
    audit(db, actor, "auth.email_verification_requested", user.id)
    return {"accepted": True, "message": "验证邮件已排队，请打开邮箱中的链接完成绑定。"}


def request_reset(email, address):
    generic = {
        "accepted": True,
        "message": "如果此邮箱已验证且账户可用，我们会发送找回邮件。请稍后检查收件箱。",
    }
    email = email_address(email)
    allowed = (
        throttle("reset-ip:" + address, 10, 900)
        and throttle("reset-mail:" + email, 3, 900)
        and throttle("mail-global", 200, 86400)
    )
    if not allowed or settings().environment == "restore":
        return generic
    try:
        integrations.get("mail")
    except Problem:
        return generic
    with transaction() as db:
        row = db.scalar(
            select(AccountContact).where(
                AccountContact.email == email, AccountContact.verified_at.is_not(None)
            )
        )
        if row:
            user = db.scalar(select(User).where(User.id == row.owner_id).with_for_update())
            if user and not user.disabled_at:
                issue(db, user, email, "reset")
                audit(
                    db, Actor(user.id, "system:recovery", kind="system"), "auth.recovery_requested", user.id
                )
    return generic


def consume(token, *, password=None, purpose):
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境禁止账户找回", 409)
    invalid = Problem("recovery_link_invalid", "此链接已失效或已使用，请重新申请", 422)
    with transaction() as db:
        challenge = db.get(AccountChallenge, digest(token))
        if not challenge:
            raise invalid
        # All issuance/consumption takes the user lock first to avoid lock-order inversion.
        user = db.scalar(select(User).where(User.id == challenge.owner_id).with_for_update())
        db.refresh(challenge)
        if (
            user.disabled_at
            or challenge.purpose != purpose
            or challenge.used_at
            or challenge.expires_at <= now()
            or challenge.password_fingerprint != digest(user.password_hash)
        ):
            raise invalid
        if purpose == "verify":
            lock(db, "email:" + challenge.email)
            other = db.scalar(
                select(AccountContact).where(
                    AccountContact.email == challenge.email, AccountContact.owner_id != user.id
                )
            )
            if other:
                raise Problem("email_unavailable", "此邮箱不能用于当前账户，请绑定其他邮箱", 409)
            row = db.get(AccountContact, user.id)
            if not row:
                row = AccountContact(owner_id=user.id, version=0)
                db.add(row)
            row.email, row.verified_at, row.version = challenge.email, now(), row.version + 1
            # Previously issued reset links for an old email cannot change the account.
            for old in db.scalars(
                select(AccountChallenge).where(
                    AccountChallenge.owner_id == user.id, AccountChallenge.purpose == "reset"
                )
            ):
                old.used_at = now()
            action = "auth.email_verified"
        else:
            current = db.get(AccountContact, user.id)
            if not current or current.email != challenge.email or not current.verified_at:
                raise invalid
            user.password_hash = auth.hash_password(password)
            db.execute(delete(WebSession).where(WebSession.user_id == user.id))
            for client in db.scalars(
                select(Client).where(Client.user_id == user.id, Client.revoked_at.is_(None))
            ):
                client.revoked_at = now()
            for old in db.scalars(
                select(AccountChallenge).where(
                    AccountChallenge.owner_id == user.id, AccountChallenge.used_at.is_(None)
                )
            ):
                old.used_at = now()
            # Revokes queued in-app assistant approvals alongside browser/MCP sessions.
            from .models import AssistantRun

            for run in db.scalars(
                select(AssistantRun).where(
                    AssistantRun.owner_id == user.id,
                    AssistantRun.state.in_(["queued", "running", "awaiting_approval"]),
                )
            ):
                run.cancel_requested = True
            action = "auth.password_recovered"
        challenge.used_at = now()
        audit(db, Actor(user.id, "system:recovery", kind="system"), action, user.id)
    return {"ok": True, "login_required": purpose == "reset"}


def send_message(config, payload, identity):
    # Resolve and pin a public SMTP address; TLS still verifies the configured hostname.
    records = socket.getaddrinfo(config["smtp_host"], config["smtp_port"], 0, socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses):
        raise Problem("smtp_address_rejected", "邮件主机必须为公网 SMTP 服务", 422)
    address, host, port = str(addresses[0]), config["smtp_host"], config["smtp_port"]
    context = ssl.create_default_context()

    class PinnedSMTP(smtplib.SMTP):
        def _get_socket(self, ignored_host, ignored_port, timeout):
            sock = socket.create_connection((address, port), timeout=timeout)
            return context.wrap_socket(sock, server_hostname=host) if port == 465 else sock

    message = EmailMessage()
    message["From"], message["To"] = config["from_email"], payload["to"]
    message["Subject"] = "KnowledgeCenter · " + ("验证邮箱" if payload["purpose"] == "verify" else "找回账户")
    message["Message-ID"] = "<" + identity + "@" + config["from_email"].split("@", 1)[1] + ">"
    message.set_content(
        "请打开下面的链接完成"
        + ("邮箱验证" if payload["purpose"] == "verify" else "密码重置")
        + "，链接 20 分钟内有效且仅能使用一次。\n\n"
        + payload["url"]
        + "\n\n如果不是你本人操作，请忽略此邮件。请勿转发此链接。"
    )
    with PinnedSMTP(host, port, timeout=15) as smtp:
        smtp.ehlo()
        if port == 587:
            smtp.starttls(context=context)
            smtp.ehlo()
        if config.get("smtp_username"):
            smtp.login(config["smtp_username"], config["smtp_password"])
        smtp.send_message(message)


def deliver_one():
    if settings().environment in {"test", "restore"}:
        return False
    with transaction() as db:
        row = db.scalar(
            select(MailDelivery)
            .where(MailDelivery.state == "queued")
            .order_by(MailDelivery.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if not row:
            return False
        challenge = db.get(AccountChallenge, row.challenge_id) if row.challenge_id else None
        if not challenge or challenge.used_at or challenge.expires_at <= now():
            row.state, row.payload = "expired", None
            return True
        identity, payload = row.id, row.payload
        row.state = "sending"
    # An ambiguous SMTP send is never automatically retried. User can request a new link.
    state, code = "sent", None
    try:
        send_message(integrations.get("mail"), unprotect(payload, identity), identity)
    except Exception:
        state, code = "unknown", "mail_delivery_unconfirmed"
    with transaction() as db:
        row = db.get(MailDelivery, identity)
        if row.state == "sending":
            row.state, row.error_code, row.sent_at, row.payload = (
                state,
                code,
                now() if state == "sent" else None,
                None,
            )
    return True
