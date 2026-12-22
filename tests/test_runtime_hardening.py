"""Regressions for proxy-aware durable rate limits, SSE delta batching/wakeup, and TTL cleanup."""

import asyncio
import time
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from knowledgecenter import (
    assistant_providers as providers,
)
from knowledgecenter import (
    assistant_runtime as runtime,
)
from knowledgecenter import (
    auth,
    billing_runtime,
    maintenance,
)
from knowledgecenter.config import settings
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    AssistantConversation,
    AssistantEvent,
    AssistantRun,
    AssistantUsage,
    Idempotency,
    Outbox,
    PublicRateLimit,
    WebSession,
    now,
)


@pytest.fixture(autouse=True)
def stop_assistant_after_test(request):
    yield
    if "client" in request.fixturenames:
        client = request.getfixturevalue("client")
        client.portal.call(runtime.shutdown)
        runtime.stopping = False


def _request(peer, headers=None):
    return SimpleNamespace(
        client=SimpleNamespace(host=peer) if peer is not None else None,
        headers={k.lower(): v for k, v in (headers or {}).items()},
    )


def test_client_ip_respects_trusted_proxy_and_blocks_spoofing(monkeypatch):
    monkeypatch.setattr(settings(), "trusted_proxy_cidrs", "")
    assert (
        auth.client_ip(_request("172.18.0.14", {"X-Forwarded-For": "198.51.100.7"})) == "172.18.0.14"
    )

    monkeypatch.setattr(settings(), "trusted_proxy_cidrs", "172.18.0.0/16,172.17.0.0/16,127.0.0.0/8,::1/128")
    # Untrusted direct caller cannot spoof headers.
    assert (
        auth.client_ip(_request("203.0.113.5", {"X-Forwarded-For": "198.51.100.7", "X-Real-IP": "1.2.3.4"}))
        == "203.0.113.5"
    )
    # Rightmost untrusted IP wins; attacker-prepended left entry is ignored.
    assert (
        auth.client_ip(
            _request("172.18.0.14", {"X-Forwarded-For": "1.1.1.1, 198.51.100.7, 172.17.0.1"})
        )
        == "198.51.100.7"
    )
    # IPv4-mapped IPv6 peer and IPv6 canonical compression.
    assert (
        auth.client_ip(_request("::ffff:172.18.0.14", {"X-Forwarded-For": "2001:0db8::0001, 127.0.0.1"}))
        == "2001:db8::1"
    )
    # Garbage stops walking safely and falls back to X-Real-IP when valid.
    assert (
        auth.client_ip(_request("172.18.0.14", {"X-Forwarded-For": "198.51.100.9, not-an-ip", "X-Real-IP": "198.51.100.8"}))
        == "198.51.100.8"
    )
    # All-trusted chain stays bounded to valid IP without crashing.
    assert (
        auth.client_ip(_request("172.18.0.14", {"X-Forwarded-For": "127.0.0.1, 172.17.0.1"}))
        == "127.0.0.1"
    )


def test_proxy_rate_limit_isolates_clients_and_caps_memory(client, user, monkeypatch):
    monkeypatch.setattr(settings(), "trusted_proxy_cidrs", "172.18.0.0/16")

    # Simulate two distinct external clients behind the same Nginx container IP.
    monkeypatch.setattr(auth, "client_ip", lambda req: req.headers.get("x-test-ip", "198.51.100.1"))
    for i in range(10):
        resp = client.post(
            "/api/v1/auth/login",
            json={"username": f"attacker-{i}", "password": "wrong-password-value"},
            headers={"X-Test-IP": "198.51.100.10"},
        )
        assert resp.status_code == 401
    # 11th attempt from the same real IP is rate-limited.
    blocked = client.post(
        "/api/v1/auth/login",
        json={"username": "other-user", "password": "wrong-password-value"},
        headers={"X-Test-IP": "198.51.100.10"},
    )
    assert blocked.status_code == 429
    # A different client IP behind the same reverse proxy is unaffected and can log in.
    ok = client.post(
        "/api/v1/auth/login",
        json={"username": "owner", "password": "synthetic-login-password"},
        headers={"X-Test-IP": "198.51.100.20"},
    )
    assert ok.status_code == 200
    # Recovery consume route also isolates per-client IPs via PublicRateLimit.
    for _ in range(20):
        client.post(
            "/api/v1/auth/recovery/consume",
            json={"token": "a" * 48, "purpose": "verify"},
            headers={"X-Test-IP": "198.51.100.30"},
        )
    assert (
        client.post(
            "/api/v1/auth/recovery/consume",
            json={"token": "a" * 48, "purpose": "verify"},
            headers={"X-Test-IP": "198.51.100.30"},
        ).status_code
        == 429
    )
    assert (
        client.post(
            "/api/v1/auth/recovery/consume",
            json={"token": "a" * 48, "purpose": "verify"},
            headers={"X-Test-IP": "198.51.100.40"},
        ).status_code
        == 422
    )
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(PublicRateLimit)) >= 2
    # Bounded LRU eviction prevents unbounded memory growth under key-flooding.
    monkeypatch.setattr(auth, "MAX_ATTEMPT_KEYS", 4)
    auth.attempts.clear()
    for i in range(10):
        auth.rate_limit(f"flood:{i}")
    assert len(auth.attempts) <= 4


def test_sse_delta_batching_reduces_writes_and_preserves_partial_output(client, user, monkeypatch):
    from test_assistant import begin, connection, wait_run

    async def fast_stream(conn, history, tools, effort, accumulator):
        # Emit 40 tiny rapid deltas; batching must coalesce them into far fewer DB event rows.
        for i in range(20):
            for item in accumulator.feed(
                {"id": "batch-resp", "choices": [{"index": 0, "delta": {"reasoning_content": f"思{i}"}, "finish_reason": None}]}
            ):
                yield item
        for i in range(20):
            for item in accumulator.feed(
                {"id": "batch-resp", "choices": [{"index": 0, "delta": {"content": f"字{i}"}, "finish_reason": None}]}
            ):
                yield item
        for item in accumulator.feed(
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
        ):
            yield item
        for item in accumulator.feed(
            {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 40}}
        ):
            yield item

    monkeypatch.setattr(providers, "stream_model", fast_stream)
    model = connection(client)
    run = begin(client, model, prompt="批量测试")
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assert done["first_event_at"] is not None
    reasoning_block = next(b for b in done["blocks"] if b["kind"] == "reasoning")
    text_block = next(b for b in done["blocks"] if b["kind"] == "text")
    assert reasoning_block["text"] == "".join(f"思{i}" for i in range(20))
    assert text_block["text"] == "".join(f"字{i}" for i in range(20))
    with transaction() as db:
        delta_rows = db.scalar(
            select(func.count())
            .select_from(AssistantEvent)
            .where(AssistantEvent.run_id == run["id"], AssistantEvent.kind == "delta")
        )
        # 40 raw provider chunks should coalesce well below 20 DB rows.
        assert 1 <= delta_rows < 20
    replay = client.get(f"/api/v1/assistant/runs/{run['id']}/events").text
    assert "字19" in replay and "思19" in replay

    # Mid-stream failure must still flush buffered partial deltas before marking failed.
    async def failing_stream(conn, history, tools, effort, accumulator):
        for piece in ("第一段", "第二段", "第三段"):
            for item in accumulator.feed(
                {"id": "fail-resp", "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]}
            ):
                yield item
        raise RuntimeError("synthetic mid-stream failure")

    monkeypatch.setattr(providers, "stream_model", failing_stream)
    failed_run = begin(client, model, prompt="中断测试")
    failed = wait_run(client, failed_run["id"])
    assert failed["state"] == "failed"
    assert any("第一段第二段第三段" in b.get("text", "") for b in failed["blocks"])


def test_sse_wakeup_is_prompt_and_pruned_terminal_run_terminates(client, user, monkeypatch):
    from test_assistant import begin, connection, wait_run

    async def paced_stream(conn, history, tools, effort, accumulator):
        for piece in ("快", "速", "唤", "醒"):
            await asyncio.sleep(0.05)
            for item in accumulator.feed(
                {"id": "wake-resp", "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]}
            ):
                yield item
        for item in accumulator.feed(
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
        ):
            yield item
        for item in accumulator.feed(
            {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 4}}
        ):
            yield item

    monkeypatch.setattr(providers, "stream_model", paced_stream)
    model = connection(client)
    started = time.monotonic()
    run = begin(client, model, prompt="实时流")
    with client.stream("GET", f"/api/v1/assistant/runs/{run['id']}/events") as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    elapsed = time.monotonic() - started
    assert "快速唤醒" in body or ("快" in body and "醒" in body)
    # With in-process wakeup, the full stream completes well below the 5s fallback timeout.
    assert elapsed < 3.0
    done = wait_run(client, run["id"])
    assert done["state"] == "completed"

    # Simulate TTL cleanup having removed AssistantEvent rows for an old completed run.
    with transaction() as db:
        db.query(AssistantEvent).filter(AssistantEvent.run_id == run["id"]).delete()
    pruned = client.get(f"/api/v1/assistant/runs/{run['id']}/events?after=0")
    assert pruned.status_code == 200 and pruned.text == ""


def test_ephemeral_cleanup_preserves_recent_and_active_data(client, user, monkeypatch):
    moment = now()
    old_time = moment - timedelta(days=35)
    recent_time = moment - timedelta(days=5)
    with transaction() as db:
        # Sessions: one expired >1h ago, one expired 10m ago (in grace), one active.
        db.add_all(
            [
                WebSession(id="s-old", user_id=user, csrf_hash="c1", expires_at=moment - timedelta(hours=2)),
                WebSession(id="s-grace", user_id=user, csrf_hash="c2", expires_at=moment - timedelta(minutes=10)),
                WebSession(id="s-live", user_id=user, csrf_hash="c3", expires_at=moment + timedelta(hours=2)),
            ]
        )
        # Idempotency keys: one >30d old, one recent.
        db.add_all(
            [
                Idempotency(actor_id="user:" + user, key="old-key", fingerprint="f1", result={}, permissions=[], created_at=old_time),
                Idempotency(actor_id="user:" + user, key="new-key", fingerprint="f2", result={}, permissions=[], created_at=recent_time),
            ]
        )
        # Outbox: one >30d old, one recent.
        db.add_all(
            [
                Outbox(kind="transaction", object_id=str(uuid4()), version=1, created_at=old_time),
                Outbox(kind="transaction", object_id=str(uuid4()), version=1, created_at=recent_time),
            ]
        )
        # Assistant runs: old completed (>14d), recent completed (<14d), and old still-active.
        conv = AssistantConversation(id=str(uuid4()), owner_id=user, title="清理测试")
        db.add(conv)
        db.flush()
        common = dict(
            owner_id=user,
            conversation_id=conv.id,
            request_hash="h",
            prompt="p",
            connection_id=str(uuid4()),
            connection_version=1,
            model={"model": "m", "protocol": "responses"},
            modules=[],
            session_hash="s",
            blocks=[{"key": "1:text", "kind": "text", "text": "保留正文"}],
            event_seq=1,
        )
        old_done = AssistantRun(id=str(uuid4()), request_key="k-old-done", state="completed", finished_at=moment - timedelta(days=20), **common)
        new_done = AssistantRun(id=str(uuid4()), request_key="k-new-done", state="completed", finished_at=moment - timedelta(days=3), **common)
        old_wait = AssistantRun(id=str(uuid4()), request_key="k-old-wait", state="awaiting_approval", finished_at=None, created_at=old_time, **common)
        db.add_all([old_done, new_done, old_wait])
        db.flush()
        db.add_all(
            [
                AssistantEvent(run_id=old_done.id, seq=1, kind="delta", payload={"delta": "old"}),
                AssistantEvent(run_id=new_done.id, seq=1, kind="delta", payload={"delta": "new"}),
                AssistantEvent(run_id=old_wait.id, seq=1, kind="delta", payload={"delta": "wait"}),
                AssistantUsage(
                    id=str(uuid4()),
                    run_id=old_done.id,
                    owner_id=user,
                    connection_id=common["connection_id"],
                    model="m",
                    protocol="responses",
                    round=1,
                    input_tokens=12,
                    output_tokens=8,
                    total_tokens=20,
                    complete=True,
                ),
            ]
        )
        old_done_id, new_done_id, old_wait_id = old_done.id, new_done.id, old_wait.id

    # Restore environment must never execute cleanup.
    with monkeypatch.context() as patch:
        patch.setattr(settings(), "environment", "restore")
        assert maintenance.run_cleanup(moment=moment) == {
            "web_sessions": 0,
            "idempotency_keys": 0,
            "assistant_events": 0,
            "outbox": 0,
        }

    # Normal cleanup deletes only expired/stale ephemeral rows.
    removed = maintenance.run_cleanup(moment=moment)
    assert removed["web_sessions"] == 1
    assert removed["idempotency_keys"] == 1
    assert removed["assistant_events"] == 1
    assert removed["outbox"] == 1

    with transaction() as db:
        assert db.get(WebSession, "s-old") is None
        assert db.get(WebSession, "s-grace") is not None
        assert db.get(WebSession, "s-live") is not None
        assert db.scalar(select(Idempotency.key).where(Idempotency.key == "old-key")) is None
        assert db.scalar(select(Idempotency.key).where(Idempotency.key == "new-key")) == "new-key"
        assert db.scalar(select(func.count()).select_from(Outbox)) == 1
        # Old completed run keeps its rendered blocks and usage; only its replay event rows are removed.
        kept_run = db.get(AssistantRun, old_done_id)
        assert kept_run.blocks[0]["text"] == "保留正文"
        assert db.scalar(select(func.count()).select_from(AssistantUsage).where(AssistantUsage.run_id == old_done_id)) == 1
        assert db.scalar(select(func.count()).select_from(AssistantEvent).where(AssistantEvent.run_id == old_done_id)) == 0
        assert db.scalar(select(func.count()).select_from(AssistantEvent).where(AssistantEvent.run_id == new_done_id)) == 1
        assert db.scalar(select(func.count()).select_from(AssistantEvent).where(AssistantEvent.run_id == old_wait_id)) == 1

    # billing_runtime.cleanup() invokes ephemeral cleanup without error.
    billing_runtime.cleanup()
