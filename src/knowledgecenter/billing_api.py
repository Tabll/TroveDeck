"""Human-only billing controls and authenticated, durable provider callbacks."""

import asyncio
import json
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import ConfigDict, Field
from sqlalchemy import func, or_, select

from . import account_recovery, billing, billing_apple, billing_paddle, billing_runtime, integrations
from .actions import Input
from .common import Problem, audit, expected, fields
from .config import settings
from .db import transaction
from .membership import active_account
from .membership_api import identity, mutate
from .models import (
    BillingAccount,
    BillingEvent,
    BillingOrder,
    BillingProduct,
    BillingSubscription,
    BillingTransaction,
    MailDelivery,
    User,
    now,
    uid,
)

router = APIRouter(prefix="/api/v1")


def limited(key, maximum=20, seconds=900):
    if not account_recovery.throttle(key, maximum, seconds):
        raise Problem("billing_rate_limit", "操作过于频繁，请稍后再试", 429)


class AppleClaim(Input):
    signed_transaction: str = Field(min_length=100, max_length=30000, repr=False)


class CheckoutInput(Input):
    product_id: UUID


class SandboxInput(Input):
    enabled: bool
    expected_version: int


class EmailInput(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=512, repr=False)
    expected_version: int = 0


class ResetInput(Input):
    email: str = Field(min_length=3, max_length=254)


class ConsumeInput(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    token: str = Field(min_length=40, max_length=100, pattern=r"^[A-Za-z0-9_-]+$", repr=False)
    purpose: Literal["reset", "verify"]
    password: str | None = Field(default=None, min_length=12, max_length=512, repr=False)


@router.get("/billing")
def summary(request: Request, offset: int = Query(0, ge=0, le=100000)):
    with transaction() as db:
        actor = identity(db, request)
        result = billing.own_summary(db, actor, offset)
    available = {r["id"]: r["enabled"] for r in integrations.read_all()}
    result["channels"] = {key: available.get(key, False) for key in ("apple", "paddle")}
    result["products"] = [p for p in result["products"] if available.get(p["provider"], False)]
    return result


@router.post("/billing/apple/claim")
def apple_claim(request: Request, data: AppleClaim):
    with transaction() as db:
        actor = identity(db, request, True)
        account = billing.sandbox_access(db, actor)
        token = account.apple_token
    limited("apple-claim:" + actor.user_id, 60)
    facts = billing_apple.claim(data.signed_transaction, token)
    with transaction() as db:
        # Recheck the live session and test permission after the external round trip.
        actor = identity(db, request, True)
        billing.sandbox_access(db, actor)
        rows = [billing.apply_fact(db, fact, owner_id=actor.user_id) for fact in facts]
    return {"verified": True, "environment": "sandbox", "subscriptions": rows}


def order_result(row):
    return fields(
        row, "id", "state", "provider", "environment", "external_id", "snapshot", "error_code", "created_at"
    )


@router.post("/billing/checkout")
def checkout(request: Request, data: CheckoutInput):
    key = request.headers.get("idempotency-key", "")
    if not key or len(key) > 128:
        raise Problem("idempotency_required", "创建订单需要幂等键", 422)
    with transaction() as db:
        actor = identity(db, request, True)
        account = billing.sandbox_access(db, actor)
        token = account.apple_token
    limited("checkout:" + actor.user_id, 10)
    integrations.get("paddle")
    with transaction() as db:
        user = active_account(db, actor.user_id, lock=True)
        billing.lock(db, "checkout:" + user.id)
        old = db.scalar(
            select(BillingOrder).where(BillingOrder.owner_id == user.id, BillingOrder.request_key == key)
        )
        if old:
            if old.product_id != str(data.product_id):
                raise Problem("idempotency_conflict", "此幂等键已用于其他商品", 409)
            return order_result(old)
        pending = db.scalar(
            select(BillingOrder.id).where(
                BillingOrder.owner_id == user.id,
                BillingOrder.state.in_(["creating", "created", "ready", "unknown"]),
            )
        )
        active = db.scalar(
            select(BillingSubscription.id).where(
                BillingSubscription.owner_id == user.id,
                BillingSubscription.status.in_(["active", "grace", "billing_retry"]),
                or_(BillingSubscription.period_end > now(), BillingSubscription.grace_end > now()),
            )
        )
        if pending or active:
            raise Problem(
                "billing_existing_purchase", "已有待核对订单或有效订阅，请先查看账单，避免重复购买", 409
            )
        product = db.get(BillingProduct, str(data.product_id))
        if not product or not product.enabled or product.provider != "paddle":
            raise Problem("product_unavailable", "网页沙盒商品不可用", 409)
        billing_paddle.identifier(product.external_id, "pri")
        row = BillingOrder(
            id=uid(),
            owner_id=user.id,
            request_key=key,
            provider="paddle",
            product_id=product.id,
            state="creating",
            snapshot={
                "plan": product.snapshot,
                "quota_mode": product.quota_mode,
                "product_version": product.version,
                "name": product.name,
                "amount": str(product.amount),
                "currency": product.currency,
            },
        )
        db.add(row)
        db.flush()
        order_id = row.id
        audit(db, actor, "billing.checkout_created", order_id, environment="sandbox")
    # Commit intent before the only external mutation. Unknown results are never retried.
    try:
        result = billing_paddle.create(row, product, token)
        external_id = billing_paddle.identifier(result.get("id"), "txn")
        if result.get("custom_data", {}).get("kc_order_id") != order_id:
            raise Problem("checkout_order_mismatch", "支付渠道返回的订单身份不一致", 502)
        with transaction() as db:
            row = db.get(BillingOrder, order_id, with_for_update=True)
            row.external_id = external_id
            if row.state in {"creating", "unknown"}:
                row.state, row.error_code = "ready", None
            return order_result(row)
    except Exception as exc:
        with transaction() as db:
            row = db.get(BillingOrder, order_id, with_for_update=True)
            if row.state == "creating":
                row.state, row.error_code = (
                    "not_dispatched" if isinstance(exc, billing_paddle.CheckoutNotDispatched) else "unknown",
                    exc.code if isinstance(exc, Problem) else "checkout_unconfirmed",
                )
            return order_result(row)


@router.get("/billing/orders/{order_id}")
def order_details(request: Request, order_id: UUID):
    with transaction() as db:
        actor = identity(db, request)
        row = db.get(BillingOrder, str(order_id))
        if not row or row.owner_id != actor.user_id:
            raise Problem("not_found", "订单不存在", 404)
        result = order_result(row)
        if row.state == "ready":
            billing.sandbox_access(db, actor)
            result["checkout_url"] = billing_paddle.checkout_url(row.external_id)
        return result


@router.post("/billing/orders/{order_id}/refresh")
def order_refresh(request: Request, order_id: UUID):
    with transaction() as db:
        actor = identity(db, request, True)
        billing.sandbox_access(db, actor)
        row = db.get(BillingOrder, str(order_id))
        if not row or row.owner_id != actor.user_id:
            raise Problem("not_found", "订单不存在", 404)
        external_id, token = row.external_id, db.get(BillingAccount, actor.user_id).apple_token
        if not external_id:
            raise Problem(
                "checkout_unknown", "订单结果未知，请由管理员按订单编号到渠道核对，不能重复发起", 409
            )
    limited("order-refresh:" + actor.user_id)
    facts, remote = billing_paddle.transaction(external_id, expected_token=token)
    with transaction() as db:
        for fact in facts:
            billing.apply_fact(db, fact, owner_id=actor.user_id)
        row = db.get(BillingOrder, str(order_id), with_for_update=True)
        if not facts and remote.get("status") == "canceled":
            row.state = "canceled"
        return order_result(row)


@router.post("/billing/subscriptions/{subscription_id}/refresh")
def subscription_refresh(request: Request, subscription_id: UUID):
    with transaction() as db:
        actor = identity(db, request, True)
        billing.sandbox_access(db, actor)
    limited("sub-refresh:" + actor.user_id)
    return billing_runtime.reconcile(str(subscription_id), owner_id=actor.user_id)


@router.post("/billing/subscriptions/{subscription_id}/portal")
def subscription_portal(request: Request, subscription_id: UUID):
    with transaction() as db:
        actor = identity(db, request, True)
        billing.sandbox_access(db, actor)
        sub = db.get(BillingSubscription, str(subscription_id))
        if not sub or sub.owner_id != actor.user_id:
            raise Problem("not_found", "订阅不存在", 404)
        provider, external_id = sub.provider, sub.external_id
    limited("portal:" + actor.user_id)
    return {
        "url": "https://apps.apple.com/account/subscriptions"
        if provider == "apple"
        else billing_paddle.portal(external_id)
    }


@router.post("/billing/callbacks/{provider}")
async def callback(request: Request, provider: Literal["apple", "paddle"]):
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境禁止回调", 503)
    # Provider signatures authenticate this public route; browser sessions cannot grant entitlements.
    raw = bytearray()
    async for block in request.stream():
        raw.extend(block)
        if len(raw) > 131072:
            raise Problem("payload_too_large", "通知内容过大", 413)
    await asyncio.to_thread(limited, "callback:" + provider, 1200, 60)
    if provider == "apple":
        try:
            value = json.loads(raw)["signedPayload"]
            if not isinstance(value, str) or len(value) > 100000:
                raise ValueError()
        except ValueError, KeyError, TypeError:
            raise Problem("invalid_notification", "通知格式无效", 422) from None
        external, kind, facts = await asyncio.to_thread(billing_apple.notification, value)
    else:
        external, kind, facts = await asyncio.to_thread(
            billing_paddle.webhook, bytes(raw), request.headers.get("paddle-signature", "")
        )

    def persist():
        with transaction() as db:
            row = billing.record_event(db, provider, external, kind, facts)
            return {"accepted": True, "event_id": row.id}

    return await asyncio.to_thread(persist)


@router.get("/admin/billing")
def administration(
    request: Request,
    owner_id: UUID | None = None,
    provider: Literal["apple", "paddle"] | None = None,
    state: str | None = Query(None, max_length=32),
    offset: int = Query(0, ge=0, le=100000),
):
    with transaction() as db:
        identity(db, request, admin=True)

        def listing(model, names, ordering):
            query = select(model)
            if owner_id and hasattr(model, "owner_id"):
                query = query.where(model.owner_id == str(owner_id))
            if provider and hasattr(model, "provider"):
                query = query.where(model.provider == provider)
            if state and hasattr(model, "state"):
                query = query.where(model.state == state)
            elif state and hasattr(model, "status"):
                query = query.where(model.status == state)
            total = db.scalar(select(func.count()).select_from(query.subquery()))
            return {
                "total": total,
                "items": [
                    fields(row, *names)
                    for row in db.scalars(query.order_by(ordering.desc()).offset(offset).limit(50))
                ],
            }

        result = {
            "live_payments_enabled": False,
            "products": [
                billing.product_fields(p)
                for p in db.scalars(select(BillingProduct).order_by(BillingProduct.created_at))
            ],
            "transactions": listing(
                BillingTransaction,
                (
                    "id",
                    "owner_id",
                    "provider",
                    "environment",
                    "external_id",
                    "amount",
                    "currency",
                    "refunded_amount",
                    "state",
                    "period_start",
                    "period_end",
                    "created_at",
                ),
                BillingTransaction.created_at,
            ),
            "subscriptions": listing(
                BillingSubscription,
                (
                    "id",
                    "owner_id",
                    "provider",
                    "environment",
                    "external_id",
                    "snapshot",
                    "status",
                    "auto_renew",
                    "period_start",
                    "period_end",
                    "grace_end",
                    "last_error",
                    "reconciled_at",
                    "version",
                ),
                BillingSubscription.period_start,
            ),
            "orders": listing(
                BillingOrder,
                (
                    "id",
                    "owner_id",
                    "provider",
                    "environment",
                    "external_id",
                    "state",
                    "snapshot",
                    "error_code",
                    "created_at",
                ),
                BillingOrder.created_at,
            ),
            "events": listing(
                BillingEvent,
                (
                    "id",
                    "provider",
                    "environment",
                    "external_id",
                    "kind",
                    "state",
                    "attempts",
                    "error_code",
                    "created_at",
                    "finished_at",
                ),
                BillingEvent.created_at,
            ),
            "mail": listing(
                MailDelivery,
                ("id", "owner_id", "state", "error_code", "created_at", "sent_at"),
                MailDelivery.created_at,
            ),
        }
        result["testers"] = [
            dict(fields(a, "owner_id", "sandbox_enabled", "version"), username=name)
            for a, name in db.execute(
                select(BillingAccount, User.username)
                .join(User, User.id == BillingAccount.owner_id)
                .order_by(User.username)
                .limit(500)
            )
        ]
    result["integrations"] = integrations.read_all()
    result["callback_base"] = settings().public_base_url.rstrip("/") + "/api/v1/billing/callbacks/"
    return result


@router.put("/admin/billing/integrations/{kind}")
def save_integration(
    request: Request, kind: Literal["apple", "paddle", "mail"], data: integrations.IntegrationInput
):
    with transaction() as db:
        actor = identity(db, request, True, True)
    return integrations.save(actor, kind, data, request.headers.get("idempotency-key"))


@router.post("/admin/billing/products")
@router.put("/admin/billing/products/{product_id}")
def product_save(request: Request, data: billing.ProductInput, product_id: UUID | None = None):
    with transaction() as db:
        actor = identity(db, request, True, True)
        return mutate(
            db,
            request,
            actor,
            "billing.product_save",
            {"id": str(product_id), **data.model_dump(mode="json")},
            lambda: billing.save_product(db, actor, data, str(product_id) if product_id else None),
        )


@router.put("/admin/billing/testers/{owner_id}")
def tester_save(request: Request, owner_id: UUID, data: SandboxInput):
    with transaction() as db:
        actor = identity(db, request, True, True)

        def execute():
            if settings().environment == "restore":
                raise Problem("restore_fenced", "恢复环境不能开启支付测试资格", 409)
            active_account(db, str(owner_id), lock=True)
            row = billing.billing_account(db, str(owner_id))
            expected(row, data.expected_version)
            row.sandbox_enabled, row.version = data.enabled, row.version + 1
            audit(db, actor, "billing.tester_updated", row.owner_id, enabled=data.enabled)
            return fields(row, "owner_id", "sandbox_enabled", "version")

        return mutate(
            db,
            request,
            actor,
            "billing.tester_save",
            {"owner_id": str(owner_id), **data.model_dump()},
            execute,
        )


@router.post("/admin/billing/events/{event_id}/retry")
def event_retry(request: Request, event_id: UUID):
    with transaction() as db:
        actor = identity(db, request, True, True)

        def execute():
            row = db.get(BillingEvent, str(event_id), with_for_update=True)
            if not row:
                raise Problem("not_found", "通知不存在", 404)
            if row.state not in {"needs_review", "retry"} or settings().environment == "restore":
                raise Problem("billing_event_not_retryable", "此通知当前不能重新核对", 409)
            row.state, row.next_attempt_at, row.attempts = "queued", now(), 0
            audit(db, actor, "billing.event_requeued", row.id)
            return {"queued": True}

        return mutate(db, request, actor, "billing.event_retry", {"id": str(event_id)}, execute)


@router.post("/admin/billing/subscriptions/{subscription_id}/refresh")
def admin_refresh(request: Request, subscription_id: UUID):
    with transaction() as db:
        actor = identity(db, request, True, True)
    limited("admin-refresh:" + actor.user_id, 60)
    return billing_runtime.reconcile(str(subscription_id))


@router.get("/auth/recovery-email")
def email_status(request: Request):
    with transaction() as db:
        actor = identity(db, request)
        result = account_recovery.contact(db, actor.user_id)
    result["available"] = any(r["id"] == "mail" and r["enabled"] for r in integrations.read_all())
    return result


@router.post("/auth/recovery-email")
def email_bind(request: Request, data: EmailInput):
    with transaction() as db:
        actor = identity(db, request, True)
    limited("email-bind:" + actor.user_id, 5)
    limited("mail-global", 200, 86400)
    integrations.get("mail")
    with transaction() as db:
        return mutate(
            db,
            request,
            actor,
            "auth.email_bind",
            data.model_dump(),
            lambda: account_recovery.bind(db, actor, data.email, data.password, data.expected_version),
        )


@router.post("/auth/recovery/request")
def recovery_request(request: Request, data: ResetInput):
    from .app import check_origin
    from .auth import client_ip

    check_origin(request)
    return account_recovery.request_reset(data.email, client_ip(request))


@router.post("/auth/recovery/consume")
def recovery_consume(request: Request, data: ConsumeInput):
    from .app import check_origin
    from .auth import client_ip

    check_origin(request)
    limited("recovery-consume:" + client_ip(request), 20)
    if data.purpose == "reset" and data.password is None:
        raise Problem("password_required", "请输入新密码", 422)
    return account_recovery.consume(data.token, password=data.password, purpose=data.purpose)


class OrderLookup(Input):
    transaction_id: str = Field(min_length=30, max_length=200)


@router.post("/admin/billing/orders/{order_id}/lookup")
def order_lookup(request: Request, order_id: UUID, data: OrderLookup):
    with transaction() as db:
        actor = identity(db, request, True, True)
        row = db.get(BillingOrder, str(order_id))
        if not row or row.provider != "paddle":
            raise Problem("not_found", "网页订单不存在", 404)
        token = db.get(BillingAccount, row.owner_id).apple_token
        product = db.get(BillingProduct, row.product_id)
        external_product = product.external_id
        owner = row.owner_id
    limited("admin-lookup:" + actor.user_id, 30)
    facts, remote = billing_paddle.transaction(data.transaction_id, expected_token=token)
    custom = remote.get("custom_data") or {}
    items = remote.get("items") or []
    if (
        custom.get("kc_order_id") != str(order_id)
        or custom.get("kc_account_token") != token
        or len(items) != 1
        or items[0].get("quantity") != 1
        or items[0].get("price", {}).get("id") != external_product
    ):
        raise Problem("purchase_order_mismatch", "渠道记录与该账户订单不符", 409)
    with transaction() as db:
        # Same lock order as callback processing: subscription, owner, then order.
        for fact in facts:
            billing.apply_fact(db, fact, owner_id=owner)
        row = db.get(BillingOrder, str(order_id), with_for_update=True)
        if row.external_id and row.external_id != data.transaction_id:
            raise Problem("transaction_conflict", "订单已有不同的渠道交易编号", 409)
        row.external_id, row.error_code = data.transaction_id, None
        if remote.get("status") == "canceled":
            row.state = "canceled"
        elif not facts:
            row.state = "ready"
        audit(db, actor, "billing.order_looked_up", row.id)
        return order_result(row)


@router.post("/admin/billing/apple/test-notification")
def apple_test_notification(request: Request):
    with transaction() as db:
        actor = identity(db, request, True, True)
    limited("apple-test:" + actor.user_id, 3)
    try:
        result = billing_apple.client(integrations.get("apple")).request_test_notification()
        return {"requested": True, "test_notification_token": result.testNotificationToken}
    except Problem:
        raise
    except Exception:
        raise Problem("apple_test_failed", "Apple 沙盒测试通知请求失败，请核对连接和回调地址", 502) from None
