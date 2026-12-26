"""Durable signed-event inbox and read-only reconciliation; no payment retries."""

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import delete, select

from . import account_recovery, billing, billing_apple, billing_paddle, error_reporting
from .common import Problem, fields
from .config import settings
from .db import transaction
from .models import (
    AccountChallenge,
    BillingAccount,
    BillingEvent,
    BillingOrder,
    BillingSubscription,
    MailDelivery,
    PublicRateLimit,
    ServiceIntegration,
    now,
)


def facts_for(provider, facts):
    if provider == "apple":
        return billing_apple.current(
            facts["transaction_id"],
            expected_token=facts.get("account_token"),
            expected_original=facts.get("subscription_id"),
        )
    if facts.get("transaction_id"):
        return billing_paddle.transaction(facts["transaction_id"], expected_token=facts.get("account_token"))[
            0
        ]
    if facts.get("subscription_id"):
        return billing_paddle.subscription(
            facts["subscription_id"], expected_token=facts.get("account_token")
        )
    return []


def process_event():
    if settings().environment == "restore":
        return False
    with transaction() as db:
        row = db.scalar(
            select(BillingEvent)
            .where(
                BillingEvent.state.in_(["queued", "retry", "processing"]),
                BillingEvent.next_attempt_at <= now(),
            )
            .order_by(BillingEvent.next_attempt_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if not row:
            return False
        row.state, row.attempts, row.next_attempt_at = (
            "processing",
            row.attempts + 1,
            now() + timedelta(minutes=5),
        )
        identity, generation, provider, facts = row.id, row.attempts, row.provider, row.facts
    error = None
    try:
        verified = facts_for(provider, facts) if facts else []
        with transaction() as db:
            row = db.get(BillingEvent, identity, with_for_update=True)
            if row.state != "processing" or row.attempts != generation:
                return True
            for fact in verified:
                billing.apply_fact(db, fact)
            row.state, row.error_code, row.finished_at = "processed", None, now()
    except Exception as exc:
        error_reporting.capture(exc, "billing", route="event")
        error = exc.code if isinstance(exc, Problem) else "billing_processing_failed"
    if error:
        with transaction() as db:
            row = db.get(BillingEvent, identity, with_for_update=True)
            if row.state == "processing" and row.attempts == generation:
                row.error_code = error
                row.state = "needs_review" if row.attempts >= 8 else "retry"
                row.next_attempt_at = now() + timedelta(seconds=min(3600, 30 * 2**row.attempts))
    return True


def reconcile(subscription_id, *, owner_id=None):
    if settings().environment == "restore":
        raise Problem("restore_fenced", "恢复环境不能核对外部订阅", 409)
    with transaction() as db:
        sub = db.get(BillingSubscription, subscription_id)
        if not sub or owner_id and sub.owner_id != owner_id:
            raise Problem("not_found", "订阅不存在", 404)
        token = db.get(BillingAccount, sub.owner_id).apple_token
        provider, external_id = sub.provider, sub.external_id
    try:
        facts = (
            billing_apple.current(external_id, expected_token=token, expected_original=external_id)
            if provider == "apple"
            else billing_paddle.subscription(external_id, expected_token=token)
        )
        with transaction() as db:
            for fact in facts:
                billing.apply_fact(db, fact, owner_id=owner_id)
            sub = db.get(BillingSubscription, subscription_id)
            sub.reconciled_at, sub.last_error = now(), None
            sub.next_check_at = now() + timedelta(
                minutes=15 if sub.status in {"active", "grace", "billing_retry"} else 1440
            )
            return fields(sub, "id", "status", "period_end", "auto_renew", "last_error", "version")
    except Exception as exc:
        with transaction() as db:
            sub = db.get(BillingSubscription, subscription_id, with_for_update=True)
            sub.last_error = exc.code if isinstance(exc, Problem) else "billing_processing_failed"
            sub.next_check_at = now() + timedelta(minutes=15)
        if isinstance(exc, Problem):
            raise
        raise Problem("billing_processing_failed", "订阅核对失败，请稍后重试", 502) from None


def reconcile_one():
    with transaction() as db:
        sub = db.scalar(
            select(BillingSubscription)
            .where(BillingSubscription.next_check_at <= now())
            .order_by(BillingSubscription.next_check_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if not sub:
            return False
        identity = sub.id
        sub.next_check_at = now() + timedelta(minutes=5)
    try:
        reconcile(identity)
    except Problem as error:
        error_reporting.capture(error, "billing", route="reconcile")
    return True


def fence(*, restored=False):
    with transaction() as db:
        for row in db.scalars(
            select(MailDelivery).where(
                MailDelivery.state == "sending"
                if not restored
                else MailDelivery.state.in_(["sending", "queued"])
            )
        ):
            row.state, row.error_code, row.payload = (
                "unknown",
                "restore_fenced" if restored else "delivery_interrupted",
                None,
            )
        for row in db.scalars(select(BillingOrder).where(BillingOrder.state == "creating")):
            row.state, row.error_code = "unknown", "creation_interrupted"
        if restored:
            for row in db.scalars(select(BillingAccount)):
                row.sandbox_enabled, row.version = False, row.version + 1
            for row in db.scalars(select(AccountChallenge).where(AccountChallenge.used_at.is_(None))):
                row.used_at = now()
            for row in db.scalars(select(BillingEvent).where(BillingEvent.state != "processed")):
                row.state, row.error_code = "needs_review", "restore_fenced"
    if restored:
        with transaction(vault=True) as db:
            for row in db.scalars(select(ServiceIntegration)):
                row.enabled, row.version = False, row.version + 1


def cleanup():
    if settings().environment == "restore":
        return
    with transaction() as db:
        # No long-term retention of recovery tokens or message bodies.
        cutoff = now() - timedelta(days=1)
        for row in db.scalars(
            select(MailDelivery).where(MailDelivery.created_at < cutoff, MailDelivery.payload.is_not(None))
        ):
            row.payload, row.state = None, "expired"
        stale = list(db.scalars(select(AccountChallenge.id).where(AccountChallenge.expires_at < cutoff)))
        if stale:
            db.execute(delete(MailDelivery).where(MailDelivery.challenge_id.in_(stale)))
            db.execute(delete(AccountChallenge).where(AccountChallenge.id.in_(stale)))
        db.execute(delete(PublicRateLimit).where(PublicRateLimit.window_start < now() - timedelta(days=2)))
    from .maintenance import run_cleanup

    run_cleanup()


async def loop():
    counter = 0
    while True:
        try:
            await asyncio.to_thread(process_event)
            await asyncio.to_thread(account_recovery.deliver_one)
            if counter % 6 == 0:
                await asyncio.to_thread(reconcile_one)
            if counter % 360 == 0:
                await asyncio.to_thread(cleanup)
        except Exception as error:
            error_reporting.capture(error, "billing", route="maintenance")
            logging.getLogger(__name__).warning("Billing maintenance failed; durable records remain queued")
        counter += 1
        await asyncio.sleep(5)
