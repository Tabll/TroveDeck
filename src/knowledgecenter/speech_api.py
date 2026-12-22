"""Human-only speech input and administrator duration accounting."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import func, or_, select

from . import assistant_speech as speech
from . import speech_metering as meter
from .actions import Input
from .common import Problem
from .db import transaction
from .membership_api import identity, mutate
from .models import SpeechCharge, User, now

router = APIRouter(prefix="/api/v1")


async def begin_safely(*args, **kwargs):
    # A disconnected upload must not strand an undispatched reservation. Await the
    # short DB operation before releasing only the reservation this request created.
    task = asyncio.create_task(asyncio.to_thread(speech.begin, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        connection = await task
        if connection:
            await asyncio.shield(asyncio.to_thread(meter.abort, args[1]))
        raise


def owned(db, actor, request_id):
    row = db.get(SpeechCharge, str(request_id))
    if not row or row.owner_id != actor.user_id or row.purpose != "assistant":
        raise Problem("not_found", "识别记录不存在", 404)
    return row


def read_result(request, request_id, *, test=False):
    with transaction() as db:
        actor = identity(db, request, admin=test)
        row = db.get(SpeechCharge, str(request_id)) if test else owned(db, actor, request_id)
        if not row or row.owner_id != actor.user_id:
            raise Problem("not_found", "识别记录不存在", 404)
        return meter.public_charge(row, result=not test)


@router.get("/assistant/speech/recent")
def recent(request: Request):
    with transaction() as db:
        actor = identity(db, request)
        rows = db.scalars(select(SpeechCharge).where(SpeechCharge.owner_id == actor.user_id,
            SpeechCharge.purpose == "assistant", or_(SpeechCharge.result_expires_at > now(), SpeechCharge.state == "reserved"))
            .order_by(SpeechCharge.created_at.desc(), SpeechCharge.id.desc()).limit(10))
        return {"items": [meter.public_charge(row, result=True) for row in rows]}


@router.get("/assistant/speech/{request_id}")
def result(request: Request, request_id: UUID):
    return read_result(request, request_id)


@router.delete("/assistant/speech/{request_id}/result")
def clear_result(request: Request, request_id: UUID):
    with transaction() as db:
        actor = identity(db, request, write=True)
        row = owned(db, actor, request_id)
        if row.state == "reserved":
            raise Problem("speech_pending", "识别尚未结束，请稍后清除结果", 409)
        row.result_text = row.result_expires_at = None
        return {"cleared": True}


@router.put("/assistant/speech/{request_id}")
async def recognize(request: Request, request_id: UUID, connection_id: UUID, version: Annotated[int, Query(ge=1)]):
    with transaction() as db:
        actor = identity(db, request, write=True)
    if request.headers.get("content-type", "").split(";")[0] != "audio/wav":
        raise Problem("speech_audio_format", "请使用语音面板上传规范化音频", 415)
    async with speech.admission():
        body = bytearray()
        try:
            async with asyncio.timeout(30):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > speech.MAX_BYTES:
                        raise Problem("speech_audio_size", "音频超过两分钟上限", 413)
                    body.extend(chunk)
        except TimeoutError:
            raise Problem("speech_upload_timeout", "音频上传超时，尚未发送识别", 408) from None
        connection = await begin_safely(actor, str(request_id), str(connection_id), version, body)
        if connection:
            await speech.transcribe(connection, str(request_id), bytes(body))
        return read_result(request, request_id)


class TestInput(Input):
    request_id: UUID
    connection_id: UUID
    expected_version: int = Field(ge=1)


@router.post("/admin/speech/test")
async def test_connection(request: Request, data: TestInput):
    with transaction() as db:
        actor = identity(db, request, write=True, admin=True)
    async with speech.admission():
        body = speech.silence()
        connection = await begin_safely(actor, str(data.request_id), str(data.connection_id),
            data.expected_version, body, test=True)
        if connection:
            await speech.transcribe(connection, str(data.request_id), body)
        return read_result(request, data.request_id, test=True)


class ReconcileInput(Input):
    expected_version: int = Field(ge=1)
    charged_seconds: int = Field(ge=0, le=120)
    reason: str = Field(min_length=2, max_length=500)


@router.post("/admin/speech/charges/{request_id}/reconcile")
def reconcile(request: Request, request_id: UUID, data: ReconcileInput):
    with transaction() as db:
        actor = identity(db, request, write=True, admin=True)
        return mutate(db, request, actor, "speech_charge_reconcile", {"id": str(request_id), **data.model_dump()},
            lambda: meter.adjust(db, actor, str(request_id), data))


@router.get("/membership/speech-usage")
@router.get("/admin/speech/usage")
def usage(request: Request, offset: Annotated[int, Query(ge=0, le=1000000)] = 0, owner_id: UUID | None = None,
    state: Literal["reserved", "unknown", "settled", "adjusted"] | None = None, start: date | None = None, end: date | None = None):
    admin = request.url.path.startswith("/api/v1/admin/")
    with transaction() as db:
        actor = identity(db, request, admin=admin)
        conditions = []
        if not admin:
            conditions.append(SpeechCharge.owner_id == actor.user_id)
        elif owner_id:
            conditions.append(SpeechCharge.owner_id == str(owner_id))
        if state:
            conditions.append(SpeechCharge.state == state)
        if start and end and start > end:
            raise Problem("invalid_dates", "开始日期不能晚于结束日期", 422)
        if start:
            conditions.append(SpeechCharge.created_at >= datetime.combine(start, datetime.min.time(), UTC))
        if end:
            conditions.append(SpeechCharge.created_at < datetime.combine(end, datetime.min.time(), UTC) + timedelta(days=1))
        rows = db.execute(select(SpeechCharge, User.display_name, User.username).join(User).where(*conditions)
            .order_by(SpeechCharge.created_at.desc(), SpeechCharge.id.desc()).offset(offset).limit(50)).all()
        return {"items": [{**meter.public_charge(row), "user_name": display or username} for row, display, username in rows],
            "offset": offset, "total": db.scalar(select(func.count()).select_from(SpeechCharge).where(*conditions)),
            "totals": meter.aggregate(db, *conditions), "daily": meter.daily_totals(db) if admin else None}
