import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select
from test_assistant import connection

from knowledgecenter import assistant_speech as speech
from knowledgecenter import membership
from knowledgecenter import speech_metering as meter
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import AssistantConnection, MembershipPlan, SpeechCharge, User, now


def setup(client, user, **options):
    with transaction() as db:
        db.get(User, user).legacy_access = False
        membership.defaults(db)
        plan = db.get(MembershipPlan, membership.FREE_ID)
        plan.limits = {**plan.limits, "asr_seconds_limit": 10}
    public = connection(client, kind="speech", protocol="deepseek_asr", name="Synthetic ASR", endpoint="https://asr.example/v1", **options)
    return public


def upload(client, config, *, body=None, request_id=None):
    return client.put("/api/v1/assistant/speech/" + (request_id or str(uuid4())),
        params={"connection_id": config["id"], "version": config["version"]},
        content=body if body is not None else speech.silence(), headers={"Content-Type": "audio/wav"})


def mock_http(monkeypatch, *, status=200, body=None, error=None):
    seen = []
    async def resolve(*_):
        return "93.184.216.34"
    def handle(request):
        seen.append(request)
        if error:
            raise error
        return httpx.Response(status, json=body if body is not None else {"request_id": "synthetic-asr-id", "text": "合成识别文字", "duration_ms": 1000})
    monkeypatch.setattr(speech, "resolve_endpoint", resolve)
    monkeypatch.setattr(speech, "pinned_transport", lambda *_a, **_k: httpx.MockTransport(handle))
    return seen


def actor(user):
    return Actor(user, user, admin=True)


def test_audio_page_allows_local_preview_and_explicit_same_origin_microphone(client):
    response = client.get("/app/assistant")
    assert "media-src 'self' blob:" in response.headers["content-security-policy"]
    assert response.headers["permissions-policy"] == "camera=(), microphone=(self), geolocation=()"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_admin_only_encrypted_singleton_and_legacy_quota_zero(client, user):
    assert client.get("/api/v1/membership").json()["entitlement"]["limits"]["asr_seconds_limit"] == 0
    config = setup(client, user)
    public = client.get("/api/v1/assistant/connections").json()["items"][0]
    assert public["kind"] == "speech" and public["asr_max_seconds"] == 120
    assert not {"config", "endpoint", "api_key"} & public.keys()
    with transaction(vault=True) as db:
        assert b"synthetic-provider-key" not in db.get(AssistantConnection, config["id"]).ciphertext
    payload = {"kind": "speech", "protocol": "deepseek_asr", "name": "Second", "endpoint": "https://example.com"}
    assert client.post("/api/v1/assistant/connections", json=payload, headers={"Idempotency-Key": str(uuid4())}).status_code == 409
    assert client.post("/api/v1/assistant/connections", json={**payload, "kind": "model"}).status_code == 422
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.post("/api/v1/assistant/connections", json=payload).status_code == 403
    assert client.get("/api/v1/admin/speech/usage").status_code == 403
    assert client.post("/api/v1/admin/speech/test", json={"request_id": str(uuid4()), "connection_id": config["id"], "expected_version": 1}).status_code == 403


@pytest.mark.parametrize("body", [b"", b"not audio", b"RIFF" * 20, speech.silence() + b"extra", speech.silence()[:-1], speech.silence().replace(b"WAVE", b"FAKE", 1), bytes(speech.MAX_BYTES + 1)], ids=["empty", "text", "fake", "appended", "truncated", "magic", "oversize"])
def test_invalid_audio_never_reserves_or_dispatches(client, user, monkeypatch, body):
    config = setup(client, user)
    seen = mock_http(monkeypatch)
    assert upload(client, config, body=body).status_code in {413, 422}
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(SpeechCharge)) == 0
    assert not seen


def test_duration_calculated_from_samples_and_ceiled():
    import struct
    value = bytearray(speech.silence() + b"\0\0")
    struct.pack_into("<I", value, 4, len(value) - 8)
    struct.pack_into("<I", value, 40, len(value) - 44)
    assert speech.validate_audio(value) == 1001
    with pytest.raises(Problem, match="单段音频"):
        speech.validate_audio(value, 1)


def test_success_is_multipart_idempotent_private_and_recoverable(client, user, monkeypatch):
    config = setup(client, user)
    seen = mock_http(monkeypatch)
    request_id = str(uuid4())
    result = upload(client, config, request_id=request_id)
    assert result.status_code == 200, result.text
    result = result.json()
    assert result["text"] == "合成识别文字" and result["charged_seconds"] == 1 and result["state"] == "settled"
    assert seen[0].url.path == "/v1/tools/asr" and seen[0].headers["content-type"].startswith("multipart/form-data")
    assert b'name="file"; filename="speech.wav"' in seen[0].content and speech.silence() in seen[0].content
    assert upload(client, config, request_id=request_id).json()["text"] == result["text"] and len(seen) == 1
    changed = speech.silence()[:-2] + b"\1\0"
    assert upload(client, config, body=changed, request_id=request_id).status_code == 409
    for path in ("/api/v1/membership/speech-usage", "/api/v1/admin/speech/usage"):
        item = client.get(path).json()["items"][0]
        assert not {"text", "result_text", "source_hash"} & item.keys()
    assert client.get("/api/v1/assistant/speech/recent").json()["items"][0]["text"] == result["text"]
    assert client.get("/api/v1/membership").json()["speech"]["confirmed"] == 1
    assert client.delete(f"/api/v1/assistant/speech/{request_id}/result").status_code == 200
    assert not client.get(f"/api/v1/assistant/speech/{request_id}").json()["result_available"]
    assert client.get("/api/v1/membership").json()["speech"]["confirmed"] == 1


@pytest.mark.parametrize("status,state,charged", [(400,"settled",0),(401,"settled",0),(429,"settled",0),(503,"settled",0),(504,"unknown",0),(500,"unknown",0)])
def test_provider_failure_accounting(client, user, monkeypatch, status, state, charged):
    config = setup(client, user)
    mock_http(monkeypatch, status=status, body={"error": "secret-provider-payload"})
    response = upload(client, config)
    assert response.status_code == 200
    value = response.json()
    assert value["state"] == state and value["charged_seconds"] == charged
    assert "secret-provider-payload" not in response.text
    assert client.get("/api/v1/membership").json()["speech"]["held"] == (1 if state == "unknown" else 0)


@pytest.mark.parametrize("body", [{}, {"request_id":"x","text":"x","duration_ms":True}, {"request_id":"x","text":"x"*16001,"duration_ms":1000}])
def test_malformed_success_is_held_not_retried(client, user, monkeypatch, body):
    config = setup(client, user)
    seen = mock_http(monkeypatch, body=body)
    request_id = str(uuid4())
    assert upload(client, config, request_id=request_id).json()["state"] == "unknown"
    assert upload(client, config, request_id=request_id).json()["state"] == "unknown" and len(seen) == 1


def test_silence_is_successful_duration_not_free(client, user, monkeypatch):
    config = setup(client, user)
    mock_http(monkeypatch, body={"request_id":"silent","text":"","duration_ms":1000})
    result = upload(client, config).json()
    assert result["result_available"] and result["text"] == "" and result["charged_seconds"] == 1


def test_quota_daily_and_disabled_connection_do_not_send(client, user, monkeypatch):
    config = setup(client, user, asr_daily_seconds=1)
    seen = mock_http(monkeypatch)
    assert upload(client, config).json()["charged_seconds"] == 1
    assert upload(client, config).json()["error"]["code"] == "speech_daily_limit" and len(seen) == 1
    with transaction(vault=True) as db:
        row = db.get(AssistantConnection, config["id"])
        row.config = {**row.config, "asr_daily_seconds": 20}
    with transaction() as db:
        plan = db.get(MembershipPlan, membership.FREE_ID)
        plan.limits = {**plan.limits, "asr_seconds_limit": 1}
    assert upload(client, config).json()["error"]["code"] == "speech_quota_exceeded" and len(seen) == 1
    with transaction(vault=True) as db:
        db.get(AssistantConnection, config["id"]).enabled = False
    assert upload(client, config).status_code == 409 and len(seen) == 1


def test_concurrent_reservations_recheck_without_overspend(client, user):
    config = setup(client, user, asr_daily_seconds=1)
    def begin():
        try:
            speech.begin(actor(user), str(uuid4()), config["id"], 1, speech.silence())
            return "reserved"
        except Problem as error:
            return error.code
    with ThreadPoolExecutor(max_workers=4) as pool:
        values = list(pool.map(lambda _: begin(), range(4)))
    assert values.count("reserved") == 1
    assert set(values) <= {"reserved", "speech_daily_limit"}


@pytest.mark.parametrize("change", ["disable", "version", "account", "quota"])
def test_dispatch_rechecks_authority_and_releases_unsent(client, user, monkeypatch, change):
    config = setup(client, user)
    request_id = str(uuid4())
    conn = speech.begin(actor(user), request_id, config["id"], 1, speech.silence())
    with transaction(vault=True) as db:
        row = db.get(AssistantConnection, config["id"])
        if change == "disable":
            row.enabled = False
        if change == "version":
            row.version += 1
    with transaction() as db:
        if change == "account":
            db.get(User, user).disabled_at = now()
        if change == "quota":
            row = db.get(MembershipPlan, membership.FREE_ID)
            row.limits = {**row.limits, "asr_seconds_limit": 0}
    seen = mock_http(monkeypatch)
    asyncio.run(speech.transcribe(conn, request_id, speech.silence()))
    assert not seen
    with transaction() as db:
        row = db.get(SpeechCharge, request_id)
        assert row.state == "settled" and row.charged_seconds == 0 and row.dispatched_at is None


def test_result_owner_csrf_and_admin_metadata_isolation(client, user, monkeypatch):
    config = setup(client, user)
    mock_http(monkeypatch)
    result = upload(client, config).json()
    other = create_user("other-asr", "synthetic-other-password")
    client.cookies.clear()
    login = client.post("/api/v1/auth/login", json={"username":"other-asr","password":"synthetic-other-password"}).json()
    client.headers["X-CSRF-Token"] = login["csrf_token"]
    assert other != user
    assert client.get(f"/api/v1/assistant/speech/{result['id']}").status_code == 404
    assert client.delete(f"/api/v1/assistant/speech/{result['id']}/result").status_code == 404
    assert upload(client, config, request_id=result["id"]).status_code == 404
    assert not client.get("/api/v1/assistant/speech/recent").json()["items"]
    assert not client.get("/api/v1/membership/speech-usage?owner_id=" + user).json()["items"]
    client.headers["X-CSRF-Token"] = "invalid"
    assert upload(client, config).status_code == 403


def test_cache_bounded_expiry_and_restart_restore_fence(client, user, monkeypatch):
    config = setup(client, user)
    mock_http(monkeypatch)
    results = [upload(client, config).json() for _ in range(6)]
    assert len(client.get("/api/v1/assistant/speech/recent").json()["items"]) == 5
    assert not client.get("/api/v1/assistant/speech/" + results[0]["id"]).json()["result_available"]
    with transaction() as db:
        db.get(SpeechCharge, results[1]["id"]).result_expires_at = now() - timedelta(seconds=1)
        meter.cleanup(db)
    pending = str(uuid4())
    speech.begin(actor(user), pending, config["id"], 1, speech.silence())
    with transaction() as db:
        meter.fence(db)
        assert db.get(SpeechCharge, pending).state == "settled"
    dispatched = str(uuid4())
    speech.begin(actor(user), dispatched, config["id"], 1, speech.silence())
    speech.dispatch(dispatched)
    with transaction() as db:
        meter.fence(db, restored=True)
        assert db.get(SpeechCharge, dispatched).state == "unknown"
        assert db.scalar(select(func.count()).select_from(SpeechCharge).where(SpeechCharge.result_expires_at.is_not(None))) == 0
        assert meter.totals(db, user, membership.entitlement(db, db.get(User, user)))["used"] == 7


def test_unknown_reconciliation_version_idempotency_and_limits(client, user, monkeypatch):
    config = setup(client, user)
    mock_http(monkeypatch, error=httpx.ReadTimeout("secret"))
    result = upload(client, config).json()
    path = f"/api/v1/admin/speech/charges/{result['id']}/reconcile"
    payload = {"expected_version":result["version"],"charged_seconds":2,"reason":"合成供应商账单"}
    assert client.post(path, json=payload, headers={"Idempotency-Key": str(uuid4())}).status_code == 422
    payload["charged_seconds"] = 0
    key = {"Idempotency-Key": str(uuid4())}
    first = client.post(path, json=payload, headers=key)
    assert first.status_code == 200 and first.json()["state"] == "adjusted"
    assert client.post(path, json=payload, headers=key).json() == first.json()
    assert client.get("/api/v1/membership").json()["speech"]["used"] == 0


def test_fixed_admin_silence_test_uses_daily_budget_not_member(client, user, monkeypatch):
    config = setup(client, user, enabled=False)
    with transaction() as db:
        plan = db.get(MembershipPlan, membership.FREE_ID)
        plan.limits = {**plan.limits, "asr_seconds_limit": 0}
    seen = mock_http(monkeypatch)
    payload = {"request_id":str(uuid4()),"connection_id":config["id"],"expected_version":1}
    first = client.post("/api/v1/admin/speech/test", json=payload)
    assert first.status_code == 200, first.text
    assert first.json()["charged_seconds"] == 1 and "text" not in first.json()
    assert client.post("/api/v1/admin/speech/test", json=payload).json() == first.json() and len(seen) == 1
    assert client.get("/api/v1/membership").json()["speech"]["used"] == 0
    assert client.get("/api/v1/admin/speech/usage").json()["daily"]["used"] == 1


def test_provider_network_never_receives_unresolved_private_address(client, user, monkeypatch):
    config = setup(client, user)
    called = []
    async def reject(*_):
        raise Problem("unsafe_endpoint", "拒绝地址", 422)
    monkeypatch.setattr(speech, "resolve_endpoint", reject)
    monkeypatch.setattr(speech, "pinned_transport", lambda *_a, **_k: called.append(True))
    result = upload(client, config).json()
    assert result["state"] == "settled" and result["charged_seconds"] == 0 and not called


def test_cancel_during_reservation_releases_only_its_new_request(client, user, monkeypatch):
    import threading

    from knowledgecenter.speech_api import begin_safely
    config = setup(client, user)
    request_id = str(uuid4())
    started, release = threading.Event(), threading.Event()
    real_begin = speech.begin
    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return real_begin(*args, **kwargs)
    monkeypatch.setattr(speech, "begin", delayed)
    async def run():
        task = asyncio.create_task(begin_safely(actor(user), request_id, config["id"], 1, speech.silence()))
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    with transaction() as db:
        row = db.get(SpeechCharge, request_id)
        assert row.state == "settled" and row.dispatched_at is None and row.charged_seconds == 0


def test_cancel_inflight_holds_duration_and_does_not_resend(client, user, monkeypatch):
    config = setup(client, user)
    request_id = str(uuid4())
    conn = speech.begin(actor(user), request_id, config["id"], 1, speech.silence())
    calls = []
    async def resolve(*_):
        return "93.184.216.34"
    async def run():
        sent = asyncio.Event()
        async def handle(request):
            calls.append(request)
            sent.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(speech, "resolve_endpoint", resolve)
        monkeypatch.setattr(speech, "pinned_transport", lambda *_a, **_k: httpx.MockTransport(handle))
        task = asyncio.create_task(speech.transcribe(conn, request_id, speech.silence()))
        await asyncio.wait_for(sent.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    assert speech.begin(actor(user), request_id, config["id"], 1, speech.silence()) is None
    assert len(calls) == 1
    with transaction() as db:
        row = db.get(SpeechCharge, request_id)
        assert row.state == "unknown" and row.reserved_seconds == 1
