import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from knowledgecenter import billing, billing_apple, billing_paddle, billing_runtime, membership, metering
from knowledgecenter.common import Problem
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    BillingAccount,
    BillingEvent,
    BillingOrder,
    BillingProduct,
    BillingQuotaPeriod,
    BillingSubscription,
    BillingTransaction,
    MembershipPlan,
    TokenCharge,
    User,
    now,
)


def seed(user, *, provider="apple", months=1):
    with transaction() as db:
        membership.defaults(db)
        plan = MembershipPlan(
            name="Synthetic VIP",
            kind="vip",
            limits={**membership.Limits().model_dump(mode="json"), "token_limit": 10000},
            enabled=True,
        )
        db.add(plan)
        db.flush()
        account = billing.billing_account(db, user)
        account.sandbox_enabled = True
        product = BillingProduct(
            provider=provider,
            external_id="cn.tabll.knowledgecenter.vip.monthly" if provider == "apple" else "pri_" + "a" * 26,
            name="Synthetic monthly",
            plan_id=plan.id,
            snapshot=membership.public_plan(plan),
            amount=Decimal("6"),
            currency="CNY",
            months=months,
            quota_mode="month",
            enabled=True,
        )
        db.add(product)
        db.flush()
        return product.id, account.apple_token


def fact(token, **changes):
    start = now() - timedelta(days=2)
    return billing.VerifiedFact.model_validate(
        dict(
            provider="apple",
            transaction_id="10000000000001",
            subscription_id="10000000000001",
            product_id="cn.tabll.knowledgecenter.vip.monthly",
            account_token=token,
            amount="6",
            currency="CNY",
            period_start=start,
            period_end=start + timedelta(days=30),
            observed_at=now(),
            **changes,
        )
    )


def request(client, path, value, method="POST", key=None):
    return client.request(
        method, "/api/v1/" + path, json=value, headers={"Idempotency-Key": key or str(uuid4())}
    )


def test_sandbox_isolated_and_verified_receipt_idempotency(client, user, monkeypatch):
    product, token = seed(user)
    value = fact(token)
    monkeypatch.setattr(billing_apple, "claim", lambda *a: [value])
    for _ in range(2):
        result = request(client, "billing/apple/claim", {"signed_transaction": "synthetic-" * 20})
        assert result.status_code == 200, result.text
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(BillingTransaction)) == 1
        assert db.scalar(select(func.count()).select_from(BillingSubscription)) == 1
        assert membership.entitlement(db, db.get(User, user))["kind"] == "legacy"
        assert billing.entitlement(db, db.get(User, user), preview=True)["kind"] == "vip"
    monkeypatch.setattr(settings(), "billing_sandbox_entitlements", True)
    with transaction() as db:
        charge_id = metering.reserve(db, user, "test-quota", "assistant", "synthetic", 9000)
        assert db.get(TokenCharge, charge_id).quota_period_id
    with transaction() as db, pytest.raises(Problem, match="剩余"):
        metering.reserve(db, user, "test-too-much", "assistant", "synthetic", 2000)
    monkeypatch.setattr(settings(), "environment", "production")
    with transaction() as db:
        assert membership.entitlement(db, db.get(User, user))["kind"] == "legacy"


def test_cross_account_claim_and_missing_tester_denied(client, user, monkeypatch):
    _, token = seed(user)
    value = fact(str(uuid4()))
    monkeypatch.setattr(billing_apple, "claim", lambda *a: [value])
    assert request(client, "billing/apple/claim", {"signed_transaction": "s" * 120}).status_code == 409
    with transaction() as db:
        db.get(BillingAccount, user).sandbox_enabled = False
    assert request(client, "billing/apple/claim", {"signed_transaction": "s" * 120}).status_code == 403
    assert client.get("/api/v1/billing").json()["apple_account_token"] is None


def test_late_refund_does_not_revoke_new_renewal(user):
    _, token = seed(user)
    old = fact(token)
    renewal = old.model_copy(
        update={
            "transaction_id": "10000000000002",
            "period_start": old.period_end,
            "period_end": old.period_end + timedelta(days=30),
            "observed_at": now() + timedelta(seconds=1),
        }
    )
    refund = old.model_copy(
        update={
            "status": "revoked",
            "refunded_amount": Decimal(6),
            "observed_at": now() + timedelta(seconds=2),
        }
    )
    with transaction() as db:
        for item in [old, renewal, refund]:
            billing.apply_fact(db, item)
        sub = db.scalar(select(BillingSubscription))
        assert sub.status == "active" and sub.period_start == renewal.period_start
        assert (
            db.scalar(
                select(BillingTransaction).where(BillingTransaction.external_id == old.transaction_id)
            ).state
            == "refunded"
        )
        assert sub.quota_anchor == renewal.period_start


def test_out_of_order_snapshot_refund_and_currency_conflict(user):
    product, token = seed(user)
    value = fact(token)
    with transaction() as db:
        billing.apply_fact(db, value)
    with transaction() as db:
        p = db.get(BillingProduct, product)
        p.snapshot = {**p.snapshot, "limits": {**p.snapshot["limits"], "token_limit": 999999}}
        billing.apply_fact(
            db,
            value.model_copy(
                update={"observed_at": value.observed_at - timedelta(seconds=1), "status": "expired"}
            ),
        )
        assert db.scalar(select(BillingSubscription)).snapshot["plan"]["limits"]["token_limit"] == 10000
        assert db.scalar(select(BillingSubscription)).status == "active"
    with transaction() as db, pytest.raises(Problem, match="冲突"):
        billing.apply_fact(db, value.model_copy(update={"currency": "USD"}))


def test_calendar_quota_month_end_leap_and_annual(user, monkeypatch):
    _, token = seed(user, months=12)
    start = datetime(2028, 1, 31, 15, tzinfo=UTC)
    end = billing.add_months(start, 12)
    left, right = billing.quota_bounds(start, end, datetime(2028, 3, 1, tzinfo=UTC), "month", 30)
    assert left == datetime(2028, 2, 29, 15, tzinfo=UTC) and right == datetime(2028, 3, 31, 15, tzinfo=UTC)
    value = fact(token).model_copy(update={"period_start": start, "period_end": end})
    with transaction() as db:
        billing.apply_fact(db, value)
        ent = billing.entitlement(db, db.get(User, user), datetime(2028, 3, 1, tzinfo=UTC), preview=True)
        assert ent["period_start"] == left.isoformat() and ent["period_end"] == right.isoformat()
        assert db.scalar(select(func.count()).select_from(BillingQuotaPeriod)) == 1


def test_grace_keeps_last_quota_and_late_usage_does_not_reduce_renewal(user, monkeypatch):
    _, token = seed(user)
    moment = now()
    value = fact(token).model_copy(
        update={"period_start": moment - timedelta(days=30), "period_end": moment + timedelta(minutes=1)}
    )
    monkeypatch.setattr(settings(), "billing_sandbox_entitlements", True)
    with transaction() as db:
        billing.apply_fact(db, value)
        first = billing.entitlement(db, db.get(User, user), moment)
        db.add(
            TokenCharge(
                owner_id=user,
                reference="old-period",
                source="assistant",
                model="synthetic",
                state="unknown",
                reserved_tokens=5000,
                charged_tokens=5000,
                quota_period_id=first["quota_period_id"],
            )
        )
    grace = value.model_copy(
        update={"status": "grace", "grace_end": value.period_end + timedelta(days=3), "observed_at": now()}
    )
    with transaction() as db:
        billing.apply_fact(db, grace)
        ent = billing.entitlement(db, db.get(User, user), value.period_end + timedelta(days=1))
        assert ent["quota_period_id"] == first["quota_period_id"]
        assert datetime.fromisoformat(ent["period_end"]) == grace.grace_end
        assert membership.token_totals(db, user, ent)["used"] == 5000
        renewal = value.model_copy(
            update={
                "transaction_id": "10000000000002",
                "period_start": value.period_end,
                "period_end": value.period_end + timedelta(days=30),
                "observed_at": now(),
            }
        )
        billing.apply_fact(db, renewal)
        renewed = billing.entitlement(db, db.get(User, user), value.period_end + timedelta(days=1))
        assert renewed["quota_period_id"] != first["quota_period_id"]
        assert membership.token_totals(db, user, renewed)["used"] == 0
        assert billing.entitlement(db, db.get(User, user), renewal.period_end) is None


def test_apple_adapter_single_owner_money_and_revocation(monkeypatch):
    from appstoreserverlibrary.models.Environment import Environment

    token = str(uuid4())
    moment = now()
    timestamp = int(moment.timestamp() * 1000)
    tx = SimpleNamespace(
        transactionId="1001",
        originalTransactionId="1000",
        appAccountToken=UUID(token),
        productId="vip.monthly",
        type="Auto-Renewable Subscription",
        quantity=1,
        inAppOwnershipType="PURCHASED",
        price=12345,
        currency="CNY",
        purchaseDate=timestamp,
        expiresDate=timestamp + 3600000,
        revocationDate=timestamp,
        revocationPercentage=33333,
    )
    verify = SimpleNamespace(verify_and_decode_transaction=lambda _: tx)
    monkeypatch.setattr(billing_apple, "verifier", lambda _: verify)
    assert billing_apple.verify_transaction("signed", {}) is tx
    f = billing_apple.fact_from_transaction(tx, "revoked", moment)
    assert f.amount == Decimal("12.345") and f.refunded_amount == Decimal("4.1150")
    for key, value in [("quantity", 2), ("inAppOwnershipType", "FAMILY_SHARED"), ("appAccountToken", None)]:
        original = getattr(tx, key)
        setattr(tx, key, value)
        with pytest.raises(Problem):
            billing_apple.verify_transaction("signed", {})
        setattr(tx, key, original)
    monkeypatch.setattr(
        billing_apple.integrations, "get", lambda _: {"bundle_id": "cn.tabll.knowledgecenter"}
    )
    for environment, bundle in [
        (Environment.PRODUCTION, "cn.tabll.knowledgecenter"),
        (Environment.SANDBOX, "evil.bundle"),
    ]:
        response = SimpleNamespace(environment=environment, bundleId=bundle, data=[])
        monkeypatch.setattr(
            billing_apple,
            "client",
            lambda _: SimpleNamespace(get_all_subscription_statuses=lambda _: response),
        )
        with pytest.raises(Problem):
            billing_apple.current("1001", expected_token=token)


def test_apple_sdk_transaction_renewal_and_notification_round_trip(user, monkeypatch):
    from appstoreserverlibrary.models.LastTransactionsItem import LastTransactionsItem
    from appstoreserverlibrary.models.StatusResponse import StatusResponse
    from appstoreserverlibrary.models.SubscriptionGroupIdentifierItem import SubscriptionGroupIdentifierItem
    from appstoreserverlibrary.models.TransactionInfoResponse import TransactionInfoResponse

    _, token = seed(user)
    config = {"bundle_id": "cn.tabll.knowledgecenter"}
    app = {"bundleId": config["bundle_id"], "environment": "Sandbox"}
    timestamp = int(now().timestamp() * 1000)
    tx = {
        **app,
        "appAccountToken": token.upper(),
        "originalTransactionId": "1000",
        "transactionId": "1001",
        "productId": "cn.tabll.knowledgecenter.vip.monthly",
        "type": "Auto-Renewable Subscription",
        "inAppOwnershipType": "PURCHASED",
        "quantity": 1,
        "price": 6000,
        "currency": "CNY",
        "purchaseDate": timestamp,
        "expiresDate": timestamp + 3600000,
    }
    payloads = {
        "purchase": tx,
        "old": {**tx, "transactionId": "1000", "revocationDate": timestamp},
        "renewal": {"environment": "Sandbox", "originalTransactionId": "1000", "autoRenewStatus": 1},
        "notification": {
            "notificationUUID": str(uuid4()),
            "notificationType": "DID_RENEW",
            "data": {**app, "signedTransactionInfo": "purchase"},
        },
    }
    # Stub only the signed-envelope boundary and HTTP. Exercise Apple's public
    # decoder, typed models, bundle and environment validation on every call.
    monkeypatch.setattr(billing_apple.integrations, "get", lambda _: config)
    monkeypatch.setattr(billing_apple.SignedDataVerifier, "_decode_signed_object", lambda self, jws: payloads[jws])
    latest = LastTransactionsItem(
        originalTransactionId="1000", rawStatus=1, signedTransactionInfo="purchase", signedRenewalInfo="renewal"
    )
    statuses = StatusResponse(
        rawEnvironment="Sandbox", bundleId=config["bundle_id"],
        data=[SubscriptionGroupIdentifierItem(lastTransactions=[latest])],
    )
    api = SimpleNamespace(
        get_all_subscription_statuses=lambda _: statuses,
        get_transaction_info=lambda _: TransactionInfoResponse(signedTransactionInfo="old"),
    )
    monkeypatch.setattr(billing_apple, "client", lambda _: api)
    old, active = billing_apple.claim("old", token)
    assert old.status == "revoked" and old.refunded_amount == Decimal("6")
    assert active.account_token == UUID(token) and active.status == "active" and active.auto_renew
    external_id, kind, facts = billing_apple.notification("notification")
    assert external_id == payloads["notification"]["notificationUUID"] and kind == "DID_RENEW"
    assert facts == {"transaction_id": "1001", "subscription_id": "1000", "account_token": token}
    with transaction() as db:
        event_id = billing.record_event(db, "apple", external_id, kind, facts).id
    with transaction() as db:
        persisted = db.get(BillingEvent, event_id).facts
    assert billing_runtime.facts_for("apple", persisted)[0].account_token == UUID(token)
    with pytest.raises(Problem) as error:
        billing_apple.claim("purchase", str(uuid4()))
    assert error.value.code == "purchase_account_mismatch"
    for bad in ({"appAccountToken": "bad"}, {"bundleId": "other"}, {"environment": "Production"}):
        payloads["purchase"] = {**tx, **bad}
        with pytest.raises(Problem) as error:
            billing_apple.claim("purchase", token)
        assert error.value.code == "apple_transaction_invalid"


def test_paddle_callback_before_checkout_response_binds_original_order(user):
    product, token = seed(user, provider="paddle")
    with transaction() as db:
        p = db.get(BillingProduct, product)
        order = BillingOrder(
            owner_id=user,
            request_key="early",
            provider="paddle",
            product_id=p.id,
            state="creating",
            snapshot={"plan": p.snapshot, "quota_mode": "month", "product_version": 1},
        )
        db.add(order)
        db.flush()
        value = fact(token).model_copy(
            update={"provider": "paddle", "product_id": p.external_id, "order_id": UUID(order.id)}
        )
        billing.apply_fact(db, value)
        assert order.external_id == value.transaction_id and order.state == "paid"
        renewal = value.model_copy(
            update={
                "transaction_id": "second",
                "period_start": value.period_end,
                "period_end": value.period_end + timedelta(days=30),
                "observed_at": now(),
            }
        )
        billing.apply_fact(db, renewal)
        assert order.external_id == value.transaction_id


def test_event_dedupe_retry_and_terminal_processing(user, monkeypatch):
    _, token = seed(user)
    value = fact(token)
    with transaction() as db:
        a = billing.record_event(
            db, "apple", "unique-event", "DID_RENEW", {"transaction_id": value.transaction_id}
        )
        b = billing.record_event(
            db, "apple", "unique-event", "DID_RENEW", {"transaction_id": value.transaction_id}
        )
        assert a.id == b.id
        identity = a.id
    monkeypatch.setattr(billing_runtime, "facts_for", lambda *a: [value])
    assert billing_runtime.process_event()
    assert not billing_runtime.process_event()
    with transaction() as db:
        assert db.get(BillingEvent, identity).state == "processed"
        retry = billing.record_event(db, "apple", "retry-event", "DID_RENEW", {"transaction_id": "bad"})
        retry_id = retry.id

    def failure(*args):
        raise Problem("channel_down", "down", 502)

    monkeypatch.setattr(billing_runtime, "facts_for", failure)
    billing_runtime.process_event()
    with transaction() as db:
        row = db.get(BillingEvent, retry_id)
        assert row.state == "retry" and row.error_code == "channel_down"
        row.attempts = 7
        row.next_attempt_at = now() - timedelta(seconds=1)
    billing_runtime.process_event()
    with transaction() as db:
        assert db.get(BillingEvent, retry_id).state == "needs_review"


def test_invalid_apple_jws_and_no_xcode_or_live_trust(user, monkeypatch):
    config = {"bundle_id": "cn.tabll.knowledgecenter"}
    monkeypatch.setattr(billing_apple.integrations, "get", lambda kind: config)
    with pytest.raises(Problem):
        billing_apple.verify_transaction("not-a-signed-transaction", config)
    verifier = billing_apple.verifier(config)
    assert verifier._environment.value == "Sandbox"


def test_webhook_signature_and_replay_window(user, monkeypatch):
    import hashlib
    import hmac
    import time

    monkeypatch.setattr(billing_paddle.integrations, "get", lambda kind: {"webhook_secret": "synthetic-hook"})
    body = json.dumps(
        {
            "event_id": "evt_" + "a" * 26,
            "event_type": "transaction.completed",
            "data": {"id": "txn_" + "a" * 26},
        }
    ).encode()
    stamp = str(int(time.time()))
    signature = (
        "ts="
        + stamp
        + ";h1="
        + hmac.new(b"synthetic-hook", stamp.encode() + b":" + body, hashlib.sha256).hexdigest()
    )
    assert billing_paddle.webhook(body, signature)[1] == "transaction.completed"
    with pytest.raises(Problem):
        billing_paddle.webhook(body + b" ", signature)
    monkeypatch.setattr(billing_paddle.time, "time", lambda: int(stamp) + 10)
    with pytest.raises(Problem):
        billing_paddle.webhook(body, signature)


def test_admin_human_only_and_callback_bounded(client, user, monkeypatch):
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.get("/api/v1/admin/billing").status_code == 403
    assert (
        request(
            client, "admin/billing/testers/" + user, {"enabled": True, "expected_version": 1}, "PUT"
        ).status_code
        == 403
    )
    assert client.post("/api/v1/billing/callbacks/apple", content=b"a" * 140000).status_code == 413
    assert client.post("/api/v1/billing/callbacks/apple", json={"signedPayload": 42}).status_code == 422
    monkeypatch.setattr(billing_apple, "notification", lambda jws: ("evt-test", "TEST", {}))
    assert client.post("/api/v1/billing/callbacks/apple", json={"signedPayload": "test"}).status_code == 200


def test_unknown_checkout_never_replayed(client, user, monkeypatch):
    product, token = seed(user, provider="paddle")
    monkeypatch.setattr(billing_paddle.integrations, "get", lambda kind: {})
    calls = []

    def uncertain(*args):
        calls.append(1)
        raise TimeoutError()

    monkeypatch.setattr(billing_paddle, "create", uncertain)
    key = str(uuid4())
    for _ in range(2):
        response = request(client, "billing/checkout", {"product_id": product}, key=key)
        assert response.status_code == 200 and response.json()["state"] == "unknown"
    assert len(calls) == 1
    assert request(client, "billing/checkout", {"product_id": product}).status_code == 409


@pytest.mark.parametrize("failure", ["price", "network"])
def test_checkout_preflight_failure_does_not_block_new_attempt(client, user, monkeypatch, failure):
    product, _ = seed(user, provider="paddle")
    monkeypatch.setattr(billing_paddle.integrations, "get", lambda kind: {})
    calls = []

    def provider(method, path, **kwargs):
        calls.append(method)
        if failure == "network":
            raise Problem("paddle_unavailable", "synthetic outage", 502)
        return {"status": "archived"}

    monkeypatch.setattr(billing_paddle, "request", provider)
    key = str(uuid4())
    for request_key in [key, key, str(uuid4())]:
        response = request(client, "billing/checkout", {"product_id": product}, key=request_key)
        assert response.status_code == 200
        assert response.json()["state"] == "not_dispatched"
    assert calls == ["GET", "GET"]


def test_paddle_facts_require_server_owned_order(user):
    product, token = seed(user, provider="paddle")
    value = fact(token).model_copy(update={"provider": "paddle", "product_id": "pri_" + "a" * 26})
    with transaction() as db, pytest.raises(Problem, match="关联"):
        billing.apply_fact(db, value)
    with transaction() as db:
        p = db.get(BillingProduct, product)
        order = BillingOrder(
            owner_id=user,
            request_key="synthetic",
            provider="paddle",
            product_id=product,
            snapshot={"plan": p.snapshot, "quota_mode": "month"},
        )
        db.add(order)
        db.flush()
        identity = order.id
        result = billing.apply_fact(db, value.model_copy(update={"order_id": UUID(identity)}))
        assert result["status"] == "active"


def test_sandbox_url_rejects_live_and_injection():
    assert billing_paddle.validate_checkout_url("https://sandbox.pay.paddle.io/checkout/hsc_abc")
    for value in [
        "https://pay.paddle.io/checkout/hsc_abc",
        "https://sandbox.pay.paddle.io.evil.test/checkout/hsc_abc",
        "https://a@sandbox.pay.paddle.io/checkout/hsc_abc",
        "https://sandbox.pay.paddle.io/checkout/hsc_abc?price_id=other",
    ]:
        with pytest.raises(Problem):
            billing_paddle.validate_checkout_url(value)
