"""Exercise on-demand tool selection, durable approvals, prompt reuse and streaming."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from test_assistant import begin, connection, post, response, scripted, wait_run

from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.assistant_budget import reservation_estimate
from knowledgecenter.assistant_routing import LOAD_TOOLS, routed_tools
from knowledgecenter.assistant_tools import TOOL_MODULES, internal_tools
from knowledgecenter.db import transaction
from knowledgecenter.models import AssistantRun, AssistantToolCall, TodoList

DEFAULT = ["knowledge", "todos", "finance", "calendar"]


def names(tools):
    return {t["name"] for t in tools}


@pytest.mark.parametrize(
    ("prompt", "expected", "hidden"),
    [
        ("你好，请解释光合作用", set(), {"kb_search", "finance_list_books", "todo_list_lists"}),
        (
            "查一下知识库里的说明文档",
            {"kb_search", "kb_read_document"},
            {"kb_trash_document", "finance_statistics"},
        ),
        ("梳理日历和待办清单", {"calendar_events", "todo_list_items"}, {"finance_list_books", "kb_search"}),
        (
            "Summarize my monthly expenses",
            {"finance_statistics", "finance_list_books"},
            {"finance_commit_draft"},
        ),
        ("Create a new task", {"todo_create_item", "assistant_propose_todos"}, {"calendar_save_schedule"}),
        ("记一笔午餐 25 元", {"finance_prepare_entry", "finance_create_entry"}, {"todo_create_item"}),
        ("列出未完成的待办", {"todo_list_items"}, {"todo_create_item", "todo_set_status"}),
        ("标记待办已完成", {"todo_set_status"}, {"calendar_save_schedule"}),
        ("恢复回收站里的资料", {"kb_restore_document", "kb_list_trash"}, {"finance_create_entry"}),
        ("调用 todo_get_item", {"todo_get_item"}, {"finance_statistics"}),
    ],
)
def test_routing_shortcuts_are_bounded_and_deterministic(prompt, expected, hidden):
    tools = routed_tools(DEFAULT, {}, prompt)
    assert expected | {LOAD_TOOLS} <= names(tools)
    assert not names(tools).intersection(hidden)
    assert tools == routed_tools(list(reversed(DEFAULT)), {}, prompt)
    by_name = {tool["name"]: tool for tool in internal_tools(DEFAULT)}
    assert all(tool == by_name[tool["name"]] for tool in tools if tool["name"] != LOAD_TOOLS)


def test_definitions_are_fresh_and_permissions_are_not_cached():
    tools = internal_tools(DEFAULT)
    original = next(t for t in tools if t["name"] == "kb_search")
    original["schema"]["properties"].clear()
    assert next(t for t in internal_tools(["knowledge"]) if t["name"] == "kb_search")["schema"]["properties"]
    assert routed_tools([], {}, "查询工资和凭据", loaded=DEFAULT) == []
    narrow = {"mode": "documents", "document_ids": ["synthetic"]}
    limited = routed_tools(DEFAULT, narrow, "查询工资和凭据，删除资料", loaded=DEFAULT)
    assert names(limited) == names(internal_tools(DEFAULT, narrow))
    assert not {"finance_statistics", "kb_trash_document", LOAD_TOOLS}.intersection(names(limited))
    assert not any(t["approval"] for t in limited)
    assert set(TOOL_MODULES) >= names(limited)


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
def test_stable_prefix_and_small_ordinary_request(protocol):
    conn = {"id": "test", "protocol": protocol, "config": {"model": "synthetic", "max_output_tokens": 256}}
    t = datetime(2026, 1, 1, 16, 59, tzinfo=UTC)
    raw = [{"role": "user", "content": "你好"}]
    old = providers.timed_history(raw, {0: providers.turn_stamp(t, "Asia/Shanghai")})
    future = providers.timed_history(raw, {0: providers.turn_stamp(t + timedelta(days=1), "Asia/Shanghai")})
    assert raw == [{"role": "user", "content": "你好"}]
    assert "2026-01-02T00:59:00+08:00" in old[0]["content"]
    tools = routed_tools(DEFAULT, {}, "你好")
    assert names(tools) == {LOAD_TOOLS}
    first = providers.request_body(conn, old, tools, "default")
    longer = providers.request_body(
        conn, old + [{"role": "assistant", "content": "好"}] + future, tools, "default"
    )
    key = "input" if protocol == "responses" else "messages"
    assert longer[key][: len(first[key])] == first[key]
    assert {k: v for k, v in first.items() if k != key} == {k: v for k, v in longer.items() if k != key}
    assert "2026-01-03T" in json.dumps(longer[key][-1])
    assert (
        len(json.dumps(first))
        < len(json.dumps(providers.request_body(conn, old, internal_tools(DEFAULT), "default"))) / 6
    )
    estimate = reservation_estimate(conn, old, tools, "default")
    assert (
        estimate["text_tool_tokens"]
        == len(json.dumps(first, ensure_ascii=False, separators=(",", ":")).encode()) + 256
    )
    private = providers.request_body({**conn, "private_system": "memory-only"}, raw, [], "default")
    assert "memory-only" in json.dumps(private) and LOAD_TOOLS not in json.dumps(private)


def test_common_read_does_not_require_a_discovery_round(client, user, monkeypatch):
    requests = scripted(monkeypatch, [response(calls=[("kb_list_libraries", {})]), response("已查询")])
    run = begin(client, connection(client), prompt="我有哪些资料库？", modules=DEFAULT)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and len(done["usage"]) == len(requests) == 2
    assert requests[0]["tools"] == requests[1]["tools"]
    assert "kb_list_libraries" in names(requests[0]["tools"])
    assert "kb_create_library" not in names(requests[0]["tools"])
    assert [b["name"] for b in done["blocks"] if b["kind"] == "tool"] == ["kb_list_libraries"]


def test_loader_survives_approval_but_is_confined_to_one_turn(client, user, monkeypatch):
    requests = scripted(
        monkeypatch,
        [
            response(calls=[(LOAD_TOOLS, {"modules": ["todos"]})]),
            response(calls=[("todo_create_list", {"name": "Synthetic routed list"})]),
            response("完成"),
            response("下一条"),
        ],
    )
    model = connection(client)
    run = begin(client, model, prompt="那就照刚才说的做", modules=DEFAULT)
    pending = wait_run(client, run["id"])
    assert pending["state"] == "awaiting_approval", pending
    loader, write = [b for b in pending["blocks"] if b["kind"] == "tool"]
    assert loader["state"] == "completed" and loader["result"] == {"loaded_modules": ["todos"]}
    assert write["state"] == "pending" and write["preview"]["approval"]
    assert names(requests[0]["tools"]) == {LOAD_TOOLS}
    assert "todo_create_list" in names(requests[1]["tools"])
    assert "finance_statistics" not in names(requests[1]["tools"])
    assert requests[0]["history"][0] == requests[1]["history"][0]
    with transaction() as db:
        assert not db.scalar(select(TodoList).where(TodoList.name == "Synthetic routed list"))
        assert db.get(AssistantRun, run["id"]).context[0]["content"] == "那就照刚才说的做"
    post(client, "approvals/" + write["id"], {"allow": True, "fingerprint": write["fingerprint"]})
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and len(done["usage"]) == 3
    assert requests[1]["tools"] == requests[2]["tools"]
    assert (
        done["usage"][0]["reservation"]["text_tool_tokens"]
        < done["usage"][1]["reservation"]["text_tool_tokens"]
    )
    follow = begin(client, model, prompt="请解释光合作用", modules=DEFAULT, conv=done["conversation_id"])
    assert wait_run(client, follow["id"])["state"] == "completed"
    assert names(requests[3]["tools"]) == {LOAD_TOOLS}
    assert requests[3]["history"][0] == requests[0]["history"][0]
    with transaction() as db:
        assert len(list(db.scalars(select(TodoList).where(TodoList.name == "Synthetic routed list")))) == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"modules": ["secret_metadata"]},
        {"modules": ["web"]},
        {"modules": []},
        {"modules": ["finance", "finance"]},
        {"modules": "knowledge"},
        {"modules": ["todos"], "extra": True},
        {"modules": [{}]},
        [],
        None,
    ],
)
def test_loader_rejects_invalid_or_unauthorized_groups(client, user, monkeypatch, bad):
    scripted(monkeypatch, [response(calls=[(LOAD_TOOLS, bad)])])
    run = begin(client, connection(client), modules=DEFAULT)
    done = wait_run(client, run["id"])
    expected = "tool_arguments_invalid" if isinstance(bad, dict) else "provider_tool_invalid"
    assert done["state"] == "failed" and done["error_code"] == expected
    assert "loaded_modules" not in done["context_info"]
    with transaction() as db:
        assert not db.scalar(select(AssistantToolCall).where(AssistantToolCall.run_id == run["id"]))


def test_loading_and_calling_a_hidden_tool_together_rolls_back(client, user, monkeypatch):
    scripted(
        monkeypatch,
        [
            response(
                calls=[
                    (LOAD_TOOLS, {"modules": ["todos"]}),
                    ("todo_create_list", {"name": "Not offered"}),
                ]
            )
        ],
    )
    run = begin(client, connection(client), modules=DEFAULT)
    done = wait_run(client, run["id"])
    assert done["error_code"] == "tool_forbidden"
    assert "loaded_modules" not in done["context_info"]
    with transaction() as db:
        assert not db.scalar(select(AssistantToolCall).where(AssistantToolCall.run_id == run["id"]))
        assert not db.scalar(select(TodoList).where(TodoList.name == "Not offered"))


def test_first_visible_text_flushes_after_reasoning_without_waiting(client, user, monkeypatch):
    batches = []
    original = runtime.emit_batch

    def record(run_id, items):
        original(run_id, items)
        batches.append([(i["type"], i["delta"]) for i in items])

    async def stream(conn, history, tools, effort, accumulator):
        for delta in [{"reasoning_content": "准备"}, {"content": " "}, {"content": "首字"}]:
            for event in accumulator.feed({"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}):
                yield event
        # Check the commit before giving the runtime another chunk or EOF.
        assert ("text", " 首字") in batches[-1]
        for event in response("后续"):
            for item in accumulator.feed(event):
                yield item

    monkeypatch.setattr(runtime, "DELTA_FLUSH_SECONDS", 60)
    monkeypatch.setattr(runtime, "emit_batch", record)
    monkeypatch.setattr(providers, "stream_model", stream)
    run = begin(client, connection(client), modules=DEFAULT)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assert next(b["text"] for b in done["blocks"] if b["kind"] == "text") == " 首字后续"
