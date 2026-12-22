"""Public registration, personal entitlements and an explicitly human/admin-only console."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import ConfigDict, Field
from sqlalchemy import func, select

from . import membership as service
from .actions import Input
from .common import Actor, Problem, fields, idempotent
from .config import settings
from .db import transaction
from .models import CommercialSettings, MembershipEvent, MembershipPlan, TokenCharge, User

router = APIRouter(prefix="/api/v1")


def identity(db, request, write=False, admin=False):
    from .app import actor_for
    actor = actor_for(db, request, write)
    if actor.kind != "human":
        raise Problem("human_required", "请通过网页管理账户", 403)
    if admin:
        service.admin_only(actor)
    return actor


def mutate(db, request, actor, operation, payload, execute):
    return idempotent(db, actor, operation, payload, request.headers.get("idempotency-key"), execute)


class RegisterInput(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    username: str = Field(min_length=3, max_length=40, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=512)
    display_name: str = Field(default="", max_length=80)


@router.get("/auth/registration")
def registration_options():
    with transaction() as db:
        service.defaults(db)
        config = db.get(CommercialSettings, "global")
        return {"enabled": config.registration_enabled and settings().environment != "restore",
            "free_plan": service.public_plan(db.get(MembershipPlan, service.FREE_ID))}


@router.post("/auth/register")
def register(request: Request, data: RegisterInput):
    from .app import check_origin
    from .auth import client_ip, hash_password, rate_limit
    from .models import Book, Library, TodoList
    from .storage import current, library_key

    check_origin(request)
    rate_limit("registration:" + client_ip(request))
    if settings().environment == "restore":
        raise Problem("registration_closed", "恢复环境不允许注册", 403)
    with transaction() as db:
        service.defaults(db)
        config = db.scalar(select(CommercialSettings).where(CommercialSettings.id == "global").with_for_update())
        if not config.registration_enabled:
            raise Problem("registration_closed", "当前未开放注册，请联系管理员", 403)

        def create():
            midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
            count = db.scalar(select(func.count()).select_from(MembershipEvent).where(
                MembershipEvent.action == "registered", MembershipEvent.created_at >= midnight))
            if count >= config.daily_registration_limit:
                raise Problem("registration_capacity", "今日注册名额已用完，请稍后再试", 429)
            username = data.username.lower()
            if db.scalar(select(User.id).where(func.lower(User.username) == username)):
                raise Problem("username_unavailable", "此用户名暂不可用", 409)
            store = current(db, write=True)
            user = User(username=username, password_hash=hash_password(data.password),
                display_name=data.display_name, is_admin=False, legacy_access=False)
            db.add(user)
            db.flush()
            db.add(Book(owner_id=user.id, name="个人账本"))
            db.add(TodoList(owner_id=user.id, name="收集箱"))
            free = db.get(MembershipPlan, service.FREE_ID)
            if free.limits["library_limit"] is None or free.limits["library_limit"] > 0:
                library = Library(owner_id=user.id, name="个人资料", directory=user.id)
                db.add(library)
                db.flush()
                store.put(library_key(library, ".kb-source-id"), library.source_id.encode(), immutable=True)
            actor = Actor(user.id, "user:" + user.id)
            service.event(db, actor, user.id, "registered", "自主注册免费账户")
            return {"registered": True, "username": username, "user_id": user.id}

        # Keyed HMAC protects password-bearing idempotency payloads; never store the password/result session.
        result = mutate(db, request, Actor("registration", "registration"), "auth_register", data.model_dump(), create)
    # Account FK must be committed before the separate restricted vault role can see it.
    # A failed handoff can be resumed by the same registration request or a successful login.
    if result.get("user_id"):
        from .vault import ensure_initialized
        with transaction(vault=True) as db:
            ensure_initialized(db, result["user_id"])
    return {"registered": True, "username": result["username"]}


@router.get("/membership")
def membership(request: Request):
    with transaction() as db:
        actor = identity(db, request)
        service.defaults(db)
        result = service.member_summary(db, service.account(db, actor.user_id))
        result["plans"] = [service.public_plan(x) for x in db.scalars(select(MembershipPlan).where(
            MembershipPlan.enabled.is_(True)).order_by(MembershipPlan.created_at))]
        return result


@router.get("/membership/usage")
def own_usage(request: Request, offset: Annotated[int, Query(ge=0, le=100000)] = 0):
    with transaction() as db:
        actor = identity(db, request)
        return charge_page(db, actor.user_id, offset)


def charge_fields(row):
    return fields(row, "id", "source", "model", "state", "reserved_tokens", "charged_tokens", "usage", "version", "created_at", "finished_at")


def charge_page(db, owner_id, offset=0):
    query = select(TokenCharge).where(TokenCharge.owner_id == owner_id, TokenCharge.source != "assistant_hold")
    return {"items": [charge_fields(x) for x in db.scalars(query.order_by(TokenCharge.created_at.desc(), TokenCharge.id).limit(50).offset(offset))],
        "total": db.scalar(select(func.count()).select_from(query.subquery()))}


@router.get("/admin/membership")
def overview(request: Request, q: str = "", status: str = "all", offset: Annotated[int, Query(ge=0, le=100000)] = 0):
    from .models import MembershipGrant, now
    with transaction() as db:
        identity(db, request, admin=True)
        service.defaults(db)
        vip = select(MembershipGrant.owner_id).where(MembershipGrant.ended_at.is_(None), MembershipGrant.expires_at > now())
        expired = select(MembershipGrant.owner_id).where(MembershipGrant.ended_at.is_(None), MembershipGrant.expires_at <= now())
        query = select(User)
        if q:
            query = query.where(User.username.ilike("%" + q[:80].replace("%", "\\%").replace("_", "\\_") + "%"))
        filters = {"disabled": User.disabled_at.is_not(None), "active": User.disabled_at.is_(None),
            "vip": User.id.in_(vip), "expired": User.id.in_(expired),
            "free": ~User.id.in_(vip) & User.legacy_access.is_(False), "legacy": User.legacy_access.is_(True)}
        if status != "all":
            if status not in filters:
                raise Problem("invalid_filter", "未知账户筛选条件", 422)
            query = query.where(filters[status])
        return {"users": [service.member_summary(db, x) for x in db.scalars(query.order_by(User.created_at.desc(), User.id).limit(25).offset(offset))],
            "total": db.scalar(select(func.count()).select_from(query.subquery())),
            "stats": {"users": db.scalar(select(func.count()).select_from(User)),
                "vip": db.scalar(select(func.count()).select_from(User).where(User.id.in_(vip))),
                "disabled": db.scalar(select(func.count()).select_from(User).where(User.disabled_at.is_not(None))),
                "unresolved": db.scalar(select(func.count()).select_from(TokenCharge).where(TokenCharge.state.in_(["reserved", "unknown"]), TokenCharge.source != "assistant_hold"))},
            "plans": [service.public_plan(x) for x in db.scalars(select(MembershipPlan).order_by(MembershipPlan.created_at))],
            "settings": fields(db.get(CommercialSettings, "global"), "registration_enabled", "daily_registration_limit", "version")}


@router.post("/admin/membership/plans")
def create_plan(request: Request, data: service.PlanInput):
    with transaction() as db:
        actor = identity(db, request, True, True)
        return mutate(db, request, actor, "membership_plan", data.model_dump(mode="json"), lambda: service.save_plan(db, actor, data))


@router.put("/admin/membership/plans/{plan_id}")
def edit_plan(request: Request, plan_id: UUID, data: service.PlanInput):
    with transaction() as db:
        actor = identity(db, request, True, True)
        return mutate(db, request, actor, "membership_plan", {"id": str(plan_id), **data.model_dump(mode="json")}, lambda: service.save_plan(db, actor, data, str(plan_id)))


@router.get("/admin/membership/users/{user_id}")
def detail(request: Request, user_id: UUID, offset: Annotated[int, Query(ge=0, le=100000)] = 0):
    with transaction() as db:
        identity(db, request, admin=True)
        result = service.member_summary(db, service.account(db, str(user_id)))
        result["usage"] = charge_page(db, str(user_id), offset)
        result["events"] = [fields(x, "id", "actor_id", "action", "reason", "details", "created_at") for x in db.scalars(
            select(MembershipEvent).where(MembershipEvent.owner_id == str(user_id)).order_by(MembershipEvent.created_at.desc()).limit(100))]
        return result


@router.post("/admin/membership/users/{user_id}")
def change(request: Request, user_id: UUID, data: service.MemberChange):
    with transaction() as db:
        actor = identity(db, request, True, True)
        return mutate(db, request, actor, "membership_change", {"id": str(user_id), **data.model_dump(mode="json")}, lambda: service.change_member(db, actor, str(user_id), data))


class CalibrationInput(Input):
    cursor: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}:[a-f0-9]{64}$", max_length=101)


@router.post("/admin/membership/users/{user_id}/reconcile-storage")
def reconcile(request: Request, user_id: UUID, data: CalibrationInput):
    with transaction() as db:
        actor = identity(db, request, True, True)
        return mutate(db, request, actor, "membership_storage", {"id": str(user_id), "cursor": data.cursor}, lambda: service.reconcile_storage(db, actor, str(user_id), data.cursor))


@router.put("/admin/membership/settings")
def update_settings(request: Request, data: service.SettingsInput):
    from .common import expected
    with transaction() as db:
        actor = identity(db, request, True, True)
        service.defaults(db)
        def save():
            row = db.scalar(select(CommercialSettings).where(CommercialSettings.id == "global").with_for_update())
            expected(row, data.expected_version)
            row.registration_enabled, row.daily_registration_limit = data.registration_enabled, data.daily_registration_limit
            row.version += 1
            service.event(db, actor, actor.user_id, "registration_settings", "调整注册设置", **data.model_dump())
            return fields(row, "registration_enabled", "daily_registration_limit", "version")
        return mutate(db, request, actor, "membership_settings", data.model_dump(), save)


class ReconcileInput(Input):
    expected_version: int
    actual_tokens: int = Field(ge=0, le=service.MAX_QUOTA)
    reason: str = Field(min_length=5, max_length=500)


@router.post("/admin/membership/charges/{charge_id}/reconcile")
def reconcile_charge(request: Request, charge_id: UUID, data: ReconcileInput):
    from .metering import adjust
    with transaction() as db:
        actor = identity(db, request, True, True)
        return mutate(db, request, actor, "membership_charge", {"id": str(charge_id), **data.model_dump()}, lambda: charge_fields(adjust(db, actor, str(charge_id), data)))
