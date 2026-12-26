"""Whole-audio ASR. Audio remains in bounded request memory, never on disk."""

import asyncio
import hashlib
import struct
from contextlib import asynccontextmanager

import httpx
from sqlalchemy import select

from . import assistant_config as catalog
from . import error_reporting
from . import speech_metering as meter
from .assistant_network import pinned_transport, resolve_endpoint
from .common import Problem, audit
from .db import transaction
from .membership import active_account
from .models import AssistantConnection, SpeechCharge, now

MAX_BYTES = 44 + 120 * 16000 * 2
tasks = set()


def validate_audio(body, max_seconds=120):
    # The browser normalizes files/recordings to this unambiguous PCM envelope.
    # Reject metadata, appended payloads, compressed streams and forged durations.
    if len(body) < 46 or len(body) > MAX_BYTES:
        raise Problem("speech_audio_size", "音频为空或超过两分钟上限", 422)
    header = struct.unpack("<4sI4s4sIHHIIHH4sI", body[:44])
    size = len(body) - 44
    if header != (b"RIFF", len(body) - 8, b"WAVE", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", size) or size % 2:
        raise Problem("speech_audio_format", "请通过语音面板重新选择或录制音频，需转换为 16 kHz 单声道 PCM WAV", 422)
    duration_ms = (size * 1000 + 31999) // 32000
    if duration_ms > max_seconds * 1000:
        raise Problem("speech_audio_duration", f"单段音频不能超过 {max_seconds} 秒", 422)
    return duration_ms


def silence():
    size = 32000
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", size + 36, b"WAVE", b"fmt ", 16,
        1, 1, 16000, 32000, 2, 16, b"data", size) + bytes(size)


@asynccontextmanager
async def admission():
    task = asyncio.current_task()
    if len(tasks) >= 4:
        raise Problem("speech_busy", "语音识别正在处理其他请求，请稍后再试", 429)
    tasks.add(task)
    try:
        yield
    finally:
        tasks.discard(task)


def begin(actor, request_id, connection_id, version, body, *, test=False):
    from .config import settings
    if settings().environment == "restore":
        raise Problem("restore_mode", "恢复环境不发送语音识别请求", 403)
    duration_ms = validate_audio(body)
    fingerprint, purpose = hashlib.sha256(body).hexdigest(), "admin_test" if test else "assistant"
    with transaction() as db:
        meter.lock_budget(db)
        active_account(db, actor.user_id, lock=True)
        old = db.get(SpeechCharge, request_id, with_for_update=True)
        if old:
            if old.owner_id != actor.user_id:
                raise Problem("not_found", "识别记录不存在", 404)
            if (old.connection_id, old.connection_version, old.source_hash, old.purpose) != (connection_id, version, fingerprint, purpose):
                raise Problem("idempotency_conflict", "同一识别标识不能用于不同的音频或配置", 409)
            return None
        connection = catalog.get_connection(connection_id, version=version, actor=actor, manage=test, allow_disabled=test)
        if connection["kind"] != "speech":
            raise Problem("invalid_connection", "请选择语音识别连接", 422)
        validate_audio(body, connection["config"].get("asr_max_seconds", 120))
        meter.reserve(db, actor, connection, request_id, fingerprint, len(body), duration_ms, purpose=purpose)
        audit(db, actor, "speech.test" if test else "speech.recognize", request_id, duration_ms=duration_ms)
        return connection


def dispatch(request_id):
    with transaction() as db:
        meter.lock_budget(db)
        identity = db.get(SpeechCharge, request_id)
        user = active_account(db, identity.owner_id, lock=True)
        row = db.get(SpeechCharge, request_id, with_for_update=True, populate_existing=True)
        if row.state != "reserved" or row.dispatched_at:
            raise Problem("speech_already_dispatched", "此音频已处理，不会重复识别", 409)
        with transaction(vault=True) as secrets_db:
            config = secrets_db.scalar(select(AssistantConnection).where(AssistantConnection.id == row.connection_id).with_for_update(read=True))
            if not config or config.kind != "speech" or config.version != row.connection_version or (row.purpose != "admin_test" and not config.enabled):
                raise Problem("connection_changed", "语音连接已更新或停用，请重新选择", 409)
            if row.purpose == "admin_test" and not user.is_admin:
                raise Problem("admin_required", "测试权限已失效", 403)
            meter.check_budget(db, user, {"config": config.config}, row.reserved_seconds, purpose=row.purpose, exclude=row.id)
            row.dispatched_at = row.created_at = now()
            row.version += 1


async def transcribe(connection, request_id, body):
    settled = False
    try:
        async with asyncio.timeout(130):
            address = await resolve_endpoint(connection["endpoint"], connection["config"].get("allow_private", False))
            transport = pinned_transport(httpx, connection["endpoint"], address, limit=1024 * 1024)
            async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False,
                timeout=httpx.Timeout(120, connect=10), headers={"Accept-Encoding": "identity"}) as client:
                await asyncio.to_thread(dispatch, request_id)
                base = connection["endpoint"].rstrip("/")
                endpoint = base + ("/tools/asr" if base.endswith("/v1") else "/v1/tools/asr")
                response = await client.post(endpoint, files={"file": ("speech.wav", body, "audio/wav")},
                    headers={"Authorization": "Bearer " + connection["api_key"], "Accept": "application/json"})
                if response.status_code != 200:
                    # Explicit rejection is free; timeout/ambiguous server failures may have been processed.
                    rejected = response.status_code in {400, 401, 403, 404, 413, 415, 422, 429, 503}
                    await asyncio.to_thread(meter.settle, request_id, 0 if rejected else None,
                        status=response.status_code, error="provider_rejected" if rejected else "result_unknown")
                else:
                    raw = response.json()
                    if (not isinstance(raw, dict) or not isinstance(raw.get("text"), str) or len(raw["text"]) > 16000
                        or not isinstance(raw.get("request_id"), str) or not 1 <= len(raw["request_id"]) <= 200
                        or type(raw.get("duration_ms")) is not int or not 0 <= raw["duration_ms"] <= 120000):
                        raise ValueError("invalid ASR response")
                    seconds = (validate_audio(body) + 999) // 1000
                    await asyncio.to_thread(meter.settle, request_id, seconds, text_value=raw["text"], status=200,
                        provider_ms=raw["duration_ms"], provider_id=raw["request_id"])
                settled = True
    except asyncio.CancelledError:
        raise
    except Exception as error:
        error_reporting.capture(error, "speech")
    finally:
        if not settled:
            await asyncio.shield(asyncio.to_thread(meter.abort, request_id))


async def cleanup_loop():
    def clean():
        with transaction() as db:
            meter.cleanup(db)
    while True:
        await asyncio.to_thread(clean)
        await asyncio.sleep(60)


async def shutdown():
    running = list(tasks)
    for task in running:
        task.cancel()
    if running:
        await asyncio.gather(*running, return_exceptions=True)
