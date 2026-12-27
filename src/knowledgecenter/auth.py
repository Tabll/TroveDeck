import ipaddress
import secrets
import threading
import time
from collections import OrderedDict, deque
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import select

from .common import Actor, Problem, audit, digest
from .config import settings
from .models import Client, User, WebSession, now

hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1)
kdf_lock = threading.Lock()
attempts: OrderedDict[str, deque] = OrderedDict()
attempt_lock = threading.Lock()
MAX_ATTEMPT_KEYS = 10000
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(32))
PERMISSIONS = {
    "kb:read",
    "kb:write",
    "kb:structure",
    "kb:propose",
    "finance:read",
    "finance:write",
    "todo:read",
    "todo:write",
    "todo:execute",
    "secrets:metadata:read",
}


def _parse_ip(raw: str):
    try:
        addr = ipaddress.ip_address(raw.strip())
    except ValueError:
        return None
    return addr.ipv4_mapped or addr if isinstance(addr, ipaddress.IPv6Address) else addr


def client_ip(request) -> str:
    """Resolve the real client IP only when the direct peer is an explicitly trusted proxy."""
    peer = request.client.host if request and request.client and request.client.host else "unknown"
    networks = settings().trusted_proxy_networks
    if not networks:
        return peer
    peer_ip = _parse_ip(peer)
    if peer_ip is None:
        return peer
    if not any(peer_ip in net for net in networks):
        return peer_ip.compressed
    last_trusted = None
    xff = request.headers.get("x-forwarded-for", "")
    if xff and len(xff) <= 2048:
        parts = [part.strip() for part in xff.split(",")]
        for token in reversed(parts[-32:]):
            candidate = _parse_ip(token)
            if candidate is None:
                break
            if not any(candidate in net for net in networks):
                return candidate.compressed
            last_trusted = candidate
    real_ip = _parse_ip(request.headers.get("x-real-ip", ""))
    if real_ip is not None and not any(real_ip in net for net in networks):
        return real_ip.compressed
    return (last_trusted or peer_ip).compressed


def hash_password(password):
    if not 12 <= len(password) <= 512:
        raise Problem("password_length", "密码需为 12–512 个字符", 422)
    with kdf_lock:
        return hasher.hash(password)


def rate_limit(key, maximum=10, seconds=900, *, buckets=None):
    # Keep unrelated windows separate so expiry and eviction cannot weaken login protection.
    buckets = attempts if buckets is None else buckets
    with attempt_lock:
        current = time.monotonic()
        if key not in buckets and len(buckets) >= MAX_ATTEMPT_KEYS:
            for old_key in list(buckets):
                if not buckets[old_key] or buckets[old_key][-1] < current - seconds:
                    buckets.pop(old_key, None)
            while len(buckets) >= MAX_ATTEMPT_KEYS:
                buckets.popitem(last=False)
        bucket = buckets.get(key)
        if bucket is None:
            bucket = deque()
            buckets[key] = bucket
        else:
            buckets.move_to_end(key)
        while bucket and bucket[0] < current - seconds:
            bucket.popleft()
        if len(bucket) >= maximum:
            raise Problem("rate_limited", "尝试次数过多，请稍后重试", 429)
        bucket.append(current)


def login(db, username, password, address):
    rate_limit("ip:" + address)
    rate_limit("name:" + username.casefold())
    user = db.scalar(select(User).where(User.username == username))
    valid = False
    try:
        with kdf_lock:
            valid = hasher.verify(user.password_hash if user else DUMMY_HASH, password)
    except VerificationError:
        pass
    if not user or not valid:
        raise Problem("login_failed", "用户名或密码不正确", 401)
    if user.disabled_at:
        raise Problem("account_disabled", "账户已停用，请联系管理员", 403)
    user.last_login_at = now()
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    db.add(
        WebSession(
            id=digest(token),
            user_id=user.id,
            csrf_hash=digest(csrf),
            expires_at=now() + timedelta(hours=settings().session_hours),
        )
    )
    actor = Actor(user.id, "user:" + user.id, admin=user.is_admin, timezone=user.timezone)
    audit(db, actor, "auth.login", user.id)
    return actor, token, csrf


def session_actor(db, token, csrf=None, write=False):
    if not token:
        raise Problem("unauthenticated", "请先登录", 401)
    session = db.get(WebSession, digest(token))
    if not session or session.expires_at <= now():
        raise Problem("unauthenticated", "会话已过期，请重新登录", 401)
    if write and (not csrf or not secrets.compare_digest(session.csrf_hash, digest(csrf))):
        raise Problem("csrf_failed", "页面校验已失效，请刷新后重试", 403)
    from .membership import active_account
    user = active_account(db, session.user_id)
    return Actor(user.id, "user:" + user.id, admin=user.is_admin, timezone=user.timezone)


def token_actor(db, token):
    if not token:
        raise Problem("unauthenticated", "缺少客户端令牌", 401)
    client = db.scalar(select(Client).where(Client.token_hash == digest(token)))
    if not client or client.revoked_at or client.expires_at <= now():
        raise Problem("unauthenticated", "客户端令牌无效或已过期", 401)
    from .membership import active_account
    user = active_account(db, client.user_id)
    return Actor(user.id, "client:" + client.id, kind="ai", scopes=client.scopes, timezone=user.timezone)
