"""Human administration and private usage records; no arbitrary admin test queries."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import func, select

from . import assistant_config as catalog
from . import assistant_web as web
from . import web_metering as meter
from .actions import Input
from .common import Problem, audit, digest
from .db import transaction
from .membership_api import identity, mutate
from .models import User, WebToolCharge

router = APIRouter(prefix="/api/v1")


class ReconcileInput(Input):
    expected_version: int = Field(ge=1)
    charged_count: Literal[0, 1]
    reason: str = Field(min_length=2, max_length=500)


class TestInput(Input):
    connection_id: UUID
    expected_version: int = Field(ge=1)
    operation: Literal["search", "fetch"]


@router.get("/membership/web-usage")
@router.get("/admin/web-tools/usage")
def usage(request: Request, offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    owner_id: UUID | None = None, operation: Literal["search", "fetch"] | None = None,
    state: Literal["reserved", "unknown", "settled", "adjusted"] | None = None,
    start: date | None = None, end: date | None = None):
    admin = request.url.path.startswith("/api/v1/admin/")
    with transaction() as db:
        actor = identity(db, request, admin=admin)
        conditions = []
        if not admin:
            conditions.append(WebToolCharge.owner_id == actor.user_id)
        elif owner_id:
            conditions.append(WebToolCharge.owner_id == str(owner_id))
        if operation:
            conditions.append(WebToolCharge.operation == operation)
        if state:
            conditions.append(WebToolCharge.state == state)
        if start and end and start > end:
            raise Problem("invalid_dates", "开始日期不能晚于结束日期", 422)
        if start:
            conditions.append(WebToolCharge.created_at >= datetime.combine(start, datetime.min.time(), UTC))
        if end:
            conditions.append(WebToolCharge.created_at < datetime.combine(end, datetime.min.time(), UTC) + timedelta(days=1))
        query = select(WebToolCharge, User.display_name, User.username).join(User).where(*conditions)
        rows = db.execute(query.order_by(WebToolCharge.created_at.desc(), WebToolCharge.id.desc()).offset(offset).limit(50)).all()
        return {"items": [{**meter.public_charge(row), "user_name": display or username} for row, display, username in rows],
            "offset": offset, "total": db.scalar(select(func.count()).select_from(WebToolCharge).where(*conditions)),
            "totals": meter.aggregate(db, *conditions), "daily": meter.daily_totals(db) if admin else None}


@router.post("/admin/web-tools/charges/{charge_id}/reconcile")
def reconcile(request: Request, charge_id: UUID, data: ReconcileInput):
    with transaction() as db:
        actor = identity(db, request, write=True, admin=True)
        return mutate(db, request, actor, "web_charge_reconcile", {"id": str(charge_id), **data.model_dump()},
            lambda: meter.adjust(db, actor, str(charge_id), data))


def reserve_test(request, data):
    with transaction() as db:
        actor = identity(db, request, write=True, admin=True)
        key = request.headers.get("idempotency-key", "")
        if not 8 <= len(key) <= 128:
            raise Problem("idempotency_required", "请携带有效的幂等标识", 422)
        reference = "web_test:" + digest(actor.user_id + ":" + key)
        meter.lock_budget(db)
        old = db.scalar(select(WebToolCharge).where(WebToolCharge.reference == reference))
        if old:
            if old.connection_id != str(data.connection_id) or old.connection_version != data.expected_version or old.operation != data.operation:
                raise Problem("idempotency_conflict", "同一测试标识不能用于其他配置或操作", 409)
            return None, old.id
        connection = catalog.get_connection(str(data.connection_id), version=data.expected_version,
            actor=actor, manage=True, allow_disabled=True)
        if connection["kind"] != "web":
            raise Problem("invalid_connection", "请选择联网连接", 422)
        charge_id = meter.reserve(db, actor.user_id, connection, data.operation, reference, purpose="admin_test")
        audit(db, actor, "web.connection_test", connection["id"], operation=data.operation, charge_id=charge_id)
        return connection, charge_id


@router.post("/admin/web-tools/test")
async def test_connection(request: Request, data: TestInput):
    connection, charge_id = await asyncio.to_thread(reserve_test, request, data)
    if connection:
        arguments = {"query": "DeepSeek API 官方文档", "count": 1} if data.operation == "search" else {"url": "https://api-docs.deepseek.com/"}
        try:
            await web.request(connection, data.operation, arguments, charge_id)
        except Problem:
            pass  # Display persisted status; never return provider error bodies or synthetic text.
    with transaction() as db:
        return meter.public_charge(db.get(WebToolCharge, charge_id))
