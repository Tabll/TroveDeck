"""Verified subscription facts, immutable purchase snapshots and isolated sandbox entitlements."""

import calendar
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert

from .actions import Input
from .common import Actor, Problem, audit, expected, fields
from .config import settings
from .membership import active_account, admin_only, public_plan
from .models import (
    BillingAccount,
    BillingEvent,
    BillingOrder,
    BillingProduct,
    BillingQuotaPeriod,
    BillingSubscription,
    BillingTransaction,
    MembershipPlan,
    User,
    now,
    uid,
)


class ProductInput(Input):
    provider: Literal["apple", "paddle"]
    external_id: str = Field(min_length=3, max_length=200, pattern=r"^[A-Za-z0-9._-]+$")
    plan_id: UUID
    name: str = Field(min_length=1, max_length=100)
    amount: Decimal = Field(ge=0, le=1000000, decimal_places=4)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    months: Literal[1, 12] = 1
    quota_mode: Literal["month", "days"] = "month"
    enabled: bool = False
    expected_version: int = 0

    @field_validator("amount", mode="before")
    @classmethod
    def monetary_string(cls, value):
        if not isinstance(value, (str, Decimal)):
            raise ValueError("金额必须为十进制字符串")
        return value


class VerifiedFact(Input):
    provider: Literal["apple", "paddle"]
    environment: Literal["sandbox"] = "sandbox"
    transaction_id: str = Field(min_length=1, max_length=200)
    subscription_id: str = Field(min_length=1, max_length=200)
    product_id: str = Field(min_length=1, max_length=200)
    account_token: UUID
    amount: Decimal = Field(ge=0, le=1000000)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    period_start: datetime
    period_end: datetime
    observed_at: datetime
    status: Literal["active", "expired", "grace", "billing_retry", "paused", "revoked"] = "active"
    auto_renew: bool | None = None
    grace_end: datetime | None = None
    refunded_amount: Decimal = Field(default=0, ge=0)
    order_id: UUID | None = None

    @field_validator("period_start", "period_end", "observed_at", "grace_end")
    @classmethod
    def aware(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("支付时间必须带时区")
        return value


def lock(db, value):
    # Serialize receipt binding even when the subscription does not yet exist.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": "billing:" + value})


def billing_account(db, owner_id):
    db.execute(
        insert(BillingAccount)
        .values(owner_id=owner_id, apple_token=uid(), sandbox_enabled=False, version=1)
        .on_conflict_do_nothing(index_elements=[BillingAccount.owner_id])
    )
    return db.get(BillingAccount, owner_id)


def sandbox_access(db, actor):
    active_account(db, actor.user_id)
    row = billing_account(db, actor.user_id)
    if not row.sandbox_enabled:
        raise Problem("billing_sandbox_not_enabled", "请由管理员明确为此账户开启沙盒测试资格", 403)
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能进行支付测试", 409)
    return row


def product_fields(row):
    return fields(
        row,
        "id",
        "provider",
        "environment",
        "external_id",
        "plan_id",
        "name",
        "snapshot",
        "amount",
        "currency",
        "months",
        "quota_mode",
        "enabled",
        "version",
        "created_at",
    )


def save_product(db, actor, data, product_id=None):
    admin_only(actor)
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能修改支付商品", 409)
    lock(db, "products")
    plan = db.get(MembershipPlan, str(data.plan_id))
    if not plan or plan.kind != "vip" or not plan.enabled:
        raise Problem("plan_unavailable", "请选择已启用的 VIP 套餐", 422)
    row = db.get(BillingProduct, product_id, with_for_update=True) if product_id else None
    if product_id and not row:
        raise Problem("not_found", "商品不存在", 404)
    if row:
        expected(row, data.expected_version)
        if row.provider != data.provider or row.external_id != data.external_id:
            raise Problem("product_identity_immutable", "已有商品的渠道标识不能修改，请新增商品", 409)
    else:
        if db.scalar(
            select(BillingProduct.id).where(
                BillingProduct.provider == data.provider, BillingProduct.external_id == data.external_id
            )
        ):
            raise Problem("product_exists", "渠道商品已配置，请编辑现有映射", 409)
        row = BillingProduct(id=uid(), provider=data.provider, external_id=data.external_id, version=0)
        db.add(row)
    for key in ("name", "amount", "currency", "months", "quota_mode", "enabled"):
        setattr(row, key, getattr(data, key))
    row.plan_id = plan.id
    row.snapshot = public_plan(plan)
    row.version += 1
    db.flush()
    audit(db, actor, "billing.product_saved", row.id, version=row.version, environment="sandbox")
    return product_fields(row)


def add_months(value, months):
    month = value.year * 12 + value.month - 1 + months
    year, month = divmod(month, 12)
    return value.replace(
        year=year, month=month + 1, day=min(value.day, calendar.monthrange(year, month + 1)[1])
    )


def quota_bounds(start, end, at, mode, days):
    if mode == "days":
        delta = timedelta(days=days)
        left = start + max(0, (at - start) // delta) * delta
        return left, min(end, left + delta)
    index = max(0, (at.year - start.year) * 12 + at.month - start.month)
    left = add_months(start, index)
    if left > at:
        index -= 1
        left = add_months(start, index)
    return left, min(end, add_months(start, index + 1))


def usable_until(sub):
    return sub.grace_end if sub.status == "grace" and sub.grace_end else sub.period_end


def entitlement(db, user, at=None, *, preview=False):
    at = at or now()
    # Sandboxed purchases never grant real production access. Only a local development
    # instance may opt into exercising the quota path with an allowlisted test account.
    if not preview and not (
        settings().environment in {"development", "test"} and settings().billing_sandbox_entitlements
    ):
        return None
    account = db.get(BillingAccount, user.id)
    if not account or not account.sandbox_enabled:
        return None
    rows = db.scalars(
        select(BillingSubscription)
        .where(
            BillingSubscription.owner_id == user.id,
            BillingSubscription.environment == "sandbox",
            BillingSubscription.status.in_(["active", "grace"]),
            BillingSubscription.period_start <= at,
        )
        .order_by(BillingSubscription.period_start.desc())
    ).all()
    valid = [s for s in rows if usable_until(s) > at]
    # Multiple active purchases are a support issue, never silently stack quotas.
    if len(valid) != 1:
        return None
    sub = valid[0]
    snapshot = sub.snapshot
    quota_at = min(at, sub.period_end - timedelta(microseconds=1)) if sub.status == "grace" else at
    start, end = quota_bounds(
        sub.quota_anchor,
        sub.period_end,
        quota_at,
        snapshot["quota_mode"],
        snapshot["plan"]["limits"]["cycle_days"],
    )
    if sub.status == "grace" and end == sub.period_end:
        end = usable_until(sub)
    db.execute(
        insert(BillingQuotaPeriod)
        .values(
            id=uid(),
            owner_id=user.id,
            subscription_id=sub.id,
            starts_at=start,
            ends_at=end,
            snapshot=snapshot,
        )
        .on_conflict_do_nothing(
            index_elements=[BillingQuotaPeriod.subscription_id, BillingQuotaPeriod.starts_at]
        )
    )
    period = db.scalar(
        select(BillingQuotaPeriod).where(
            BillingQuotaPeriod.subscription_id == sub.id, BillingQuotaPeriod.starts_at == start
        )
    )
    # Grace extends the last quota bucket; it never resets usage at paid expiry.
    period.ends_at = end
    return {
        "kind": "vip",
        "source": "sandbox",
        "subscription_id": sub.id,
        "quota_period_id": period.id,
        "plan": snapshot["plan"],
        "limits": snapshot["plan"]["limits"],
        "grant_id": None,
        "expires_at": usable_until(sub).isoformat(),
        "expired": False,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
    }


def record_event(db, provider, external_id, kind, facts):
    lock(db, "event:" + provider + ":" + external_id)
    row = db.scalar(
        select(BillingEvent).where(
            BillingEvent.provider == provider,
            BillingEvent.environment == "sandbox",
            BillingEvent.external_id == external_id,
        )
    )
    if not row:
        row = BillingEvent(provider=provider, external_id=external_id, kind=kind, facts=facts)
        db.add(row)
        db.flush()
    return row


def apply_fact(db, data, *, owner_id=None):
    fact = data if isinstance(data, VerifiedFact) else VerifiedFact.model_validate(data)
    if (
        fact.period_end <= fact.period_start
        or fact.period_end > fact.period_start + timedelta(days=370)
        or fact.refunded_amount > fact.amount
    ):
        raise Problem("invalid_billing_period", "渠道账期或退款金额无效", 422)
    if fact.observed_at > now() + timedelta(minutes=5):
        raise Problem("invalid_billing_time", "渠道时间无效", 422)
    if fact.grace_end and not fact.period_end <= fact.grace_end <= fact.period_end + timedelta(days=32):
        raise Problem("invalid_billing_period", "渠道宽限期无效", 422)
    lock(db, fact.provider + ":" + fact.subscription_id)
    account = db.scalar(select(BillingAccount).where(BillingAccount.apple_token == str(fact.account_token)))
    if not account or owner_id and account.owner_id != owner_id:
        raise Problem("purchase_account_mismatch", "此购买记录不属于当前项目账户，请使用购买时的账户", 409)
    # Continue ingesting verified refunds/expiry after a tester is disabled. Only new
    # checkout/claim and entitlement use require sandbox_enabled.
    user = db.scalar(select(User).where(User.id == account.owner_id).with_for_update())
    product = db.scalar(
        select(BillingProduct).where(
            BillingProduct.provider == fact.provider,
            BillingProduct.environment == "sandbox",
            BillingProduct.external_id == fact.product_id,
        )
    )
    if not product:
        raise Problem("billing_product_unmapped", "此渠道商品尚未配置套餐映射", 409)
    snapshot = {
        "plan": product.snapshot,
        "quota_mode": product.quota_mode,
        "product_version": product.version,
    }
    if fact.provider == "paddle":
        order = db.get(BillingOrder, str(fact.order_id)) if fact.order_id else None
        if (
            not order
            or order.owner_id != user.id
            or order.product_id != product.id
            or order.provider != "paddle"
        ):
            raise Problem("purchase_order_mismatch", "网页购买必须关联本账户创建的订单", 409)
        snapshot = order.snapshot
    sub = db.scalar(
        select(BillingSubscription).where(
            BillingSubscription.provider == fact.provider,
            BillingSubscription.environment == "sandbox",
            BillingSubscription.external_id == fact.subscription_id,
        )
    )
    if sub and sub.owner_id != user.id:
        raise Problem("purchase_account_mismatch", "购买记录已绑定其他账户", 409)
    if not sub:
        if fact.provider == "paddle" and not order.external_id:
            # A verified callback can arrive before the checkout POST returns.
            order.external_id = fact.transaction_id
        sub = BillingSubscription(
            id=uid(),
            owner_id=user.id,
            provider=fact.provider,
            external_id=fact.subscription_id,
            product_id=product.id,
            snapshot=snapshot,
            period_start=fact.period_start,
            quota_anchor=fact.period_start,
            period_end=fact.period_end,
            observed_at=fact.observed_at,
        )
        db.add(sub)
        db.flush()
    tx = db.scalar(
        select(BillingTransaction).where(
            BillingTransaction.provider == fact.provider,
            BillingTransaction.environment == "sandbox",
            BillingTransaction.external_id == fact.transaction_id,
        )
    )
    if tx:
        if (
            tx.subscription_id != sub.id
            or tx.owner_id != user.id
            or tx.product_id != product.id
            or tx.amount != fact.amount
            or tx.currency != fact.currency
            or tx.period_start != fact.period_start
        ):
            raise Problem("transaction_conflict", "渠道交易与已记录事实冲突，需要核对", 409)
        if fact.observed_at >= tx.observed_at:
            tx.state = (
                "refunded"
                if fact.refunded_amount == fact.amount and fact.status == "revoked"
                else ("partially_refunded" if fact.refunded_amount else "paid")
            )
            tx.refunded_amount, tx.observed_at = fact.refunded_amount, fact.observed_at
    else:
        tx = BillingTransaction(
            owner_id=user.id,
            subscription_id=sub.id,
            provider=fact.provider,
            external_id=fact.transaction_id,
            product_id=product.id,
            amount=fact.amount,
            currency=fact.currency,
            refunded_amount=fact.refunded_amount,
            state=(
                "refunded"
                if fact.refunded_amount == fact.amount and fact.status == "revoked"
                else ("partially_refunded" if fact.refunded_amount else "paid")
            ),
            period_start=fact.period_start,
            period_end=fact.period_end,
            observed_at=fact.observed_at,
        )
        db.add(tx)
    # An old transaction's late refund must not revoke a newer renewal.
    if fact.period_start >= sub.period_start and fact.observed_at >= sub.observed_at:
        if fact.period_start >= sub.period_end:
            sub.quota_anchor = fact.period_start
        if sub.product_id != product.id:
            # Channel-confirmed replacement; usage keeps its original account/time attribution.
            sub.product_id = product.id
            sub.snapshot = snapshot
        sub.status, sub.auto_renew = fact.status, fact.auto_renew
        sub.period_start, sub.period_end, sub.grace_end = fact.period_start, fact.period_end, fact.grace_end
        sub.observed_at, sub.reconciled_at, sub.next_check_at = (
            fact.observed_at,
            now(),
            now() + timedelta(minutes=15),
        )
        sub.last_error = None
        sub.version += 1
    db.flush()
    for order in db.scalars(
        select(BillingOrder).where(
            BillingOrder.owner_id == user.id,
            BillingOrder.external_id == fact.transaction_id,
            BillingOrder.provider == fact.provider,
        )
    ):
        order.state = tx.state
    audit(
        db,
        Actor(user.id, "provider:" + fact.provider, kind="system"),
        "billing.transaction_verified",
        tx.id,
        environment="sandbox",
        subscription_id=sub.id,
        state=tx.state,
    )
    return fields(sub, "id", "status", "period_start", "period_end", "auto_renew", "environment")


def own_summary(db, actor, offset=0):
    user = active_account(db, actor.user_id)
    account = billing_account(db, user.id)
    subs = db.scalars(
        select(BillingSubscription)
        .where(BillingSubscription.owner_id == user.id)
        .order_by(BillingSubscription.period_start.desc())
        .limit(100)
    ).all()
    orders = db.scalars(
        select(BillingOrder)
        .where(BillingOrder.owner_id == user.id)
        .order_by(BillingOrder.created_at.desc())
        .limit(20)
    ).all()
    tx_query = select(BillingTransaction).where(BillingTransaction.owner_id == user.id)
    transactions = db.scalars(
        tx_query.order_by(BillingTransaction.created_at.desc(), BillingTransaction.id)
        .offset(offset)
        .limit(50)
    ).all()
    return {
        "live_payments_enabled": False,
        "sandbox_enabled": account.sandbox_enabled,
        "apple_account_token": account.apple_token if account.sandbox_enabled else None,
        "subscriptions": [
            fields(
                s,
                "id",
                "provider",
                "environment",
                "snapshot",
                "status",
                "auto_renew",
                "period_start",
                "period_end",
                "grace_end",
                "last_error",
                "version",
            )
            for s in subs
        ],
        "transactions": [
            fields(
                t,
                "id",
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
            )
            for t in transactions
        ],
        "total": db.scalar(select(func.count()).select_from(tx_query.subquery())),
        "orders": [
            fields(o, "id", "state", "provider", "environment", "snapshot", "created_at", "error_code")
            for o in orders
        ],
        "sandbox_entitlement": entitlement(db, user, preview=True),
        "products": [
            product_fields(p)
            for p in db.scalars(select(BillingProduct).where(BillingProduct.enabled.is_(True)))
        ]
        if account.sandbox_enabled
        else [],
    }
