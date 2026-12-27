"""Account entitlements and quotas. Payment processors must use the same audited grant service."""

from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert

from .actions import Input
from .common import Problem, audit, fields
from .models import (
    Client,
    CommercialSettings,
    Document,
    DocumentContentUsage,
    Library,
    MembershipEvent,
    MembershipGrant,
    MembershipPlan,
    TokenCharge,
    User,
    WebSession,
    now,
)

FREE_ID = "00000000-0000-4000-8000-000000000001"
MAX_QUOTA = 9_000_000_000_000


class Limits(Input):
    memory_limit: int = Field(default=200, ge=0, le=10000)
    memory_bytes: int = Field(default=256000, ge=0, le=10000000)
    token_limit: int | None = Field(default=100000, ge=0, le=MAX_QUOTA)
    web_search_limit: int | None = Field(default=0, ge=0, le=10000000)
    web_fetch_limit: int | None = Field(default=0, ge=0, le=10000000)
    asr_seconds_limit: int | None = Field(default=0, ge=0, le=100000000)
    cycle_days: int = Field(default=30, ge=1, le=3660)
    storage_bytes: int | None = Field(default=100 * 1024**2, ge=0, le=MAX_QUOTA)
    assistant_storage_bytes: int | None = Field(default=100 * 1024**2, ge=0, le=MAX_QUOTA)
    library_limit: int | None = Field(default=3, ge=0, le=1000000)
    document_limit: int | None = Field(default=100, ge=0, le=10000000)
    file_bytes: int | None = Field(default=10 * 1024**2, ge=0, le=50 * 1024**2)
    allowed_models: list[UUID] | None = Field(default=None, max_length=100)
    duration_days: int = Field(default=30, ge=1, le=3660)


class PlanInput(Input):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=1000)
    enabled: bool = True
    limits: Limits
    expected_version: int | None = None


class MemberChange(Input):
    action: Literal["grant", "renew", "revoke", "disable", "enable"]
    expected_version: int
    reason: str = Field(min_length=2, max_length=500)
    plan_id: UUID | None = None
    days: int = Field(default=30, ge=1, le=3660)


class SettingsInput(Input):
    registration_enabled: bool
    daily_registration_limit: int = Field(ge=0, le=10000)
    expected_version: int


def admin_only(actor):
    if actor.kind != "human" or not actor.admin:
        raise Problem("admin_required", "此操作仅限管理员", 403)


def defaults(db):
    if db.get(MembershipPlan, FREE_ID) is None:
        db.execute(insert(MembershipPlan).values(
            id=FREE_ID, kind="free", name="免费套餐", description="开始整理你的知识与计划",
            limits=Limits().model_dump(mode="json"), enabled=True, version=1,
        ).on_conflict_do_nothing(index_elements=[MembershipPlan.id]))
    if db.get(CommercialSettings, "global") is None:
        db.execute(insert(CommercialSettings).values(id="global", registration_enabled=True,
            daily_registration_limit=20, version=1).on_conflict_do_nothing(index_elements=[CommercialSettings.id]))


def account(db, owner_id, *, lock=False):
    row = db.scalar(select(User).where(User.id == owner_id).with_for_update(key_share=True) if lock else select(User).where(User.id == owner_id))
    if not row:
        raise Problem("not_found", "账户不存在", 404)
    return row


def active_account(db, owner_id, *, lock=False):
    row = account(db, owner_id, lock=lock)
    if row.disabled_at:
        raise Problem("account_disabled", "账户已停用，请联系管理员", 403)
    return row


def current_grant(db, owner_id):
    return db.scalar(select(MembershipGrant).where(MembershipGrant.owner_id == owner_id,
        MembershipGrant.ended_at.is_(None)).order_by(MembershipGrant.starts_at.desc()).limit(1))


def entitlement(db, user, at=None):
    at = at or now()
    from .billing import entitlement as subscription_entitlement
    paid = subscription_entitlement(db, user, at)
    if paid:
        return paid
    grant = current_grant(db, user.id)
    expires_at = grant.expires_at if grant else None
    if grant and grant.starts_at <= at < grant.expires_at:
        plan = grant.snapshot
        anchor = grant.starts_at
        kind = "vip"
    elif user.legacy_access:
        plan = {"id": None, "name": "历史账户", "limits": Limits(token_limit=None, storage_bytes=None, assistant_storage_bytes=None,
            library_limit=None, document_limit=None, file_bytes=None).model_dump(mode="json")}
        anchor, kind = user.created_at, "legacy"
    else:
        defaults(db)
        plan = public_plan(db.get(MembershipPlan, FREE_ID))
        anchor, kind = user.created_at, "free"
    limits = {**Limits().model_dump(mode="json"), **plan["limits"]}
    plan = {**plan, "limits": limits}
    period = timedelta(days=limits["cycle_days"])
    start = anchor + max(0, (at - anchor) // period) * period
    return {"kind": kind, "plan": plan, "limits": limits, "grant_id": grant.id if grant else None,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "expired": bool(grant and at >= grant.expires_at),
        "period_start": start.isoformat(), "period_end": (start + period).isoformat()}


def public_plan(row):
    return fields(row, "id", "kind", "name", "description", "limits", "enabled", "version")


def usage_period(model, ent):
    if ent.get("quota_period_id"):
        return [model.quota_period_id == ent["quota_period_id"]]
    start, end = (datetime.fromisoformat(ent[k]) for k in ("period_start", "period_end"))
    return [model.quota_period_id.is_(None), model.created_at >= start, model.created_at < end]


def token_totals(db, user_id, ent):
    rows = db.execute(select(TokenCharge.state, func.coalesce(func.sum(TokenCharge.charged_tokens), 0),
        func.coalesce(func.sum(TokenCharge.reserved_tokens), 0), func.count().filter(TokenCharge.source != "assistant_hold")).where(
        TokenCharge.owner_id == user_id, *usage_period(TokenCharge, ent)
    ).group_by(TokenCharge.state)).all()
    confirmed = sum(int(charged) for state, charged, _, _ in rows if state in {"settled", "adjusted"})
    held = sum(int(charged) for state, charged, _, _ in rows if state in {"reserved", "unknown"})
    return {"confirmed": confirmed, "held": held, "used": confirmed + held,
        "calls": sum(n for _, _, _, n in rows), "unresolved": sum(n for s, _, _, n in rows if s in {"reserved", "unknown"})}


def storage_totals(db, user_id):
    from .models import ArticleDraft, AssistantArtifact, PageTemplate

    size, unknown = db.execute(select(func.coalesce(func.sum(DocumentContentUsage.byte_size), 0),
        func.count().filter(DocumentContentUsage.byte_size.is_(None))).join(Document).join(Library).where(Library.owner_id == user_id)).one()
    from .models import Revision
    unknown += db.scalar(select(func.count()).select_from(Revision).join(Document).join(Library).where(Library.owner_id == user_id, Revision.content_hash.is_(None)))
    draft_size = db.scalar(select(func.coalesce(func.sum(ArticleDraft.byte_size), 0)).where(ArticleDraft.owner_id == user_id, ArticleDraft.state == "active"))
    artifact_size = db.scalar(select(func.coalesce(func.sum(AssistantArtifact.byte_size), 0)).where(AssistantArtifact.owner_id == user_id))
    template_size = db.scalar(select(func.coalesce(func.sum(PageTemplate.byte_size), 0)).join(Library).where(Library.owner_id == user_id))
    return {"bytes": int(size) + int(draft_size) + int(artifact_size) + int(template_size), "template_bytes": int(template_size), "draft_bytes": int(draft_size), "artifact_bytes": int(artifact_size), "unknown_versions": unknown,
        "documents": db.scalar(select(func.count()).select_from(Document).join(Library).where(Library.owner_id == user_id)),
        "libraries": db.scalar(select(func.count()).select_from(Library).where(Library.owner_id == user_id))}


def member_summary(db, user):
    from .assistant_images import storage_totals as attachment_totals
    from .assistant_memory import totals as memory_totals
    from .speech_metering import totals as speech_totals
    from .web_metering import totals as web_totals
    ent = entitlement(db, user)
    return {"user": fields(user, "id", "username", "display_name", "is_admin", "created_at", "last_login_at", "disabled_at", "membership_version"),
        "entitlement": ent, "tokens": token_totals(db, user.id, ent), "web": web_totals(db, user.id, ent), "speech": speech_totals(db, user.id, ent), "storage": storage_totals(db, user.id), "memory": memory_totals(db, user.id), "attachments": attachment_totals(db, user.id)}


def event(db, actor, owner_id, action, reason, **details):
    db.add(MembershipEvent(owner_id=owner_id, actor_id=actor.id, action=action, reason=reason, details=details))
    audit(db, actor, "membership." + action, owner_id, reason=reason, **details)


def save_plan(db, actor, data, plan_id=None):
    admin_only(actor)
    defaults(db)
    row = db.scalar(select(MembershipPlan).where(MembershipPlan.id == plan_id).with_for_update()) if plan_id else MembershipPlan(kind="vip")
    if not row:
        raise Problem("not_found", "套餐不存在", 404)
    if plan_id:
        from .common import expected
        expected(row, data.expected_version)
        if row.kind == "free" and not data.enabled:
            raise Problem("free_plan_required", "免费套餐不能停用", 422)
        row.version += 1
    else:
        db.add(row)
    row.name, row.description, row.enabled = data.name, data.description, data.enabled
    row.limits = data.limits.model_dump(mode="json")
    row.updated_at = now()
    db.flush()
    event(db, actor, actor.user_id, "plan_saved", "更新套餐配置", plan_id=row.id, version=row.version, limits=row.limits)
    return public_plan(row)


def change_member(db, actor, user_id, data):
    admin_only(actor)
    user = account(db, user_id, lock=True)
    if user.membership_version != data.expected_version:
        raise Problem("version_conflict", "账户权益已更新，请刷新后重试", 409)
    grant = current_grant(db, user.id)
    current = now()
    before = entitlement(db, user, current)
    if data.action == "grant":
        plan = db.scalar(select(MembershipPlan).where(MembershipPlan.id == str(data.plan_id)).with_for_update())
        if not plan or plan.kind != "vip" or not plan.enabled:
            raise Problem("plan_unavailable", "请选择已启用的 VIP 套餐", 422)
        if grant:
            grant.ended_at = current
        user.legacy_access = False
        db.add(MembershipGrant(owner_id=user.id, plan_id=plan.id, snapshot=public_plan(plan),
            starts_at=current, expires_at=current + timedelta(days=data.days), created_by=actor.user_id))
    elif data.action == "renew":
        if not grant or grant.expires_at <= current:
            raise Problem("membership_expired", "仅可续期仍有效的 VIP；到期后请重新开通", 409)
        if grant.expires_at + timedelta(days=data.days) > current + timedelta(days=36600):
            raise Problem("membership_duration", "累计有效期不能超过 100 年", 422)
        grant.expires_at += timedelta(days=data.days)
    elif data.action == "revoke":
        if grant:
            grant.ended_at = current
        user.legacy_access = False
    elif data.action == "disable":
        if user.id == actor.user_id or user.is_admin:
            raise Problem("admin_account_protected", "会员后台不能停用管理员账户", 409)
        user.disabled_at = current
        db.execute(delete(WebSession).where(WebSession.user_id == user.id))
        for client in db.scalars(select(Client).where(Client.user_id == user.id, Client.revoked_at.is_(None))):
            client.revoked_at = current
    else:
        user.disabled_at = None
    user.membership_version += 1
    db.flush()
    after = entitlement(db, user, current)
    event(db, actor, user.id, data.action, data.reason, before=before, after=after)
    return member_summary(db, user)


def check_model(db, owner_id, model_id):
    user = active_account(db, owner_id)
    limits = entitlement(db, user)["limits"]
    if limits["allowed_models"] is not None and model_id not in limits["allowed_models"]:
        raise Problem("model_not_in_plan", "当前套餐不包含此模型，请切换模型或联系管理员", 403)


def check_library(db, owner_id):
    user = active_account(db, owner_id, lock=True)
    limit = entitlement(db, user)["limits"]["library_limit"]
    count = db.scalar(select(func.count()).select_from(Library).where(Library.owner_id == owner_id))
    if limit is not None and count >= limit:
        raise Problem("library_quota", "资料库数量已达套餐上限", 409)


def check_document(db, library, path, content_hash, byte_size):
    user = active_account(db, library.owner_id, lock=True)
    limits = entitlement(db, user)["limits"]
    doc = db.scalar(select(Document).where(Document.library_id == library.id, Document.source_path == path))
    previous = db.get(DocumentContentUsage, (doc.id, content_hash)) if doc else None
    # Existing immutable content can be referenced again without allocating more space.
    if previous and previous.byte_size is not None:
        return
    totals = storage_totals(db, user.id)
    if limits["file_bytes"] is not None and byte_size > limits["file_bytes"]:
        raise Problem("file_quota", "文件超过当前套餐的单文件上限", 413)
    if not doc and limits["document_limit"] is not None and totals["documents"] >= limits["document_limit"]:
        raise Problem("document_quota", "文档数量已达套餐上限，请清理回收站或调整套餐", 409)
    if limits["storage_bytes"] is not None:
        if totals["unknown_versions"]:
            raise Problem("storage_reconcile_required", "历史版本大小尚待核对，请联系管理员校准空间用量", 409)
        if totals["bytes"] + byte_size > limits["storage_bytes"]:
            raise Problem("storage_quota", "文档空间不足；回收站和历史版本也占用空间", 409)


def record_document(db, doc, content_hash, byte_size):
    db.execute(insert(DocumentContentUsage).values(document_id=doc.id, content_hash=content_hash,
        byte_size=byte_size).on_conflict_do_update(index_elements=[DocumentContentUsage.document_id,
        DocumentContentUsage.content_hash], set_={"byte_size": byte_size}))


def reconcile_storage(db, actor, user_id, cursor=None):
    """Bounded, checksum-verified inspection; it never edits or deletes original files."""
    from .storage import fence, read_original

    admin_only(actor)
    fence(db)
    account(db, user_id, lock=True)
    query = select(DocumentContentUsage, Document, Library).select_from(DocumentContentUsage).join(Document, Document.id == DocumentContentUsage.document_id).join(Library, Library.id == Document.library_id).where(
        Library.owner_id == user_id, DocumentContentUsage.byte_size.is_(None))
    if cursor:
        document_id, content_hash = cursor.split(":", 1)
        query = query.where(tuple_(DocumentContentUsage.document_id, DocumentContentUsage.content_hash) > (document_id, content_hash))
    rows = db.execute(query.order_by(DocumentContentUsage.document_id, DocumentContentUsage.content_hash).limit(25)).all()
    updated, unavailable = 0, 0
    for usage, doc, library in rows:
        try:
            content = read_original(db, library, doc.source_path, checksum=usage.content_hash, revision=True)
        except Problem:
            unavailable += 1
            continue
        usage.byte_size = len(content)
        updated += 1
    db.flush()
    event(db, actor, user_id, "storage_reconciled", "核对历史版本空间", updated=updated, unavailable=unavailable)
    next_cursor = rows[-1][0].document_id + ":" + rows[-1][0].content_hash if len(rows) == 25 else None
    return {"updated": updated, "unavailable": unavailable, "next_cursor": next_cursor, "storage": storage_totals(db, user_id)}
