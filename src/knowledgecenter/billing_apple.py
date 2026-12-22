"""Apple sandbox only. Verify JWS with Apple's library, then query authoritative status."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from appstoreserverlibrary.api_client import AppStoreServerAPIClient
from appstoreserverlibrary.models.Environment import Environment
from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier

from . import integrations
from .billing import VerifiedFact
from .common import Problem
from .models import now


def verifier(config):
    root = Path(__file__).with_name("certificates") / "AppleRootCA-G3.cer"
    return SignedDataVerifier(
        [root.read_bytes()], True, Environment.SANDBOX, config["bundle_id"], config.get("app_apple_id")
    )


def client(config):
    return AppStoreServerAPIClient(
        config["private_key"].encode(),
        config["key_id"],
        config["issuer_id"],
        config["bundle_id"],
        Environment.SANDBOX,
    )


def stamp(value):
    if value is None:
        return None
    return datetime.fromtimestamp(value / 1000, UTC)


def verify_transaction(jws, config):
    try:
        tx = verifier(config).verify_and_decode_transaction(jws)
        if not tx.transactionId or not tx.originalTransactionId or not tx.productId:
            raise ValueError()
        # SDK 4 structures the signed account token as a UUID. Keep it typed
        # through ownership checks and only serialize at the JSON inbox boundary.
        if not isinstance(tx.appAccountToken, UUID):
            raise ValueError()
        if getattr(tx.type, "value", tx.type) != "Auto-Renewable Subscription":
            raise ValueError()
        if tx.quantity != 1 or getattr(tx.inAppOwnershipType, "value", tx.inAppOwnershipType) != "PURCHASED":
            raise ValueError()
        return tx
    except Exception:
        raise Problem("apple_transaction_invalid", "无法验证 Apple 沙盒购买记录或账户归属", 422) from None


def notification(jws):
    config = integrations.get("apple")
    try:
        decoded = verifier(config).verify_and_decode_notification(jws)
        if not decoded.notificationUUID or not decoded.data:
            raise ValueError()
        kind = str(getattr(decoded.notificationType, "value", decoded.notificationType))
        if kind == "TEST":
            return decoded.notificationUUID, kind, {}
        if not decoded.data.signedTransactionInfo:
            raise ValueError()
        tx = verify_transaction(decoded.data.signedTransactionInfo, config)
        return (
            decoded.notificationUUID,
            kind,
            {
                "transaction_id": tx.transactionId,
                "subscription_id": tx.originalTransactionId,
                "account_token": str(tx.appAccountToken),
            },
        )
    except Exception:
        raise Problem("apple_notification_invalid", "Apple 通知验签失败", 422) from None


def current(transaction_id, *, expected_token=None, expected_original=None):
    observed = now()
    config = integrations.get("apple")
    if not transaction_id or len(transaction_id) > 200 or not transaction_id.isdecimal():
        raise Problem("invalid_transaction_id", "Apple 交易编号无效", 422)
    try:
        response = client(config).get_all_subscription_statuses(transaction_id)
        if response.environment != Environment.SANDBOX or response.bundleId != config["bundle_id"]:
            raise ValueError()
        facts = []
        for group in response.data or []:
            for item in group.lastTransactions or []:
                if expected_original and item.originalTransactionId != expected_original:
                    continue
                tx = verify_transaction(item.signedTransactionInfo, config)
                if tx.originalTransactionId != item.originalTransactionId:
                    raise ValueError()
                if expected_token and tx.appAccountToken != UUID(expected_token):
                    raise Problem("purchase_account_mismatch", "购买记录不属于此项目账户", 409)
                renewal = (
                    verifier(config).verify_and_decode_renewal_info(item.signedRenewalInfo)
                    if item.signedRenewalInfo
                    else None
                )
                if renewal and renewal.originalTransactionId != tx.originalTransactionId:
                    raise ValueError()
                status = {1: "active", 2: "expired", 3: "billing_retry", 4: "grace", 5: "revoked"}.get(
                    item.rawStatus
                )
                if not status:
                    raise ValueError()
                facts.append(
                    fact_from_transaction(
                        tx,
                        status,
                        observed,
                        auto_renew=bool(renewal.rawAutoRenewStatus) if renewal else None,
                        grace_end=stamp(renewal.gracePeriodExpiresDate) if renewal else None,
                    )
                )
        # Persist an old refunded transaction as well as the current renewal. An
        # older refund must neither disappear from billing nor revoke its successor.
        if facts and all(f.transaction_id != transaction_id for f in facts):
            old = verify_transaction(
                client(config).get_transaction_info(transaction_id).signedTransactionInfo, config
            )
            if expected_token and old.appAccountToken != UUID(expected_token):
                raise Problem("purchase_account_mismatch", "购买记录不属于此项目账户", 409)
            if expected_original and old.originalTransactionId != expected_original:
                raise ValueError()
            facts.insert(
                0, fact_from_transaction(old, "revoked" if old.revocationDate else "expired", observed)
            )
        if not facts:
            raise Problem("apple_subscription_missing", "Apple 尚未返回此订阅，请稍后恢复购买", 409)
        return facts
    except Problem:
        raise
    except Exception:
        raise Problem(
            "apple_status_unavailable", "暂时无法核对 Apple 沙盒状态，购买不会被重复发起", 502
        ) from None


def claim(jws, expected_token):
    config = integrations.get("apple")
    tx = verify_transaction(jws, config)
    if tx.appAccountToken != UUID(expected_token):
        raise Problem("purchase_account_mismatch", "请登录购买时使用的项目账户", 409)
    return current(
        tx.transactionId, expected_token=expected_token, expected_original=tx.originalTransactionId
    )


def fact_from_transaction(tx, status, observed, *, auto_renew=None, grace_end=None):
    if tx.price is None or not tx.currency or not tx.purchaseDate or not tx.expiresDate:
        raise Problem("billing_fact_incomplete", "Apple 尚未返回完整交易信息，请稍后核对", 409)
    amount = Decimal(tx.price) / 1000
    percentage = getattr(tx, "revocationPercentage", None)
    refunded = amount if tx.revocationDate else Decimal(0)
    if percentage is not None:
        refunded = min(amount, amount * Decimal(percentage) / 100000)
    return VerifiedFact(
        provider="apple",
        transaction_id=tx.transactionId,
        subscription_id=tx.originalTransactionId,
        product_id=tx.productId,
        account_token=tx.appAccountToken,
        amount=amount,
        currency=tx.currency,
        period_start=stamp(tx.purchaseDate),
        period_end=stamp(tx.expiresDate),
        observed_at=observed,
        status=status,
        auto_renew=auto_renew,
        grace_end=grace_end,
        refunded_amount=refunded.quantize(Decimal("0.0001")),
    )
