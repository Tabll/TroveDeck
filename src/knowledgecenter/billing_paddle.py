"""Paddle sandbox transport. Fixed origin, signed webhooks and server-owned checkout IDs."""

import hashlib
import hmac
import json
import re
import time
from datetime import datetime
from decimal import Decimal
from uuid import UUID

import httpx

from . import integrations
from .billing import VerifiedFact
from .common import Problem
from .models import now

ORIGIN = "https://sandbox-api.paddle.com"


class CheckoutNotDispatched(Problem):
    """The read-only price preflight failed before creating an external order."""


def request(method, path, *, body=None, params=None, paginate_guard=False):
    config = integrations.get("paddle")
    try:
        with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
            response = client.request(
                method,
                ORIGIN + path,
                params=params,
                json=body,
                headers={"Authorization": "Bearer " + config["api_key"], "Paddle-Version": "1"},
            )
            if response.status_code not in (200, 201):
                raise ValueError()
            if len(response.content) > 2_000_000:
                raise ValueError()
            result = response.json()
            if paginate_guard and result.get("meta", {}).get("pagination", {}).get("has_more"):
                raise Problem(
                    "billing_pagination_required", "渠道退款记录超过单次核对上限，需要人工核对", 409
                )
            return result["data"]
    except Problem:
        raise
    except Exception:
        raise Problem("paddle_unavailable", "暂时无法核对网页支付沙盒，请稍后查询原订单", 502) from None


def identifier(value, prefix):
    if not re.fullmatch(prefix + r"_[a-z0-9]{26}", value or ""):
        raise Problem("invalid_billing_identifier", "渠道编号无效", 422)
    return value


def create(order, product, account_token):
    try:
        validate_price(product)
    except Problem as exc:
        raise CheckoutNotDispatched(exc.code, exc.message, exc.status) from None
    return request(
        "POST",
        "/transactions",
        body={
            "items": [{"price_id": product.external_id, "quantity": 1}],
            "collection_mode": "automatic",
            "custom_data": {"kc_order_id": order.id, "kc_account_token": account_token},
        },
    )


def validate_price(product):
    price = request("GET", "/prices/" + identifier(product.external_id, "pri"))
    cycle = price.get("billing_cycle") or {}
    price_months = cycle.get("frequency", 0) * (
        12 if cycle.get("interval") == "year" else 1 if cycle.get("interval") == "month" else 0
    )
    unit = price.get("unit_price") or {}
    if (
        price.get("status") != "active"
        or price_months != product.months
        or unit.get("currency_code") != product.currency
        or money(unit.get("amount", "-1"), product.currency) != product.amount
    ):
        raise Problem("product_price_mismatch", "渠道价格、币种或订阅周期与后台商品不一致，请管理员核对", 409)


def validate_checkout_url(url):
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"sandbox.pay.paddle.io", "sandbox-pay.paddle.io"}
        or parsed.port
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or not re.fullmatch(r"/checkout/hsc_[a-z0-9_]+", parsed.path)
    ):
        raise Problem(
            "sandbox_checkout_required",
            "请填写 Paddle 沙盒的原始托管收银台链接，不能使用正式地址或自定义域名",
            422,
        )
    return url


def checkout_url(transaction_id):
    from urllib.parse import urlencode

    config = integrations.get("paddle")
    return (
        validate_checkout_url(config["checkout_url"])
        + "?"
        + urlencode({"transaction_id": identifier(transaction_id, "txn"), "locale": "zh-Hans"})
    )


def webhook(raw, signature):
    config = integrations.get("paddle")
    try:
        pieces = [part.split("=", 1) for part in signature.split(";")]
        timestamps = [value for key, value in pieces if key == "ts"]
        hashes = [value for key, value in pieces if key == "h1"]
        if len(timestamps) != 1 or abs(time.time() - int(timestamps[0])) > 5:
            raise ValueError()
        wanted = hmac.new(
            config["webhook_secret"].encode(), timestamps[0].encode() + b":" + raw, hashlib.sha256
        ).hexdigest()
        if not any(hmac.compare_digest(wanted, value) for value in hashes):
            raise ValueError()
        payload = json.loads(raw)
        event_id = identifier(payload["event_id"], "evt")
        kind, data = payload["event_type"], payload["data"]
        facts = {}
        if kind.startswith("transaction."):
            facts["transaction_id"] = identifier(data["id"], "txn")
        elif kind.startswith("subscription."):
            facts["subscription_id"] = identifier(data["id"], "sub")
        elif kind.startswith("adjustment."):
            facts["transaction_id"] = identifier(data["transaction_id"], "txn")
        return event_id, str(kind)[:100], facts
    except Exception:
        raise Problem("paddle_signature_invalid", "网页支付通知验签失败", 422) from None


def money(value, currency):
    # Supported initial catalog currencies; don't assume every currency has two decimals.
    places = {
        "JPY": 0,
        "KRW": 0,
        "USD": 2,
        "CNY": 2,
        "EUR": 2,
        "GBP": 2,
        "HKD": 2,
        "SGD": 2,
        "AUD": 2,
        "CAD": 2,
    }
    if currency not in places:
        raise Problem("billing_currency_unsupported", "此币种尚未配置精度规则", 409)
    return Decimal(value) / (10 ** places[currency])


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def transaction(transaction_id, *, expected_token=None):
    observed = now()
    tx = request("GET", "/transactions/" + identifier(transaction_id, "txn"))
    if tx.get("status") != "completed":
        return [], tx
    sub = request("GET", "/subscriptions/" + identifier(tx.get("subscription_id"), "sub"))
    try:
        token = UUID(tx["custom_data"]["kc_account_token"])
        if expected_token and token != UUID(expected_token):
            raise ValueError()
        items = tx["items"]
        if len(items) != 1 or items[0]["quantity"] != 1:
            raise ValueError()
        window = tx.get("billing_period")
        if not window:
            raise ValueError()
        currency = tx["currency_code"]
        amount = money(tx["details"]["totals"]["total"], currency)
        refunds = request(
            "GET", "/adjustments", params={"transaction_id": tx["id"], "per_page": 100}, paginate_guard=True
        )
        refunded = sum(
            (
                money(a["totals"]["total"], currency)
                for a in refunds
                if a["status"] == "approved" and a["action"] in {"refund", "chargeback"}
            ),
            Decimal(0),
        )
        status = (
            "active"
            if sub["status"] in {"active", "trialing"}
            else {"past_due": "billing_retry", "paused": "paused", "canceled": "expired"}.get(
                sub["status"], "expired"
            )
        )
        if amount > 0 and refunded >= amount:
            status = "revoked"
        auto_renew = (
            sub["status"] != "canceled" and (sub.get("scheduled_change") or {}).get("action") != "cancel"
        )
        fact = VerifiedFact(
            provider="paddle",
            transaction_id=tx["id"],
            subscription_id=sub["id"],
            product_id=items[0]["price"]["id"],
            account_token=token,
            amount=amount,
            currency=currency,
            period_start=parse_time(window["starts_at"]),
            period_end=parse_time(window["ends_at"]),
            observed_at=observed,
            status=status,
            auto_renew=auto_renew,
            refunded_amount=min(amount, refunded),
            order_id=UUID(tx["custom_data"]["kc_order_id"]),
        )
        return [fact], tx
    except Problem:
        raise
    except Exception:
        raise Problem(
            "paddle_fact_incomplete", "渠道交易资料不完整或不属于当前账户，请核对原订单", 409
        ) from None


def subscription(subscription_id, *, expected_token=None):
    identifier(subscription_id, "sub")
    rows = request(
        "GET",
        "/transactions",
        params={
            "subscription_id": subscription_id,
            "status": "completed",
            "order_by": "billed_at[DESC]",
            "per_page": 1,
        },
    )
    if not rows:
        return []
    return transaction(rows[0]["id"], expected_token=expected_token)[0]


def portal(subscription_id):
    sub = request("GET", "/subscriptions/" + identifier(subscription_id, "sub"))
    customer = identifier(sub["customer_id"], "ctm")
    result = request(
        "POST", "/customers/" + customer + "/portal-sessions", body={"subscription_ids": [subscription_id]}
    )
    url = result["urls"]["general"]["overview"]
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "sandbox-customer-portal.paddle.com":
        raise Problem("portal_url_invalid", "渠道返回的管理地址无效", 502)
    return url
