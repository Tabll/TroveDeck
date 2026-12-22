"""Regression tests for Batch 1 & Batch 2 AI Agent optimizations."""

import asyncio
import json
import threading
import time
from datetime import timedelta
from types import SimpleNamespace

import jsonschema
import pytest
from sqlalchemy import select
from test_assistant import begin, connection, post, response, scripted, wait_run
from test_assistant_memory import enable, saved, summarizer
from test_document_workspace import article, version

from knowledgecenter import assistant_context as context
from knowledgecenter import assistant_memory as memory
from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter import assistant_tools as tools_mod
from knowledgecenter import assistant_web, embedding, embedding_provider, knowledge
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import Chunk, Document, LedgerTransaction, Library, Todo, now


def test_prompt_cache_stability_and_protocol_hints(monkeypatch):
    conn_base = {
        "id": "conn-1",
        "protocol": "anthropic",
        "endpoint": "https://api.anthropic.com/v1",
        "config": {"model": "claude-synthetic", "max_output_tokens": 1024},
        "turn_times": {0: "2026-12-22 10:00", 2: "2026-12-22 10:05"},
        "cache_key": "conv-cache-key-1234",
    }
    sample_tools = tools_mod.internal_tools(["todos"])
    multi_turn_history = [
        {"role": "user", "content": "第一轮提问"},
        {"role": "assistant", "content": "第一轮回答"},
        {"role": "user", "content": "第二轮追问"},
    ]
    body = providers.request_body(conn_base, multi_turn_history, sample_tools, "default")
    assert isinstance(body["system"], list)
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in body["tools"][0]
    # Multi-turn puts cache breakpoint on penultimate turn, leaving latest user message clean.
    assert body["messages"][-2]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in body["messages"][-1]["content"][-1]
    assert "[发送时间：2026-12-22 10:00]" in body["messages"][0]["content"][0]["text"]
    assert "[发送时间：2026-12-22 10:05]" in body["messages"][2]["content"][0]["text"]

    # During a tool loop, Anthropic marks the latest tool_result block.
    tool_history = [
        {"role": "user", "content": "查看清单"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "toolu_1", "name": "todo_list_lists", "arguments": "{}"}],
        },
        {"role": "tool", "tool_call_id": "toolu_1", "content": '{"items":[]}'},
    ]
    tool_body = providers.request_body(conn_base, tool_history, sample_tools, "default")
    assert tool_body["messages"][-1]["content"][-1]["type"] == "tool_result"
    assert tool_body["messages"][-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}

    # Private maintenance calls must NOT attach cache_control or turn_times.
    private_body = providers.request_body(
        {**conn_base, "private_system": context.MEMORY_SYSTEM},
        [{"role": "user", "content": "请记住偏好"}],
        [],
        "default",
    )
    assert private_body["system"] == context.MEMORY_SYSTEM
    assert "[发送时间" not in private_body["messages"][0]["content"][0]["text"]
    assert "cache_control" not in private_body["messages"][0]["content"][0]

    # OpenAI Responses: prompt_cache_key only on api.openai.com; include omitted when effort=="none" or private_system.
    openai_conn = {
        **conn_base,
        "protocol": "responses",
        "endpoint": "https://api.openai.com/v1",
    }
    resp_default = providers.request_body(openai_conn, multi_turn_history, sample_tools, "medium")
    assert resp_default["prompt_cache_key"] == "conv-cache-key-1234"
    assert resp_default["include"] == ["reasoning.encrypted_content"]

    resp_none = providers.request_body(openai_conn, multi_turn_history, sample_tools, "none")
    assert "include" not in resp_none

    resp_custom = providers.request_body(
        {**openai_conn, "endpoint": "https://proxy.example.com/v1"},
        multi_turn_history,
        sample_tools,
        "medium",
    )
    assert "prompt_cache_key" not in resp_custom

    resp_private = providers.request_body(
        {**openai_conn, "private_system": context.SUMMARY_SYSTEM},
        [{"role": "user", "content": "{}"}],
        [],
        "default",
    )
    assert "prompt_cache_key" not in resp_private
    assert "include" not in resp_private

    # Verify stream_model builds a date-only system prompt (no HH:MM:SS per-second churn).
    captured_bodies = []

    class FakeStreamResponse:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            yield 'data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":"stop"}]}'
            yield ""
            yield "data: [DONE]"
            yield ""

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, method, url, headers=None, json=None):
            captured_bodies.append(json)
            return FakeStreamResponse()

    async def fake_client_for(_conn):
        return FakeClient()

    monkeypatch.setattr(providers, "client_for", fake_client_for)

    async def run_stream():
        acc = providers.ResponseAccumulator("chat_completions", "conn-1")
        async for _ in providers.stream_model(
            {
                "id": "conn-1",
                "protocol": "chat_completions",
                "endpoint": "https://model.example/v1",
                "config": {"model": "m", "max_output_tokens": 128},
                "user_timezone": "Asia/Shanghai",
                "turn_times": {0: "2026-12-22 10:00"},
            },
            [{"role": "user", "content": "hi"}],
            [],
            "default",
            acc,
        ):
            pass

    asyncio.run(run_stream())
    sys_msg = captured_bodies[0]["messages"][0]["content"]
    assert "当前日期：" in sys_msg
    assert "当前时间：" not in sys_msg
    assert "[发送时间：2026-12-22 10:00]" in captured_bodies[0]["messages"][1]["content"]


def test_provider_http_error_classification_and_malformed_tool_json():
    secret_marker = "sk-synthetic-secret-must-not-leak-99999"
    cases = [
        (429, {"error": {"code": "rate_limit_exceeded", "message": secret_marker}}, "provider_rate_limit"),
        (429, {"error": {"code": "insufficient_quota", "message": secret_marker}}, "provider_quota_exceeded"),
        (401, {"error": {"code": "invalid_api_key", "message": secret_marker}}, "provider_auth_error"),
        (400, {"error": {"code": "context_length_exceeded", "message": secret_marker}}, "provider_context_length"),
        (529, {"error": {"type": "overloaded_error", "message": secret_marker}}, "provider_overloaded"),
        (404, {"error": {"code": "model_not_found", "message": secret_marker}}, "provider_model_not_found"),
        (403, b"forbidden " + secret_marker.encode(), "provider_auth_error"),
        (503, b"upstream down " + secret_marker.encode(), "provider_overloaded"),
        (418, b"teapot " + secret_marker.encode(), "provider_http_error"),
    ]
    for status, payload, expected_code in cases:
        raw = json.dumps(payload).encode() if isinstance(payload, dict) else payload
        err = providers.classify_http_error(status, raw)
        assert err.code == expected_code
        assert err.status == 502
        assert secret_marker not in err.message

    # ResponseAccumulator.message() converts invalid JSON tool arguments into Problem, not raw JSONDecodeError.
    acc = providers.ResponseAccumulator("chat_completions", "conn-1")
    acc.feed(
        {
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [
                            {"index": 0, "id": "call_bad", "function": {"name": "todo_summary", "arguments": "{broken"}}
                        ]
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        }
    )
    with pytest.raises(Problem) as exc_info:
        acc.message()
    assert exc_info.value.code == "provider_tool_invalid"

    # Anthropic content_block_stop also converts malformed JSON into Problem.
    ant = providers.ResponseAccumulator("anthropic", "conn-1")
    ant.feed({"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "t1", "name": "todo_summary", "input": {}}})
    ant.feed({"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "{not-json"}})
    with pytest.raises(Problem) as ant_exc:
        ant.feed({"type": "content_block_stop", "index": 0})
    assert ant_exc.value.code == "provider_tool_invalid"


def test_kb_search_rrf_preserves_semantic_ranking_over_sql_like(user, monkeypatch):
    with transaction() as db:
        lib = db.scalar(select(Library).where(Library.owner_id == user))
        base_time = now()
        chunk_by_key = {}
        # Seed 8 noise docs matching SQL LIKE on "预算"
        for i in range(8):
            doc = Document(
                library_id=lib.id,
                title=f"日常会议纪要 {i}",
                source_path=f"notes-{i}.md",
                byte_size=100,
                content_hash=f"{i:064x}",
                status="ready",
                active_revision="rev-1",
                search_enabled=True,
                updated_at=base_time - timedelta(minutes=i),
            )
            db.add(doc)
            db.flush()
            chunk = Chunk(
                document_id=doc.id,
                revision="rev-1",
                position=0,
                location={"section": "p1"},
                text=f"会议提到了预算草案第 {i} 版。",
            )
            db.add(chunk)
            db.flush()
            chunk_by_key[f"noise-{i}"] = chunk.id

        # Seed a pure semantic hit (does NOT contain the literal substring "预算")
        sem_doc = Document(
            library_id=lib.id,
            title="年度家庭收支规划指南",
            source_path="finance-plan.md",
            byte_size=120,
            content_hash="a" * 64,
            status="ready",
            active_revision="rev-1",
            search_enabled=True,
            updated_at=base_time - timedelta(days=30),
        )
        db.add(sem_doc)
        db.flush()
        sem_chunk = Chunk(
            document_id=sem_doc.id,
            revision="rev-1",
            position=0,
            location={"section": "p1"},
            text="详细说明年度收入分配、储蓄比例与月度支出控制方案。",
        )
        db.add(sem_chunk)
        db.flush()
        chunk_by_key["semantic-top"] = sem_chunk.id

        # Seed a title+body match that is also ranked #2 in Qdrant
        title_doc = Document(
            library_id=lib.id,
            title="2026 预算总表",
            source_path="budget-2026.md",
            byte_size=120,
            content_hash="b" * 64,
            status="ready",
            active_revision="rev-1",
            search_enabled=True,
            updated_at=base_time - timedelta(days=10),
        )
        db.add(title_doc)
        db.flush()
        title_chunk = Chunk(
            document_id=title_doc.id,
            revision="rev-1",
            position=0,
            location={"section": "p1"},
            text="2026 年全年预算分类汇总表。",
        )
        db.add(title_chunk)
        db.flush()
        chunk_by_key["title-both"] = title_chunk.id

    class FakeQdrant:
        def query_points(self, **kwargs):
            return SimpleNamespace(
                points=[
                    SimpleNamespace(id=chunk_by_key["semantic-top"]),
                    SimpleNamespace(id=chunk_by_key["title-both"]),
                    SimpleNamespace(id=chunk_by_key["noise-7"]),
                ]
            )

    monkeypatch.setattr(
        embedding,
        "fence",
        lambda db: SimpleNamespace(current={"collection": "synthetic", "sparse": False}),
    )
    monkeypatch.setattr(embedding, "require_cloud", lambda binding, target: None)
    monkeypatch.setattr(
        embedding_provider,
        "embed",
        lambda target, items, kind, owner_id=None: {"vectors": [{"dense": [0.1, 0.2]}]},
    )
    monkeypatch.setattr(knowledge, "qdrant", lambda: FakeQdrant())

    actor = Actor(user, "user:" + user, kind="assistant", scopes={"kb:read": ["*"]})
    with transaction() as db:
        res = knowledge.search(db, actor, knowledge.Search(query="预算", top_k=6))
    assert not res["degraded"] and res["mode"] == "semantic"
    returned_ids = [item["chunk_id"] for item in res["items"]]
    # Dual-hit title match ranks #1, pure semantic hit stays inside top 3 (not buried by 8 SQL LIKE rows).
    assert returned_ids[0] == chunk_by_key["title-both"]
    assert chunk_by_key["semantic-top"] in returned_ids[:3]

    # When Qdrant degrades, exact text fallback still orders title matches first, then updated_at desc.
    monkeypatch.setattr(knowledge, "qdrant", lambda: (_ for _ in ()).throw(RuntimeError("qdrant offline")))
    with transaction() as db:
        fallback = knowledge.search(db, actor, knowledge.Search(query="预算", top_k=4))
    assert fallback["degraded"] and fallback["mode"] == "text-only"
    fb_ids = [item["chunk_id"] for item in fallback["items"]]
    assert fb_ids[0] == chunk_by_key["title-both"]
    assert fb_ids[1] == chunk_by_key["noise-0"]


def test_tool_validation_self_correction_loop_and_hard_boundaries(client, user, monkeypatch):
    # 1. Self-correction: Round 1 passes invalid args -> failed tool result with fields -> Round 2 succeeds.
    requests = scripted(
        monkeypatch,
        [
            response(calls=[("kb_search", {"query": ""})]),
            response(calls=[("kb_search", {"query": "有效查询"})]),
            response("修正参数后已查询完成。"),
        ],
    )
    model = connection(client)
    run = begin(client, model, prompt="帮我查资料", modules=["knowledge"])
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assert len(requests) == 3
    tool_msg = next(m for m in requests[1]["history"] if m["role"] == "tool")
    parsed_err = json.loads(tool_msg["content"])
    assert parsed_err["code"] == "tool_arguments_invalid"
    assert parsed_err["fields"] and parsed_err["fields"][0]["field"] == "query"

    # 2. assistant_web.validate converts Pydantic ValidationError cleanly to Problem("tool_arguments_invalid").
    with pytest.raises(Problem) as web_err:
        assistant_web.validate("web_search", {"query": "   "})
    assert web_err.value.code == "tool_arguments_invalid"
    assert web_err.value.details.get("fields")

    with pytest.raises(Problem) as url_err:
        assistant_web.validate("web_fetch", {"url": "http://127.0.0.1/private"})
    assert url_err.value.code == "invalid_web_url"

    # 3. Repeated validation failures hit the cap (4 recoverable, 5th hard-fails the run).
    scripted(
        monkeypatch,
        [response(calls=[("kb_search", {"query": ""})]) for _ in range(5)],
    )
    capped = begin(client, model, prompt="循环错参测试", modules=["knowledge"])
    capped_done = wait_run(client, capped["id"])
    assert capped_done["state"] == "failed"
    assert capped_done["error_code"] == "tool_arguments_invalid"

    # 4. Unauthorized tool name is NEVER recoverable — immediately hard-fails with tool_forbidden.
    scripted(
        monkeypatch,
        [response(calls=[("finance_list_books", {})]), response("不应执行到这里")],
    )
    denied = begin(client, model, prompt="越权调用测试", modules=["todos"])
    denied_done = wait_run(client, denied["id"])
    assert denied_done["state"] == "failed"
    assert denied_done["error_code"] == "tool_forbidden"


def test_tool_schema_compaction_and_deferred_loading(client, user, call, read, monkeypatch):
    core_tools = tools_mod.internal_tools(tools_mod.MODULES)
    all_tools = tools_mod.internal_tools(tools_mod.MODULES, expanded_groups="all")
    core_names = {t["name"] for t in core_tools}
    all_names = {t["name"] for t in all_tools}

    assert "assistant_load_tools" in core_names
    assert "assistant_load_tools" not in all_names
    assert "kb_trash_document" not in core_names and "kb_trash_document" in all_names
    assert "finance_confirm_salary" not in core_names and "finance_confirm_salary" in all_names
    assert "calendar_save_schedule" not in core_names and "calendar_save_schedule" in all_names
    # Provider-facing wire payload stays compact (< 26 KB UTF-8) and every schema is valid Draft 2020-12 without titles.
    wire_core = json.dumps(providers.function_tools(core_tools, "anthropic"), ensure_ascii=False)
    wire_all = json.dumps(providers.function_tools(all_tools, "anthropic"), ensure_ascii=False)
    assert len(wire_core.encode()) < 26000
    assert len(wire_core.encode()) < len(wire_all.encode()) * 0.65
    for tool in all_tools:
        jsonschema.Draft202012Validator.check_schema(tool["schema"])
        assert "title" not in tool["schema"]

    # End-to-end deferred group loading: Round 1 loads calendar_manage, Round 2 sees & calls calendar_preview.
    requests = scripted(
        monkeypatch,
        [
            response(calls=[("assistant_load_tools", {"groups": ["calendar_manage"]})]),
            response(
                calls=[
                    (
                        "calendar_preview",
                        {
                            "title": "月度复盘",
                            "kind": "reminder",
                            "cadence": "monthly",
                            "start_date": "2026-12-01",
                            "day_of_month": 15,
                            "time_of_day": "09:00",
                        },
                    )
                ]
            ),
            response("已完成日程预览。"),
        ],
    )
    model = connection(client)
    run = begin(client, model, prompt="帮我预览每月15号提醒", modules=["calendar"])
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    round1_names = {t["name"] for t in requests[0]["tools"]}
    round2_names = {t["name"] for t in requests[1]["tools"]}
    assert "calendar_preview" not in round1_names and "assistant_load_tools" in round1_names
    assert "calendar_preview" in round2_names and "calendar_save_schedule" in round2_names
    # All available calendar deferred groups are now loaded, so assistant_load_tools is no longer needed.
    assert "assistant_load_tools" not in round2_names

    # Disallowed group (finance_salary when only calendar is enabled) fails without loading finance tools.
    bad_reqs = scripted(
        monkeypatch,
        [
            response(calls=[("assistant_load_tools", {"groups": ["finance_salary"]})]),
            response("无权展开工资工具。"),
        ],
    )
    denied = begin(client, model, prompt="展开工资工具", modules=["calendar"])
    denied_done = wait_run(client, denied["id"])
    assert denied_done["state"] == "completed", denied_done
    assert "finance_confirm_salary" not in {t["name"] for t in bad_reqs[1]["tools"]}
    assert "未在当前会话授权范围内" in json.dumps(bad_reqs[1]["history"], ensure_ascii=False)

    # Restricted source_scope (specific document) must hide assistant_load_tools and deferred/cross-module tools.
    doc = article(call, read, "受限文档")
    scoped_tools = tools_mod.internal_tools(
        tools_mod.MODULES,
        source_scope={"mode": "documents", "library_ids": [], "document_ids": [doc["id"]]},
    )
    scoped_names = {t["name"] for t in scoped_tools}
    assert "assistant_load_tools" not in scoped_names
    assert "link_list" not in scoped_names
    assert "kb_trash_document" not in scoped_names


def test_cross_module_link_tools_preview_version_and_boundaries(client, user, call, read, monkeypatch):
    doc = article(call, read, "报销发票凭证")
    list_id = read("todo_list_lists")["items"][0]["id"]
    book_id = read("finance_list_books")["items"][0]["id"]
    account_id = call(
        "finance_create_account",
        {"book_id": book_id, "name": "报销卡", "opening_balance": "500.00", "opening_date": "2026-12-01"},
    ).json()["id"]
    tx = call(
        "finance_create_entry",
        {
            "book_id": book_id,
            "account_id": account_id,
            "business_date": "2026-12-10",
            "currency": "CNY",
            "kind": "expense",
            "amount": "88.00",
            "category": "差旅",
            "merchant": "高铁票",
        },
    ).json()

    model = connection(client)

    # 1. todo_from_document -> approval preview shows authoritative doc + list titles -> creates todo & link.
    # 2. finance_attach_document with stale expected_version=99 -> self-corrects -> version=1 -> approval -> attaches.
    # 3. link_references (read-only) returns both the todo and the transaction!
    requests = scripted(
        monkeypatch,
        [
            response(calls=[("todo_from_document", {"document_id": doc["id"], "list_id": list_id})]),
            response(
                calls=[
                    (
                        "finance_attach_document",
                        {"transaction_id": tx["id"], "document_id": doc["id"], "expected_version": 99},
                    )
                ]
            ),
            response(
                calls=[
                    (
                        "finance_attach_document",
                        {"transaction_id": tx["id"], "document_id": doc["id"], "expected_version": tx["version"]},
                    )
                ]
            ),
            response(calls=[("link_references", {"target_type": "document", "target_id": doc["id"]})]),
            response("已建立待办与交易关联。"),
        ],
    )
    run = begin(client, model, prompt="把这张发票建待办并关联到高铁票交易", modules=["knowledge", "todos", "finance"])
    first_pending = wait_run(client, run["id"])
    assert first_pending["state"] == "awaiting_approval"
    first_call = next(b for b in first_pending["blocks"] if b["kind"] == "tool" and b["state"] == "pending")
    assert first_call["name"] == "todo_from_document"
    target_titles = {t["title"] for t in first_call["preview"]["targets"]}
    assert "报销发票凭证" in target_titles
    post(client, "approvals/" + first_call["id"], {"allow": True, "fingerprint": first_call["fingerprint"]})

    # Next approval is finance_attach_document after self-correcting version_conflict from 99 -> 1
    second_pending = wait_run(client, run["id"])
    assert second_pending["state"] == "awaiting_approval", second_pending
    second_call = next(b for b in second_pending["blocks"] if b["kind"] == "tool" and b["state"] == "pending")
    assert second_call["name"] == "finance_attach_document"
    attach_titles = {t["title"] for t in second_call["preview"]["targets"]}
    assert "报销发票凭证" in attach_titles and "高铁票" in attach_titles
    post(client, "approvals/" + second_call["id"], {"allow": True, "fingerprint": second_call["fingerprint"]})

    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assert len(requests) == 5
    # Verify link_references returned both todo and transaction
    ref_tool_msg = json.loads([m for m in requests[4]["history"] if m["role"] == "tool"][-1]["content"])
    kinds = {item["kind"] for item in ref_tool_msg["items"]}
    assert kinds == {"待办", "交易"}
    with transaction() as db:
        assert db.get(LedgerTransaction, tx["id"]).version == tx["version"] + 1
        assert db.scalar(select(Todo).where(Todo.owner_id == user)).title == "阅读：报销发票凭证"

    # Cross-module permission boundary: todos-only run MUST reject linking a document without leaking its title.
    todo_id = call("todo_create_item", {"list_id": list_id, "title": "核对发票"}).json()["id"]
    scripted(
        monkeypatch,
        [
            response(
                calls=[("link_create", {"todo_id": todo_id, "target_type": "document", "target_id": doc["id"]})]
            )
        ],
    )
    blocked = begin(client, model, prompt="关联文档", modules=["todos"])
    blocked_done = wait_run(client, blocked["id"])
    assert blocked_done["state"] == "failed"
    assert blocked_done["error_code"] == "tool_forbidden"
    assert "报销发票凭证" not in json.dumps(blocked_done, ensure_ascii=False)

    # Trashed document cannot be previewed/linked by todo_from_document.
    call("kb_trash_document", version(doc))
    scripted(
        monkeypatch,
        [
            response(calls=[("todo_from_document", {"document_id": doc["id"], "list_id": list_id})]),
            response("文档已移入回收站，无法关联。"),
        ],
    )
    trashed_run = begin(client, model, prompt="从已删除文档建待办", modules=["knowledge", "todos"])
    trashed_done = wait_run(client, trashed_run["id"])
    assert trashed_done["state"] == "completed"
    assert not any(b.get("state") == "pending" for b in trashed_done["blocks"])


def test_memory_chinese_2gram_batch_unseal_and_suggestion_prefilter(client, user, monkeypatch):
    enable(client, suggestions=True)
    # Seed 5 background memories
    contents = [
        "我目前常驻上海徐汇区办公。",
        "日常差旅报销走公司内部审批单。",
        "家庭主力银行卡为招商银行储蓄卡。",
        "家里猫的名字叫年糕，每月 5 号买猫粮。",
        "周报默认按已完成、进行中、下周计划三段写。",
    ]
    for text in contents:
        saved(client, text, category="background")

    # Verify overlapping Chinese 2-grams fix parity-shift misses ("去上海" vs "常驻上海").
    terms = memory.query_terms("下周去上海出差")
    assert "上海" in terms and "出差" in terms

    # Verify batch decryption calls vault.unlock only ONCE per list_memories/retrieve call (no N+1).
    real_unlock = memory.unlock
    unlock_calls = []

    def counted_unlock(*args, **kwargs):
        unlock_calls.append(args)
        return real_unlock(*args, **kwargs)

    monkeypatch.setattr(memory, "unlock", counted_unlock)

    with transaction() as db:
        hits = memory.retrieve(db, user, "下周去上海出差", [], True)
    assert any("常驻上海" in item["content"] for item in hits)
    assert len(unlock_calls) == 1

    unlock_calls.clear()
    listed = memory.list_memories(Actor(user, "user:" + user, kind="human"))
    assert len(listed["items"]) == 5
    assert len(unlock_calls) == 1

    # Verify worth_suggesting pre-filter skips trivial queries and keeps preference prompts.
    assert not context.worth_suggesting("帮我查一下今天待办")
    assert not context.worth_suggesting("汇总本月支出")
    assert not context.worth_suggesting("hi")
    assert context.worth_suggesting("请记住：先给结论，再给步骤。")
    assert context.worth_suggesting("以后回答默认用精简表格")

    # End-to-end: trivial prompt only fires ["answer"] (no extra "memory" LLM call).
    requests = summarizer(monkeypatch, suggestions=True)
    model = connection(client)
    trivial = begin(client, model, prompt="帮我查一下今天待办")
    assert wait_run(client, trivial["id"])["state"] == "completed"
    assert [r["purpose"] for r in requests] == ["answer"]

    # Preference prompt triggers both ["answer", "memory"].
    requests.clear()
    pref_run = begin(client, model, prompt="以后请默认先给结论，再给步骤。")
    assert wait_run(client, pref_run["id"])["state"] == "completed"
    assert [r["purpose"] for r in requests] == ["answer", "memory"]


def test_parallel_read_tools_concurrent_execution_and_deterministic_order(client, user, monkeypatch):
    barrier = threading.Barrier(3, timeout=3)
    real_invoke = runtime.invoke
    started = []
    lock = threading.Lock()

    def parallel_invoke(db, actor, name, payload, key=None):
        if name in {"todo_list_lists", "kb_list_libraries", "finance_list_books"}:
            with lock:
                started.append(name)
            # Only passes if all 3 threads enter invoke simultaneously!
            barrier.wait()
        return real_invoke(db, actor, name, payload, key)

    monkeypatch.setattr(runtime, "invoke", parallel_invoke)

    requests = scripted(
        monkeypatch,
        [
            response(
                calls=[
                    ("todo_list_lists", {}),
                    ("kb_list_libraries", {}),
                    ("finance_list_books", {}),
                    ("todo_create_list", {"name": "串行审批清单"}),
                ]
            ),
            response("并行读取完成，写操作已处理。"),
        ],
    )
    model = connection(client)
    run = begin(client, model, prompt="先并行查三个模块再新建清单", modules=["todos", "knowledge", "finance"])
    pending = wait_run(client, run["id"])
    assert pending["state"] == "awaiting_approval", pending
    assert len(started) == 3

    tool_blocks = [b for b in pending["blocks"] if b["kind"] == "tool"]
    assert [b["name"] for b in tool_blocks] == [
        "todo_list_lists",
        "kb_list_libraries",
        "finance_list_books",
        "todo_create_list",
    ]
    assert [b["state"] for b in tool_blocks] == ["completed", "completed", "completed", "pending"]

    # Approve the 4th write call and verify deterministic ordinal ordering in model history.
    write_block = tool_blocks[3]
    post(client, "approvals/" + write_block["id"], {"allow": True, "fingerprint": write_block["fingerprint"]})
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assistant_calls = next(m["tool_calls"] for m in requests[1]["history"] if m.get("tool_calls"))
    tool_results = [m["tool_call_id"] for m in requests[1]["history"] if m["role"] == "tool"]
    assert tool_results == [c["id"] for c in assistant_calls]


def test_max_rounds_soft_closing_synthesis_and_slot_wakeup(client, user, monkeypatch):
    assert runtime.MAX_ROUNDS == 12
    # 11 rounds of tool calls + 12th final round with tools=[] and synthesis hint.
    steps = [response(calls=[("todo_summary", {})]) for _ in range(runtime.MAX_ROUNDS - 1)]
    steps.append(response("已基于前 11 轮查询结果完成最终总结。"))
    requests = scripted(monkeypatch, steps)

    model = connection(client)
    run = begin(client, model, prompt="多轮查询测试", modules=["todos"])
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assert done["round_count"] == runtime.MAX_ROUNDS
    assert len(requests) == runtime.MAX_ROUNDS
    assert requests[-2]["tools"]
    assert requests[-1]["tools"] == []
    assert "工具调用轮次上限" in requests[-1]["history"][-1]["content"]

    # Verify execution_slot wakeup notification wakes waiters immediately (< 0.15s vs 0.5s fallback).
    async def check_wakeup():
        t0 = time.monotonic()
        with runtime.subscribe_slots() as wake:
            threading.Timer(0.02, runtime.notify_slots).start()
            await asyncio.wait_for(wake.wait(), timeout=0.4)
        return time.monotonic() - t0

    elapsed = asyncio.run(check_wakeup())
    assert elapsed < 0.2
