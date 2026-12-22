import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select, text

from .models import Audit, Idempotency


class Problem(Exception):
    def __init__(self, code: str, message: str, status: int = 400, **details):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


@dataclass
class Actor:
    user_id: str
    id: str
    kind: str = "human"
    scopes: dict = field(default_factory=dict)
    admin: bool = False
    timezone: str = "Asia/Shanghai"
    checked: list = field(default_factory=list)
    # Set only by the builtin assistant after its durable tool/approval gate.
    delegated_action: str | None = None
    # Additional restriction set by the builtin assistant, never by tool arguments.
    document_scope: dict | None = None

    def allowed(self, permission: str) -> list[str]:
        return ["*"] if self.kind == "human" else self.scopes.get(permission, [])

    def check(self, permission: str, resource: str = "*"):
        allowed = self.allowed(permission)
        if "*" not in allowed and resource not in allowed:
            raise Problem("forbidden", "没有此操作的权限", 403)
        self.checked.append([permission, resource])

    def human(self):
        if self.kind != "human" and not (self.kind == "assistant" and self.delegated_action):
            raise Problem("human_required", "此操作需要网页登录会话", 403)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def json_value(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    return value


def fields(row, *names):
    return {key: json_value(getattr(row, key)) for key in names}


def scope_query(query, column, actor: Actor, permission: str):
    allowed = actor.allowed(permission)
    return query if "*" in allowed else query.where(column.in_(allowed))


def expected(row, version):
    if version is None:
        raise Problem("version_required", "需要提供当前版本", 422)
    if row.version != version:
        raise Problem(
            "version_conflict", "内容已被其他客户端更新，请刷新后再试", 409, current_version=row.version
        )


def audit(db, actor, action, object_id=None, **details):
    db.add(
        Audit(owner_id=actor.user_id, actor_id=actor.id, action=action, object_id=object_id, details=details)
    )


def idempotent(db, actor, action, payload, key, execute):
    if not key or len(key) > 128:
        raise Problem("idempotency_required", "写入需要不超过 128 字符的幂等键", 422)
    canonical = json.dumps([action, payload], sort_keys=True, ensure_ascii=False, default=json_value)
    if action in {"auth_register", "secrets_create", "secrets_update", "assistant_connection_save", "storage_connection_save", "assistant.memory_save", "assistant.context_save", "integration_save", "auth.email_bind"}:
        # A public idempotency hash must not become a fast offline password verifier.
        from .vault import read_machine

        _, machine = read_machine()
        fingerprint = hmac.new(
            machine, b"kc-idempotency-v1:" + canonical.encode(), hashlib.sha256
        ).hexdigest()
    else:
        fingerprint = digest(canonical)
    lock = int.from_bytes(hashlib.sha256((actor.id + ":" + key).encode()).digest()[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": lock})
    old = db.scalar(select(Idempotency).where(Idempotency.actor_id == actor.id, Idempotency.key == key))
    if old:
        if old.fingerprint != fingerprint:
            raise Problem("idempotency_conflict", "相同幂等键已用于不同请求", 409)
        for permission, resource in old.permissions:
            actor.check(permission, resource)
        return old.result
    actor.checked.clear()
    result = json_value(execute())
    db.flush()
    db.add(
        Idempotency(
            actor_id=actor.id,
            key=key,
            fingerprint=fingerprint,
            result=result,
            permissions=actor.checked.copy(),
        )
    )
    return result
