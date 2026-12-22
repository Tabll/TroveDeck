"""Memory ownership, deletion fences, quotas and actual compaction integration."""

import asyncio
import json
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_assistant import begin, connection, post, response, scripted, wait_run
from test_assistant_history import conversation, seed_run

from knowledgecenter import assistant_context as context
from knowledgecenter import assistant_memory as memory
from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.cli import create_user
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    AssistantContext,
    AssistantMemory,
    AssistantRun,
    AssistantUsage,
    Audit,
    Idempotency,
    Library,
    MembershipPlan,
    TokenCharge,
    User,
    now,
)


def enable(client, suggestions=False):
    pref = client.get("/api/v1/assistant/memory-settings").json()
    result = client.put("/api/v1/assistant/memory-settings", headers={"Idempotency-Key": str(uuid4())}, json={"enabled": True, "suggestions": suggestions, "expected_version": pref["version"]})
    assert result.status_code == 200, result.text


def saved(client, content="请始终先给结论，再给步骤。", **kwargs):
    return post(client, "memories", {"content": content, **kwargs})


def mutate(client, item, operation="delete"):
    return client.post("/api/v1/assistant/memories/batch", json={"operation": operation, "items": [{"id": item["id"], "expected_version": item["version"]}], "confirm": True}, headers={"Idempotency-Key": str(uuid4())})


def seed_history(user, conv, count=8, size=600):
    ids = []
    for i in range(count):
        row = seed_run(user, conv)
        with transaction() as db:
            run = db.get(AssistantRun, row["run_id"])
            run.context = [{"role": "user", "content": f"第{i}轮关键约定：保留原件。" + "a" * size},
                {"role": "assistant", "content": "正在设计，尚未执行。"}]
            run.created_at = now() - timedelta(minutes=count - i)
        ids.append(row["run_id"])
    return ids


def summarizer(monkeypatch, *, bad=False, suggestions=False):
    requests = []
    async def stream(conn, history, tools, effort, accumulator):
        purpose = "context" if conn.get("private_system") == context.SUMMARY_SYSTEM else "memory" if conn.get("private_system") == context.MEMORY_SYSTEM else "answer"
        requests.append({"purpose": purpose, "history": history, "tools": tools, "connection": conn["id"]})
        if purpose == "context":
            value = json.loads(history[0]["content"])
            answer = "broken json" if bad else json.dumps({"goal": "继续设计知识库", "agreements": ["保留原件"],
                "decisions": ["先核对后变更"], "completed": [], "pending": ["尚未执行变更"], "questions": [],
                "next_steps": ["继续用户的新要求"], "source_ids": value["source_ids"]}, ensure_ascii=False)
        elif purpose == "memory":
            answer = json.dumps({"content": "先给结论，再给步骤。" if suggestions else None}, ensure_ascii=False)
        else:
            answer = "已按当前约定回答。"
        for event in response(answer):
            for item in accumulator.feed(event):
                yield item
            await asyncio.sleep(.001)
    monkeypatch.setattr(providers, "stream_model", stream)
    return requests


def test_default_off_encrypted_crud_tombstone_and_content_free_records(client, user):
    state = client.get("/api/v1/assistant/memories").json()
    assert not state["settings"]["enabled"] and not state["items"]
    content = "请在所有说明中优先使用简体中文与公制单位。"
    item = saved(client, content)
    with transaction() as db:
        row = db.get(AssistantMemory, item["id"])
        assert content not in json.dumps(row.envelope, ensure_ascii=False)
        assert memory.unseal(user, "memory", row.id, row.envelope) == content
        assert content not in json.dumps([event.details for event in db.scalars(select(Audit))], ensure_ascii=False)
        assert content not in json.dumps([entry.result for entry in db.scalars(select(Idempotency))], ensure_ascii=False)
    listed = client.get("/api/v1/assistant/memories").json()["items"][0]
    assert listed["content"] == content
    bad = client.put("/api/v1/assistant/memories/" + item["id"], json={"content": "更新", "expected_version": 7}, headers={"Idempotency-Key": str(uuid4())})
    assert bad.status_code == 409
    assert mutate(client, listed).status_code == 200
    assert not client.get("/api/v1/assistant/memories").json()["items"]
    with transaction() as db:
        row = db.get(AssistantMemory, item["id"])
        assert row.envelope == {} and row.state == "deleted"


def test_ownership_admin_cannot_read_or_modify_other_memory(client, user):
    item = saved(client)
    other = create_user("other-memory", "synthetic-other-password")
    actor = Actor(id=other, user_id=other, kind="human", admin=True)
    assert not memory.list_memories(actor)["items"]
    with pytest.raises(Problem) as denied:
        memory.save(actor, memory.MemoryInput(content="wrong", expected_version=1), str(uuid4()), item["id"])
    assert denied.value.status == 404


def test_memory_scope_disable_and_expiration_are_checked_per_call(client, user, monkeypatch):
    requests = scripted(monkeypatch, [response(), response(), response(), response()])
    model = connection(client)
    with transaction() as db:
        library = db.scalar(select(Library).where(Library.owner_id == user)).id
    saved(client, "资料库约定：输出使用 LOCAL_SCOPE_MARKER。", library_id=library, category="convention")
    enable(client)
    first = begin(client, model, prompt="请说明输出格式")
    assert wait_run(client, first["id"])["state"] == "completed"
    assert "LOCAL_SCOPE_MARKER" not in json.dumps(requests[-1])
    second = begin(client, model, prompt="请说明输出格式", memory_libraries=[library])
    assert wait_run(client, second["id"])["state"] == "completed"
    assert "LOCAL_SCOPE_MARKER" in json.dumps(requests[-1])
    third = begin(client, model, conv=second["conversation_id"], use_memory=False)
    wait_run(client, third["id"])
    assert "LOCAL_SCOPE_MARKER" not in json.dumps(requests[-1])
    with transaction() as db:
        row = db.scalar(select(AssistantMemory).where(AssistantMemory.owner_id == user))
        row.expires_at = now() - timedelta(seconds=1)
    fourth = begin(client, model, memory_libraries=[library])
    wait_run(client, fourth["id"])
    assert "LOCAL_SCOPE_MARKER" not in json.dumps(requests[-1])


def test_source_tombstone_prevents_recreation_and_delete_conversation_clears_memory(client, user):
    conv = conversation(client)
    run = seed_run(user, conv)
    item = saved(client, source_run_id=run["run_id"])
    assert mutate(client, item).status_code == 200
    again = client.post("/api/v1/assistant/memories", json={"content": "新的偏好", "source_run_id": run["run_id"]}, headers={"Idempotency-Key": str(uuid4())})
    assert again.status_code == 409
    another = seed_run(user, conv)
    linked = saved(client, source_run_id=another["run_id"])
    from test_assistant_history import batch
    archived = batch(client, "archive", [conv]).json()["items"][0]
    assert batch(client, "delete", [archived]).status_code == 200
    with transaction() as db:
        assert db.get(AssistantMemory, linked["id"]).envelope == {}
        assert not db.get(AssistantContext, conv["id"])


def test_pending_suggestions_need_approval_and_cost_is_separate(client, user, monkeypatch):
    requests = summarizer(monkeypatch, suggestions=True)
    enable(client, suggestions=True)
    model = connection(client)
    run = begin(client, model, "请记住：先给结论，再给步骤。")
    result = wait_run(client, run["id"])
    assert result["state"] == "completed"
    item = client.get("/api/v1/assistant/memories").json()["items"][0]
    assert item["state"] == "pending"
    with transaction() as db:
        assert not memory.retrieve(db, user, "步骤", [], True)
    assert mutate(client, item, "approve").status_code == 200
    with transaction() as db:
        assert memory.retrieve(db, user, "步骤", [], True)
        usages = list(db.scalars(select(AssistantUsage).where(AssistantUsage.run_id == run["id"])))
        assert {u.purpose for u in usages} == {"answer", "memory"}
        assert all(u.input_tokens == 100 and u.cache_read_tokens == 30 and u.complete for u in usages)
    assert [r["purpose"] for r in requests] == ["answer", "memory"]


def test_compaction_keeps_originals_sources_pins_and_separate_usage(client, user, monkeypatch):
    requests = summarizer(monkeypatch)
    model = connection(client, context_window=12000, max_output_tokens=1024, keep_turns=2, summary_tokens=768)
    conv = conversation(client)
    ids = seed_history(user, conv, 10, 3000)
    original = client.get(f"/api/v1/assistant/conversations/{conv['id']}/context").json()
    result = client.put(f"/api/v1/assistant/conversations/{conv['id']}/context", json={"pins": "NEVER_DELETE_ORIGINALS", "expected_version": original["version"]}, headers={"Idempotency-Key": str(uuid4())})
    assert result.status_code == 200
    run = begin(client, model, conv=conv["id"])
    result = wait_run(client, run["id"])
    assert result["state"] == "completed", result
    assert requests[0]["purpose"] == "context" and not requests[0]["tools"]
    assert json.loads(requests[0]["history"][0]["content"])["user_corrections"] == "NEVER_DELETE_ORIGINALS"
    answer = requests[-1]
    assert answer["purpose"] == "answer"
    assert "NEVER_DELETE_ORIGINALS" in json.dumps(answer)
    summary = client.get(f"/api/v1/assistant/conversations/{conv['id']}/context").json()
    assert 0 < summary["covered_turns"] <= len(ids)
    assert set(summary["source_ids"]).issubset(ids)
    with transaction() as db:
        assert all(db.get(AssistantRun, identity).context for identity in ids)
        ctx = db.get(AssistantContext, conv["id"])
        assert "保留原件" not in json.dumps(ctx.checkpoint, ensure_ascii=False)
        assert {u.purpose for u in db.scalars(select(AssistantUsage).where(AssistantUsage.run_id == run["id"]))} == {"context", "answer"}
        assert not list(db.scalars(select(TokenCharge).where(TokenCharge.source == "assistant_hold", TokenCharge.state == "reserved")))
    stream = client.get(f"/api/v1/assistant/runs/{run['id']}/events").text
    assert '"compacting"' in stream and '"compacted"' in stream


def test_invalid_summary_preserves_raw_history_and_records_actual_charge(client, user, monkeypatch):
    requests = summarizer(monkeypatch, bad=True)
    model = connection(client, context_window=10000, max_output_tokens=512, summary_tokens=512)
    conv = conversation(client)
    ids = seed_history(user, conv, 8, 3200)
    run = begin(client, model, conv=conv["id"])
    result = wait_run(client, run["id"])
    assert result["state"] == "failed" and "校验失败" in result["error"]
    assert len(requests) == 1
    with transaction() as db:
        assert not db.get(AssistantContext, conv["id"]).checkpoint
        assert all(db.get(AssistantRun, identity).context for identity in ids)
        charge = db.scalar(select(TokenCharge).where(TokenCharge.source == "assistant_context"))
        assert charge.state == "settled" and charge.charged_tokens == 120


def test_memory_edit_stops_inflight_and_late_summary_cannot_publish(client, user, monkeypatch):
    model = connection(client)
    monkeypatch.setattr(runtime, "launch", lambda *_: None)
    item = saved(client)
    enable(client)
    run = begin(client, model)
    ctx = client.get(f"/api/v1/assistant/conversations/{run['conversation_id']}/context").json()
    assert ctx["version"]
    assert mutate(client, item).status_code == 200
    with pytest.raises(Problem):
        context.publish(run["id"], {}, {}, [])
    with transaction() as db:
        row = db.get(AssistantRun, run["id"])
        assert row.state == "interrupted" and row.cancel_requested
        assert not db.get(AssistantContext, row.conversation_id).checkpoint


@pytest.mark.parametrize("revocation", ["memory", "document"])
def test_revoked_prefix_does_not_erase_new_safe_summaries(client, user, call, read, monkeypatch, revocation):
    from test_document_workspace import article, update

    from knowledgecenter.models import AssistantToolCall

    requests = summarizer(monkeypatch)
    model = connection(client, context_window=12000, max_output_tokens=1024, keep_turns=2, summary_tokens=768)
    conv = conversation(client)
    ids = seed_history(user, conv, 10, 3000)
    if revocation == "memory":
        item = saved(client, "REVOKED_PREFIX_MARKER")
        enable(client)
        with transaction() as db:
            db.get(AssistantRun, ids[0]).context_info = {"memories": [{"id": item["id"], "version": item["version"]}],
                "memory_epoch": memory.preferences(db, user).epoch}
        assert mutate(client, item).status_code == 200
    else:
        doc = article(call, read)
        with transaction() as db:
            db.add(AssistantToolCall(run_id=ids[0], ordinal=1, provider_id="revoked-source", name="kb_read_document",
                schema_hash="synthetic", arguments={}, fingerprint="synthetic", state="completed",
                result={"id": doc["id"], "source_path": doc["source_path"]}))
        update(call, doc, search_enabled=False)
    with transaction() as db:
        row = db.get(AssistantRun, ids[0])
        row.context = [{"role": "user", "content": "REVOKED_PREFIX_MARKER"}, *row.context]
    run = begin(client, model, conv=conv["id"])
    result = wait_run(client, run["id"])
    assert result["state"] == "completed", result
    assert [r["purpose"] for r in requests] == ["context", "answer"]
    assert "REVOKED_PREFIX_MARKER" not in json.dumps(requests)
    checkpoint = client.get(f"/api/v1/assistant/conversations/{conv['id']}/context").json()
    assert checkpoint["covered_turns"] > 0 and ids[0] not in checkpoint["source_ids"]
    followup = begin(client, model, conv=conv["id"])
    assert wait_run(client, followup["id"])["state"] == "completed"
    assert [r["purpose"] for r in requests] == ["context", "answer", "answer"]
    current = client.get(f"/api/v1/assistant/conversations/{conv['id']}/context").json()
    assert current["version"] == checkpoint["version"]
    assert current["source_ids"] == checkpoint["source_ids"]


def test_insufficient_quota_prevents_maintenance_and_answer_hold(client, user, monkeypatch):
    from knowledgecenter.membership import FREE_ID, defaults
    requests = summarizer(monkeypatch)
    with transaction() as db:
        db.get(User, user).legacy_access = False
        defaults(db)
        plan = db.get(MembershipPlan, FREE_ID)
        plan.limits = {**plan.limits, "token_limit": 1000}
    model = connection(client, context_window=10000, max_output_tokens=512)
    conv = conversation(client)
    seed_history(user, conv, 8, 3200)
    run = begin(client, model, conv=conv["id"])
    result = wait_run(client, run["id"])
    assert result["state"] == "failed" and "Token" in result["error"]
    assert not requests
    with transaction() as db:
        assert not list(db.scalars(select(TokenCharge)))


def test_capacity_rejects_oversized_current_input_without_truncation(client, user, monkeypatch):
    requests = summarizer(monkeypatch)
    model = connection(client, context_window=4096, max_output_tokens=512, auto_compact=False)
    run = begin(client, model, "长" * 2000)
    result = wait_run(client, run["id"])
    assert result["state"] == "failed" and "未静默丢弃" in result["error"]
    assert not requests


def test_encryption_binds_owner_and_identity_and_survives_key_rotation(client, user, tmp_path):
    from knowledgecenter.vault_ops import rotate_vault_key
    item = saved(client)
    with transaction(vault=True) as db:
        rotate_vault_key(db, user, tmp_path / "recovery.json")
    with transaction() as db:
        row = db.get(AssistantMemory, item["id"])
        assert "先给结论" in memory.unseal(user, "memory", row.id, row.envelope)
        with pytest.raises(Problem):
            memory.unseal(user, "memory", str(uuid4()), row.envelope)


def test_unknown_counts_stay_unknown_and_cache_still_counts_context():
    body = {"text": "abc" * 5000}
    assert context.estimate(body) >= 5000
    assert context.estimate({**body, "cache_read_tokens": 15000}) >= context.estimate(body)
    result = providers.normalize_usage("chat_completions", {})
    assert result["input_tokens"] is None and result["cache_write_tokens"] is None


def test_invalid_compaction_falls_back_only_when_complete_input_fits(client, user, monkeypatch):
    requests = summarizer(monkeypatch, bad=True)
    model = connection(client, context_window=12000, max_output_tokens=512, summary_tokens=512)
    conv = conversation(client)
    seed_history(user, conv, 7, 3000)
    run = begin(client, model, conv=conv["id"])
    result = wait_run(client, run["id"])
    assert result["state"] == "completed", result
    assert result["context_info"]["compaction_failed"]
    assert [r["purpose"] for r in requests] == ["context", "answer"]
    assert sum(m["role"] == "user" for m in requests[-1]["history"]) == 8


def test_manual_compaction_has_no_business_tools_or_extra_answer_call(client, user, monkeypatch):
    requests = summarizer(monkeypatch)
    model = connection(client)
    conv = conversation(client)
    seed_history(user, conv, 3, 100)
    run = begin(client, model, conv=conv["id"], force_compact=True)
    result = wait_run(client, run["id"])
    assert result["state"] == "completed"
    assert [r["purpose"] for r in requests] == ["context"]
    assert not requests[0]["tools"]
    assert result["round_count"] == 0


def test_memory_change_revokes_pending_action_without_executing_it(client, user, monkeypatch):
    from knowledgecenter.models import AssistantToolCall, TodoList
    scripted(monkeypatch, [response("", [("todo_create_list", {"name": "MUST_NOT_EXIST"})])])
    model = connection(client)
    run = begin(client, model, modules=["todos"])
    assert wait_run(client, run["id"])["state"] == "awaiting_approval"
    saved(client)
    with transaction() as db:
        call = db.scalar(select(AssistantToolCall).where(AssistantToolCall.run_id == run["id"]))
        assert call.state == "canceled"
        assert not db.scalar(select(TodoList.id).where(TodoList.name == "MUST_NOT_EXIST"))
        approval_response = client.post("/api/v1/assistant/approvals/" + call.id, json={"allow": True, "fingerprint": call.fingerprint})
        assert approval_response.status_code == 409


def test_source_document_revocation_removes_derived_memory_and_summary(client, user, call, read):
    from test_document_workspace import article, update

    from knowledgecenter.models import AssistantToolCall
    doc = article(call, read)
    conv = conversation(client)
    source = seed_run(user, conv)
    with transaction() as db:
        db.add(AssistantToolCall(run_id=source["run_id"], ordinal=1, provider_id="document-evidence", name="kb_read_document",
            schema_hash="synthetic", arguments={}, fingerprint="synthetic", state="completed",
            result={"id": doc["id"], "source_path": doc["source_path"]}))
    saved(client, "DERIVED_CONTENT", source_run_id=source["run_id"], category="convention")
    enable(client)
    update(call, doc, search_enabled=False)
    data = client.get("/api/v1/assistant/memories").json()
    assert "DERIVED_CONTENT" not in json.dumps(data)
    with transaction() as db:
        assert not memory.retrieve(db, user, "DERIVED_CONTENT", [], True)


def test_legacy_budget_supports_existing_default_tools_but_does_not_claim_capacity(client, user):
    from knowledgecenter.assistant_config import get_connection
    from knowledgecenter.assistant_tools import internal_tools
    model = connection(client)
    cfg = get_connection(model["id"])
    estimate = context.request_size(cfg, [{"role": "user", "content": "你好"}], internal_tools(["knowledge", "todos", "finance", "calendar"]), "default")
    assert estimate < context.budget(cfg)["input_limit"]
    assert not context.budget(cfg)["capacity_verified"]


def test_settings_clear_and_system_policy_replays_do_not_advance_versions(client, user):
    saved(client)
    pref = client.get("/api/v1/assistant/memory-settings").json()
    payload = {"enabled": True, "suggestions": False, "expected_version": pref["version"]}
    headers = {"Idempotency-Key": str(uuid4())}
    first = client.put("/api/v1/assistant/memory-settings", json=payload, headers=headers)
    assert first.status_code == 200
    assert client.put("/api/v1/assistant/memory-settings", json=payload, headers=headers).json() == first.json()
    current = client.get("/api/v1/assistant/memory-settings").json()
    headers = {"Idempotency-Key": str(uuid4())}
    payload = {"confirm": True, "expected_epoch": current["epoch"]}
    assert client.post("/api/v1/assistant/memories/clear", json=payload, headers=headers).json() == {"count": 1}
    cleared = client.get("/api/v1/assistant/memory-settings").json()
    assert client.post("/api/v1/assistant/memories/clear", json=payload, headers=headers).json() == {"count": 1}
    assert client.get("/api/v1/assistant/memory-settings").json()["epoch"] == cleared["epoch"]
    state = client.get("/api/v1/assistant/memory-policy").json()
    headers = {"Idempotency-Key": str(uuid4())}
    payload = {"memory_allowed": False, "compaction_allowed": True, "expected_version": state["version"]}
    first = client.put("/api/v1/assistant/memory-policy", json=payload, headers=headers)
    assert first.status_code == 200
    assert client.put("/api/v1/assistant/memory-policy", json=payload, headers=headers).json() == first.json()


def test_memory_capacity_and_batch_ownership_are_atomic(client, user):
    from knowledgecenter.membership import FREE_ID, defaults
    with transaction() as db:
        db.get(User, user).legacy_access = False
        defaults(db)
        plan = db.get(MembershipPlan, FREE_ID)
        plan.limits = {**plan.limits, "memory_limit": 1, "memory_bytes": 100}
    item = saved(client, "synthetic preference")
    response = client.post("/api/v1/assistant/memories", json={"content": "extra"}, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 409 and response.json()["error"]["code"] == "memory_quota"
    result = client.post("/api/v1/assistant/memories/batch", json={"operation": "delete", "confirm": True,
        "items": [{"id": item["id"], "expected_version": item["version"]}, {"id": str(uuid4()), "expected_version": 1}]},
        headers={"Idempotency-Key": str(uuid4())})
    assert result.status_code == 404
    assert len(client.get("/api/v1/assistant/memories").json()["items"]) == 1
