import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_assistant import begin, connection, post, response, scripted, wait_run
from test_assistant_images import png, upload
from test_membership import free

from knowledgecenter import assistant_config as catalog
from knowledgecenter import assistant_images as images
from knowledgecenter import assistant_operations as operations
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.assistant_budget import image_estimate, reservation_estimate
from knowledgecenter.assistant_capabilities import TOOL, sample_image
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import AssistantImage, AssistantRun, TokenCharge, User, now
from knowledgecenter.vault import initialize


def actor(user, admin=True):
    return Actor(user, user, admin=admin)


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
def test_image_budget_separates_wire_bytes_and_actual_usage(protocol):
    c = {"id": "synthetic", "protocol": protocol, "endpoint": "https://compatible.example/v1",
        "config": {"model": "vision", "max_output_tokens": 1024, "image_token_budget": 3000}}
    image = {"mime": "image/png", "width": 1024, "height": 1024, "data": "A" * 500000}
    result = reservation_estimate(c, [{"role": "user", "content": "图里有什么？", "images": [image]}], [], "default")
    assert result["text_tool_tokens"] < 10000
    assert result["image_tokens"] == 3429  # ceil(3000 * 1.1) + 128
    assert result["total_tokens"] == result["text_tool_tokens"] + 3429 + 1024
    assert image["data"] == "A" * 500000
    c["config"]["image_token_policy"] = "bytes"
    assert image_estimate(c, image)[0] == 500128


def test_official_image_policy_is_host_bound_and_model_specific():
    c = {"protocol": "responses", "endpoint": "https://api.openai.com/v1",
        "config": {"model": "gpt-4o", "image_token_policy": "auto"}}
    image = {"width": 1024, "height": 1024}
    normal = image_estimate(c, image)
    assert normal == (970, "tiles")
    c["config"]["model"] = "gpt-4o-mini"
    assert image_estimate(c, image)[0] > 28000
    c["endpoint"] = "https://api.openai.com.evil.example/v1"
    assert image_estimate(c, image)[1] == "fixed"
    c["endpoint"], c["protocol"], c["config"]["model"] = "https://api.anthropic.com", "anthropic", "claude-sonnet-4-5"
    assert image_estimate(c, image)[1] == "anthropic-patches"


def test_attachment_quota_retry_expiry_and_account_isolation(client, user):
    size = len(images.normalize(png())[0])
    with transaction() as db:
        free(db, user, assistant_storage_bytes=size)
    first = upload(client).json()
    assert first["size"] == size
    assert upload(client, image_id=first["id"]).status_code == 200
    assert upload(client).json()["error"]["code"] == "assistant_storage_quota"
    quota = client.get("/api/v1/assistant/attachments").json()
    assert quota["bytes"] == size and quota["limit"] == size
    other = create_user("other-attachment", "synthetic-other-password")
    with pytest.raises(Problem):
        images.save_image(actor(other), first["id"], png(), "other.png")
    with transaction() as db:
        db.get(AssistantImage, first["id"]).created_at = now() - timedelta(hours=25)
    assert client.get("/api/v1/assistant/attachments").json()["bytes"] == 0
    replacement = upload(client).json()
    assert client.delete("/api/v1/assistant/images/" + replacement["id"]).status_code == 200
    assert client.get("/api/v1/assistant/attachments").json()["bytes"] == 0


def test_concurrent_uploads_cannot_exceed_attachment_quota(user):
    size = len(images.normalize(png())[0])
    with transaction() as db:
        free(db, user, assistant_storage_bytes=size)
    def save(_):
        try:
            images.save_image(actor(user), str(uuid4()), png(), "sample.png")
            return "saved"
        except Problem as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, range(2))) == ["assistant_storage_quota", "saved"]


def test_image_estimate_authorization_and_reservation_record(client, user, monkeypatch):
    model = connection(client, supports_images=True, image_token_policy="fixed", image_token_budget=500)
    image = upload(client).json()
    data = post(client, "image-estimate", {"connection_id": model["id"], "image_ids": [image["id"]]})
    assert data["image_tokens"] == 678
    scripted(monkeypatch, [response()])
    run = begin(client, model, image_ids=[image["id"]])
    result = wait_run(client, run["id"])
    assert result["state"] == "completed"
    usage = result["usage"][0]
    assert usage["reservation"]["image_tokens"] == 678
    assert usage["total_tokens"] == 120
    with transaction() as db:
        charge = db.scalar(select(TokenCharge).where(TokenCharge.reference == "assistant:" + usage["id"]))
        assert charge.reserved_tokens == usage["reservation"]["total_tokens"] and charge.charged_tokens == 120
    other = create_user("other-image-estimate", "synthetic-other-password")
    private_image = images.save_image(actor(other), str(uuid4()), png(), "other.png")
    assert client.post("/api/v1/assistant/image-estimate", json={"connection_id": model["id"], "image_ids": [private_image["id"]]}).status_code == 404


def test_private_mcp_owned_management_and_explicit_sharing(client, user, tmp_path):
    other = create_user("other-mcp-owner", "synthetic-other-password")
    with transaction() as db:
        initialize(db, other, tmp_path / "mcp-recovery.json")
    value = {"name": "My private tools", "kind": "mcp", "protocol": "streamable_http",
        "endpoint": "https://external.example/mcp", "enabled": True, "api_key": "synthetic-personal-token"}
    private = catalog.save_connection(actor(other, False), catalog.ConnectionInput(**value), key=str(uuid4()))
    assert private["visibility"] == "private"
    assert private["id"] not in {v["id"] for v in catalog.list_connections(actor(user), admin=True)["items"]}
    assert private["id"] not in {v["id"] for v in catalog.list_connections(actor(user))["items"]}
    with pytest.raises(Problem, match="不属于"):
        catalog.get_connection(private["id"], actor=actor(user))
    assert catalog.get_connection(private["id"], owner_id=other)["api_key"] == value["api_key"]
    with pytest.raises(Problem):
        catalog.save_connection(actor(user), catalog.ConnectionInput(**value, expected_version=1), private["id"], str(uuid4()))
    for extra in ({"visibility": "shared", "confirm_shared": True}, {"allow_private": True}, {"kind": "model", "protocol": "responses", "model": "x"}):
        with pytest.raises(Problem):
            catalog.save_connection(actor(other, False), catalog.ConnectionInput(**{**value, **extra}), key=str(uuid4()))
    shared_value = {**value, "visibility": "shared"}
    with pytest.raises(Problem, match="确认"):
        catalog.save_connection(actor(user), catalog.ConnectionInput(**shared_value), key=str(uuid4()))
    shared = catalog.save_connection(actor(user), catalog.ConnectionInput(**shared_value, confirm_shared=True), key=str(uuid4()))
    assert shared["id"] in {v["id"] for v in catalog.list_connections(actor(other, False))["items"]}
    catalog.save_connection(actor(user), catalog.ConnectionInput(**value, expected_version=1), shared["id"], str(uuid4()))
    with pytest.raises(Problem):
        catalog.get_connection(shared["id"], owner_id=other, version=1)


def test_foreign_mcp_rejected_before_model_call(client, user, monkeypatch, tmp_path):
    model = connection(client)
    other = create_user("foreign-tools", "synthetic-other-password")
    with transaction() as db:
        initialize(db, other, tmp_path / "recovery-foreign.json")
    ext = catalog.save_connection(actor(other, False), catalog.ConnectionInput(name="private", kind="mcp",
        protocol="sse", endpoint="https://external.example/sse", enabled=True), key=str(uuid4()))
    requests = scripted(monkeypatch, [])
    c = post(client, "conversations", {"id": str(uuid4())})
    result = client.post("/api/v1/assistant/runs", json={"conversation_id": c["id"], "connection_id": model["id"],
        "prompt": "Do something", "modules": [], "external_ids": [ext["id"]]}, headers={"Idempotency-Key": str(uuid4())})
    assert result.status_code == 404 and not requests


def test_capabilities_synthetic_only_metered_versioned_and_no_tools_execute(client, user, monkeypatch):
    model = connection(client, supports_images=True, reasoning_options=["default", "low"])
    requests = scripted(monkeypatch, [response("KC_OK"), response("", [(TOOL["name"], {"value": "ping"})]),
        response("KC_TOOL_OK"), response('{"left":"red","right":"blue"}'), response("323"), response('{"ok":true,"count":2}')])
    run = begin(client, model, "Private user text must not be sent", probe=True, use_memory=False,
        capability_checks=["text", "tools", "images", "reasoning", "structured"], reasoning="low", expected_connection_version=1)
    result = wait_run(client, run["id"])
    assert result["state"] == "completed", result
    report = result["capability_report"]
    assert all(v["state"] == "passed" for v in report["checks"].values())
    assert len(result["usage"]) == 6 and all(u["purpose"] == "capability" and u["complete"] for u in result["usage"])
    assert "Private user text" not in json.dumps(requests)
    assert requests[3]["history"][0]["images"][0]["data"] == sample_image()["data"]
    for request in requests:
        assert all(tool["name"] == TOOL["name"] for tool in request["tools"])
    latest = client.get(f'/api/v1/assistant/connections/{model["id"]}/capabilities').json()
    assert latest["items"][0]["current"]
    assert "synthetic-provider-key" not in json.dumps(latest)
    # Any configuration change makes this report stale.
    with transaction(vault=True) as db:
        from knowledgecenter.models import AssistantConnection
        db.get(AssistantConnection, model["id"]).version += 1
    assert not client.get(f'/api/v1/assistant/connections/{model["id"]}/capabilities').json()["items"][0]["current"]


def test_capability_missing_reasoning_usage_and_disabled_image_are_not_false_passes(client, user, monkeypatch):
    model = connection(client, reasoning_options=["low"], default_reasoning="low")
    events = response("323", usage=False)
    events[0]["choices"][0]["delta"].pop("reasoning_content")
    scripted(monkeypatch, [events])
    run = begin(client, model, probe=True, capability_checks=["reasoning", "images"])
    result = wait_run(client, run["id"])
    checks = result["capability_report"]["checks"]
    assert checks["reasoning"]["state"] == "unverified" and checks["images"]["state"] == "skipped"
    assert not result["usage"][0]["complete"]
    assert checks["reasoning"]["calls"][0]["missing_usage_fields"]


def test_capability_rejects_business_inputs_and_nonadmin(client, user, monkeypatch):
    model = connection(client)
    c = post(client, "conversations", {"id": str(uuid4())})
    data = {"conversation_id": c["id"], "connection_id": model["id"], "prompt": "probe", "probe": True, "capability_checks": ["text"]}
    assert client.post("/api/v1/assistant/runs", json=data).status_code == 422
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.post("/api/v1/assistant/runs", json={**data, "modules": []}, headers={"Idempotency-Key": str(uuid4())}).status_code == 403
    assert client.get("/api/v1/assistant/operations").status_code == 403
    assert client.get(f'/api/v1/assistant/connections/{model["id"]}/capabilities').status_code == 403


def test_admission_rate_replay_and_queue_limit(client, user, monkeypatch):
    model = connection(client)
    monkeypatch.setattr(runtime, "launch", lambda _: None)
    with transaction() as db:
        operations.policy(db, lock=True).user_requests_per_minute = 1
    key = str(uuid4())
    run = begin(client, model, key=key)
    assert begin(client, model, key=key, conv=run["conversation_id"])["id"] == run["id"]
    runtime.finish_run(run["id"], "completed")
    c = post(client, "conversations", {"id": str(uuid4())})
    data = {"conversation_id": c["id"], "connection_id": model["id"], "prompt": "again", "modules": []}
    assert client.post("/api/v1/assistant/runs", json=data, headers={"Idempotency-Key": str(uuid4())}).status_code == 429
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(TokenCharge)) == 0
        config = operations.policy(db, lock=True)
        config.user_requests_per_minute, config.max_queued = 12, 1
        db.get(AssistantRun, run["id"]).state = "queued"
        with pytest.raises(Problem, match="队列"):
            operations.admit(db, user, config)


def test_global_slots_fifo_timeout_and_content_free_monitor(client, user, monkeypatch):
    model = connection(client)
    monkeypatch.setattr(runtime, "launch", lambda _: None)
    first = begin(client, model, "never reveal this private prompt")
    with transaction() as db:
        config = operations.policy(db, lock=True)
        config.max_running = 1
        row = db.get(AssistantRun, first["id"])
        later = AssistantRun(id=str(uuid4()), owner_id=user, conversation_id=row.conversation_id,
            connection_id=row.connection_id, connection_version=1, request_key=str(uuid4()), request_hash="a" * 64,
            session_hash=row.session_hash, prompt="other private prompt", model=row.model, reasoning="default", modules=[],
            queued_at=now()+timedelta(seconds=1))
        db.add(later)
        second = later.id
    assert runtime.claim_run(second) is None
    assert runtime.claim_run(first["id"]) is True
    assert runtime.claim_run(second) is None
    runtime.event(first["id"], "delta", {"key": "1:text", "type": "text", "delta": "private result"})
    runtime.finish_run(first["id"], "completed")
    with transaction() as db:
        db.get(AssistantRun, second).queued_at = now()-timedelta(minutes=10)
    with pytest.raises(Problem, match="等待超时"):
        runtime.claim_run(second)
    runtime.finish_run(second, "failed", "private error", "assistant_queue_timeout")
    report = client.get("/api/v1/assistant/operations?days=1").json()
    assert report["states"] == {"completed": 1, "failed": 1}
    assert report["latency"]["samples"] == 1
    assert report["errors"] == {"assistant_queue_timeout": 1}
    assert "private" not in json.dumps(report)
    saved = client.put("/api/v1/assistant/operations/policy", json={"max_running": 3, "max_queued": 10,
        "user_requests_per_minute": 5, "queue_timeout_seconds": 120, "expected_version": 1}, headers={"Idempotency-Key": str(uuid4())})
    assert saved.status_code == 200 and saved.json()["version"] == 2


def test_adjacent_migration_preserves_keys_and_assigns_mcp_owner(client, user):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    from knowledgecenter.models import AssistantConnection, KeySlot, MembershipPlan
    model = connection(client)
    with transaction(vault=True) as db:
        before = [(row.id, row.ciphertext) for row in db.scalars(select(KeySlot))]
        encrypted = db.get(AssistantConnection, model["id"]).ciphertext
    with transaction() as db:
        free(db, user, token_limit=20000)
    command.downgrade(Config("alembic.ini"), "0022")
    with transaction(vault=True) as db:
        db.execute(text("UPDATE vault.assistant_connections SET kind='mcp',protocol='streamable_http' WHERE id=:id"), {"id": model["id"]})
    with transaction() as db:
        db.execute(text("UPDATE membership_plans SET limits=limits-'assistant_storage_bytes'"))
    command.upgrade(Config("alembic.ini"), "head")
    with transaction(vault=True) as db:
        row = db.get(AssistantConnection, model["id"])
        assert (row.owner_id, row.visibility, row.version) == (user, "private", 2)
        assert row.ciphertext == encrypted
        assert before == [(slot.id, slot.ciphertext) for slot in db.scalars(select(KeySlot))]
    assert catalog.get_connection(model["id"], owner_id=user)["api_key"] == "synthetic-provider-key"
    with transaction() as db:
        assert all(p.limits["assistant_storage_bytes"] == 100*1024**2 for p in db.scalars(select(MembershipPlan)))
        assert db.get(User, user).legacy_access is False
    with pytest.raises(RuntimeError, match="isolation"):
        command.downgrade(Config("alembic.ini"), "0022")
