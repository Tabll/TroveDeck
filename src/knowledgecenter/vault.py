import base64
import hashlib
import json
import os
import secrets
import stat
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import ConfigDict, Field
from sqlalchemy import func, select, text

from .actions import Empty, Input, Page, action
from .common import Problem, audit, expected, fields
from .config import settings
from .models import KeySlot, RecoveryDelivery, SecretItem, SecretVersion, Vault, now, uid


def aad(*parts):
    return json.dumps(["kc-vault-v1", *parts], ensure_ascii=False, separators=(",", ":")).encode()


def encoded(value):
    return base64.urlsafe_b64encode(value).decode()


def decoded(value):
    result = base64.b64decode(value, altchars=b"-_", validate=True)
    if len(result) != 32:
        raise ValueError("invalid key size")
    return result


def read_machine():
    path = settings().vault_machine_key_file
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o027 or info.st_size > 4096:
                raise ValueError("unsafe key file")
            with os.fdopen(descriptor, "r", closefd=False) as stream:
                content = json.load(stream)
        finally:
            os.close(descriptor)
        if content.get("format_version") != 1:
            raise ValueError("unsupported key version")
        return content["machine_key_id"], decoded(content["key"])
    except (OSError, ValueError, KeyError):
        raise Problem("vault_key_unavailable", "凭据机器密钥不可用，请检查受限密钥文件", 503) from None


def save_private(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        out.flush()
        os.fsync(out.fileno())


def wrap_slot(vault, key, kind, wrapping_id, wrapping_key):
    slot_id, nonce = uid(), secrets.token_bytes(12)
    payload = AESGCM(wrapping_key).encrypt(
        nonce, key, aad("slot", vault.id, vault.key_id, slot_id, kind, wrapping_id)
    )
    return KeySlot(
        id=slot_id,
        vault_id=vault.id,
        key_id=vault.key_id,
        kind=kind,
        wrapping_key_id=wrapping_id,
        nonce=nonce,
        ciphertext=payload,
    )


def initialization_lock(db, owner_id):
    # The vault role cannot lock public.users. Serialize CLI, registration and login here.
    lock = int.from_bytes(hashlib.sha256(("kc-vault-owner:" + owner_id).encode()).digest()[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": lock})


def initialize(db, owner_id, recovery_file):
    initialization_lock(db, owner_id)
    if db.scalar(select(Vault).where(Vault.owner_id == owner_id)):
        raise Problem("vault_exists", "保险库已经初始化", 409)
    machine_id, machine = read_machine()
    vk, recovery = secrets.token_bytes(32), secrets.token_bytes(32)
    row = Vault(id=uid(), owner_id=owner_id, key_id=uid())
    recovery_id = uid()
    # Persist recovery material before committing encrypted data; never overwrite an existing file.
    save_private(
        Path(recovery_file),
        {
            "format_version": 1,
            "vault_id": row.id,
            "key_id": row.key_id,
            "recovery_key_id": recovery_id,
            "key": encoded(recovery),
        },
    )
    db.add(row)
    db.flush()
    db.add(wrap_slot(row, vk, "machine", machine_id, machine))
    db.add(wrap_slot(row, vk, "recovery", recovery_id, recovery))
    return row.id


def ensure_initialized(db, owner_id):
    """Run only after the account transaction commits; retries preserve all keys."""
    initialization_lock(db, owner_id)
    existing = db.scalar(select(Vault).where(Vault.owner_id == owner_id))
    if existing:
        return recovery_status(db, existing)
    if settings().environment == "restore":
        raise Problem("vault_restore_required", "恢复环境不能自动创建新的保险库", 409)
    machine_id, machine = read_machine()
    key, recovery = secrets.token_bytes(32), secrets.token_bytes(32)
    row = Vault(id=uid(), owner_id=owner_id, key_id=uid())
    delivery = RecoveryDelivery(id=uid(), vault_id=row.id, key_id=row.key_id,
                                recovery_key_id=uid(), nonce=secrets.token_bytes(12))
    delivery.ciphertext = AESGCM(key).encrypt(delivery.nonce, recovery,
        aad("recovery-delivery", row.id, owner_id, delivery.id, delivery.key_id, delivery.recovery_key_id))
    db.add(row)
    db.flush()
    db.add_all([wrap_slot(row, key, "machine", machine_id, machine),
                wrap_slot(row, key, "recovery", delivery.recovery_key_id, recovery), delivery])
    from .common import Actor
    audit(db, Actor(owner_id, "user:" + owner_id), "vault.initialized", row.id, automatic=True)
    db.flush()
    return recovery_status(db, row)


def recovery_status(db, vault):
    delivery = db.scalar(select(RecoveryDelivery).where(RecoveryDelivery.vault_id == vault.id))
    if not delivery:
        return {"state": "external"}
    return {"state": "saved" if delivery.confirmed_at else "pending", "delivery_id": delivery.id,
            "downloaded_at": fields(delivery, "downloaded_at")["downloaded_at"],
            "confirmed_at": fields(delivery, "confirmed_at")["confirmed_at"]}


def get_vault(db, actor, *, lock=False):
    query = select(Vault).where(Vault.owner_id == actor.user_id)
    vault = db.scalar(query.with_for_update() if lock else query)
    if not vault:
        raise Problem("vault_not_initialized", "保险库正在准备，请重新登录后重试", 409)
    return vault


def unlock(db, vault, key_id=None):
    if vault.suspended:
        raise Problem("vault_suspended", "凭据服务已紧急暂停，需要本人明确恢复", 423)
    machine_id, machine = read_machine()
    slot = db.scalar(
        select(KeySlot).where(
            KeySlot.vault_id == vault.id,
            KeySlot.key_id == (key_id or vault.key_id),
            KeySlot.kind == "machine",
            KeySlot.wrapping_key_id == machine_id,
        )
    )
    if not slot:
        raise Problem("vault_key_mismatch", "机器密钥与保险库不匹配", 503)
    try:
        return AESGCM(machine).decrypt(
            slot.nonce,
            slot.ciphertext,
            aad("slot", vault.id, slot.key_id, slot.id, slot.kind, slot.wrapping_key_id),
        )
    except InvalidTag:
        raise Problem("vault_integrity_error", "保险库认证失败，未返回秘密", 503) from None


def metadata(item):
    return fields(item, "id", "vault_id", "name", "kind", "category", "hint", "version", "updated_at")


def authorize(actor, permission, vault_id, secret_id=None):
    allowed = actor.allowed(permission)
    actor.check(permission, secret_id if secret_id and secret_id in allowed else vault_id)


def get_secret(db, actor, secret_id, permission="secrets:metadata:read", *, lock=False):
    query = (
        select(SecretItem)
        .join(Vault)
        .where(SecretItem.id == secret_id, Vault.owner_id == actor.user_id, SecretItem.deleted_at.is_(None))
    )
    item = db.scalar(query.with_for_update(of=SecretItem) if lock else query)
    if not item:
        raise Problem("not_found", "凭据不存在", 404)
    authorize(actor, permission, item.vault_id, item.id)
    return item


def encrypt_version(db, actor, item, body):
    vault = get_vault(db, actor, lock=True)
    key = unlock(db, vault)
    wrapped_count = db.scalar(
        select(func.count()).select_from(SecretVersion).where(SecretVersion.key_id == vault.key_id)
    )
    if wrapped_count >= 1000000:
        raise Problem("key_rotation_required", "主密钥需轮换后才能继续写入", 409)
    plain = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    if len(plain) > 65536:
        raise Problem("secret_too_large", "单条秘密最多 64 KiB", 413)
    dek, nonce, wrap_nonce = secrets.token_bytes(32), secrets.token_bytes(12), secrets.token_bytes(12)
    while db.scalar(
        select(SecretVersion.id).where(
            SecretVersion.key_id == vault.key_id, SecretVersion.wrap_nonce == wrap_nonce
        )
    ):
        wrap_nonce = secrets.token_bytes(12)
    identity = (vault.id, actor.user_id, item.id, item.version)
    row = SecretVersion(
        secret_id=item.id,
        version=item.version,
        key_id=vault.key_id,
        nonce=nonce,
        ciphertext=AESGCM(dek).encrypt(nonce, plain, aad("body", *identity)),
        wrap_nonce=wrap_nonce,
        wrapped_dek=AESGCM(key).encrypt(wrap_nonce, dek, aad("dek", *identity, vault.key_id)),
    )
    db.add(row)


class SecretInput(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    name: str = Field(min_length=1, max_length=150)
    kind: str = Field(default="login", max_length=32)
    category: str = Field(default="个人", max_length=100)
    hint: str = Field(default="", max_length=100)
    username: str = Field(default="", max_length=2000)
    password: str = Field(default="", max_length=50000)
    url: str = Field(default="", max_length=2000)
    notes: str = Field(default="", max_length=50000)


class SecretID(Input):
    secret_id: str


class SecretEdit(SecretInput, SecretID):
    expected_version: int = Field(ge=1)


class SecretDelete(SecretID):
    expected_version: int = Field(ge=1)


class SecretFilter(Page):
    query: str = Field(default="", max_length=150)


class Pause(Input):
    suspended: bool


@action("secrets_status", Empty, "secrets:metadata:read", mcp=False)
def status(db, actor, data):
    vault = db.scalar(select(Vault).where(Vault.owner_id == actor.user_id))
    if not vault:
        return {"initialized": False, "unlocked": False, "suspended": False}
    try:
        unlock(db, vault)
        available, reason = True, None
    except Problem as error:
        available, reason = False, error.code
    return {
        "initialized": True,
        "unlocked": available,
        "suspended": vault.suspended,
        "reason": reason,
        "vault_id": vault.id,
        "automatic": True,
        "authorization_version": vault.authorization_version,
        "recovery": recovery_status(db, vault),
    }


@action(
    "secrets_find_entries",
    SecretFilter,
    "secrets:metadata:read",
    description="只检索单独授权的凭据目录，不读取秘密内容",
)
def search(db, actor, data):
    query = (
        select(SecretItem).join(Vault).where(Vault.owner_id == actor.user_id, SecretItem.deleted_at.is_(None))
    )
    allowed = actor.allowed("secrets:metadata:read")
    if "*" not in allowed:
        query = query.where(SecretItem.id.in_(allowed) | SecretItem.vault_id.in_(allowed))
    if data.query:
        query = query.where(
            SecretItem.name.contains(data.query, autoescape=True)
            | SecretItem.category.contains(data.query, autoescape=True)
        )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    return {
        "items": [
            metadata(x)
            for x in db.scalars(
                query.order_by(SecretItem.updated_at.desc()).offset(data.offset).limit(data.limit)
            )
        ],
        "total": total,
    }


@action(
    "secrets_get_metadata",
    SecretID,
    "secrets:metadata:read",
    description="读取获准凭据条目的名称、分类和提示，不返回密文或明文",
)
def get_metadata(db, actor, data):
    return metadata(get_secret(db, actor, data.secret_id))


@action("secrets_create", SecretInput, "secrets:write", write=True, mcp=False)
def create(db, actor, data):
    actor.human()
    vault = get_vault(db, actor)
    authorize(actor, "secrets:write", vault.id)
    item = SecretItem(vault_id=vault.id, **data.model_dump(include={"name", "kind", "category", "hint"}))
    db.add(item)
    db.flush()
    encrypt_version(db, actor, item, data.model_dump(include={"username", "password", "url", "notes"}))
    audit(db, actor, "secrets.created", item.id, version=item.version)
    return metadata(item)


@action("secrets_update", SecretEdit, "secrets:write", write=True, mcp=False)
def update(db, actor, data):
    actor.human()
    item = get_secret(db, actor, data.secret_id, "secrets:write", lock=True)
    expected(item, data.expected_version)
    for name in ["name", "kind", "category", "hint"]:
        setattr(item, name, getattr(data, name))
    item.version, item.updated_at = item.version + 1, now()
    encrypt_version(db, actor, item, data.model_dump(include={"username", "password", "url", "notes"}))
    audit(db, actor, "secrets.updated", item.id, version=item.version)
    return metadata(item)


@action("secrets_view", SecretID, "secrets:reveal", mcp=False)
def view(db, actor, data):
    actor.human()
    item = get_secret(db, actor, data.secret_id, "secrets:reveal")
    vault = get_vault(db, actor)
    version = db.scalar(
        select(SecretVersion).where(SecretVersion.secret_id == item.id, SecretVersion.version == item.version)
    )
    key = unlock(db, vault, version.key_id)
    identity = (vault.id, actor.user_id, item.id, item.version)
    try:
        dek = AESGCM(key).decrypt(
            version.wrap_nonce, version.wrapped_dek, aad("dek", *identity, version.key_id)
        )
        body = json.loads(AESGCM(dek).decrypt(version.nonce, version.ciphertext, aad("body", *identity)))
    except (InvalidTag, ValueError):
        raise Problem("vault_integrity_error", "凭据完整性校验失败，未返回秘密", 503) from None
    audit(db, actor, "secrets.viewed", item.id, version=item.version)
    return {**metadata(item), **body}


@action("secrets_delete", SecretDelete, "secrets:write", write=True, mcp=False)
def delete(db, actor, data):
    actor.human()
    item = get_secret(db, actor, data.secret_id, "secrets:write", lock=True)
    expected(item, data.expected_version)
    unlock(db, get_vault(db, actor))
    item.deleted_at, item.updated_at, item.version = now(), now(), item.version + 1
    audit(db, actor, "secrets.deleted", item.id, version=item.version)
    return {"id": item.id, "version": item.version, "deleted": True}


@action("secrets_suspend", Pause, "secrets:write", write=True, mcp=False)
def suspend(db, actor, data):
    actor.human()
    vault = get_vault(db, actor, lock=True)
    authorize(actor, "secrets:write", vault.id)
    vault.suspended = data.suspended
    vault.authorization_version += 1
    if not data.suspended:
        unlock(db, vault)
    audit(db, actor, "secrets.suspended" if data.suspended else "secrets.resumed", vault.id)
    return {"suspended": vault.suspended, "authorization_version": vault.authorization_version}
