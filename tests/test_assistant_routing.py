"""Exercise on-demand tool selection, durable approvals, prompt reuse and streaming."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_assistant import begin, connection, post, response, scripted, wait_run
from test_assistant_history import conversation, seed_run

from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.actions import registry
from knowledgecenter.assistant_budget import reservation_estimate
from knowledgecenter.assistant_lists import list_request
from knowledgecenter.assistant_routing import LOAD_TOOLS, is_retry, routed_tools, with_retry_reads
from knowledgecenter.assistant_tools import TOOL_MODULES, internal_tools
from knowledgecenter.db import transaction
from knowledgecenter.models import AssistantRun, AssistantToolCall, TodoList

DEFAULT = ["knowledge", "todos", "finance", "calendar"]


def names(tools):
    return {t["name"] for t in tools}


@pytest.mark.parametrize(
    ("question", "tool", "direct"),
    [
        ("我有哪些资料库？", "kb_list_libraries", True),
        ("请查一下我有哪几个资料库，只查询一次资料库列表，只回复资料库名称。", "kb_list_libraries", True),
        ("列出我的待办清单名称", "todo_list_lists", True),
        ("请只列出我的账本名称。", "finance_list_books", True),
        ("List my libraries, names only.", "kb_list_libraries", True),
        ("What are my to-do lists?", "todo_list_lists", True),
        ("Show my ledgers", "finance_list_books", True),
        ("我一共有几个知识库？", "kb_list_libraries", False),
        ("How many to-do lists do I have?", "todo_list_lists", False),
        ("请列出我所有资料库的名称和说明。", "kb_list_libraries", False),
        ("显示我的知识库在线状态", "kb_list_libraries", False),
        ("列出待办清单的名称和归档状态", "todo_list_lists", False),
        ("List my to-do lists with colors", "todo_list_lists", False),
        ("列出每个账本的币种", "finance_list_books", False),
        ("Please list my ledgers and their currencies.", "finance_list_books", False),
    ],
)
def test_catalog_query_offers_one_read_and_a_way_to_expand(question, tool, direct):
    tools = routed_tools(DEFAULT, {}, question)
    assert [t["name"] for t in tools] == [tool, LOAD_TOOLS]
    assert not any(t["approval"] for t in tools)
    assert set(tools[-1]["schema"]["properties"]["modules"]["items"]["enum"]) == set(DEFAULT)
    assert bool(list_request(question, tool, standalone=True)) is direct
    assert tools == routed_tools(list(reversed(DEFAULT)), {}, question)
    assert tools[:1] == internal_tools(DEFAULT, names={tool})


@pytest.mark.parametrize(
    ("prompt", "necessary"),
    [
        ("列出资料库及其文档数量", {"kb_list_libraries", "kb_list_documents"}),
        ("搜索资料库中关于报销的文章", {"kb_search", "kb_read_article"}),
        ("列出我的资料库，并创建一个新的资料库", {"kb_list_libraries", "kb_create_library"}),
        ("我有哪些待办清单？顺便列出未完成任务。", {"todo_list_lists", "todo_list_items"}),
        ("我有几个账本？本月支出多少？", {"finance_list_books", "finance_statistics"}),
        ("我有哪些资料库和待办清单？", {"kb_list_libraries", "todo_list_lists"}),
        ("List my libraries with descriptions and search each one.", {"kb_search", "kb_list_libraries"}),
        ("列出我的账本名称，再调用 finance_list_accounts", {"finance_list_accounts", "finance_list_books"}),
    ],
)
def test_compound_queries_keep_the_existing_read_or_write_path(prompt, necessary):
    assert necessary <= names(routed_tools(DEFAULT, {}, prompt))


def test_focus_preserves_images_small_selections_and_scope_limits():
    question = "我有哪些资料库？"
    assert "kb_search" in names(routed_tools(DEFAULT, {}, question, has_images=True))
    assert routed_tools([], {}, question) == []
    assert "kb_list_libraries" not in names(routed_tools(["todos", "finance"], {}, question))
    assert names(routed_tools(["todos"], {}, "列出我的待办清单名称")) == {"todo_list_lists", LOAD_TOOLS}
    assert routed_tools(["todos"], {}, "继续上次的任务") == internal_tools(["todos"])
    narrow = {"mode": "libraries", "library_ids": ["synthetic"]}
    small = routed_tools(DEFAULT, narrow, question)
    assert names(small) == {"kb_list_libraries", LOAD_TOOLS}
    assert "finance" not in small[-1]["schema"]["properties"]["modules"]["items"]["enum"]
    expanded = routed_tools(DEFAULT, narrow, question, loaded=DEFAULT)
    assert expanded == internal_tools(DEFAULT, narrow)
    assert "finance_list_books" not in names(routed_tools(DEFAULT, narrow, "列出我的账本"))
    assert "kb_create_library" not in names(expanded)


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
def test_catalog_budget_and_request_share_the_small_tool_set(protocol):
    conn = {"id": "test", "protocol": protocol, "config": {"model": "synthetic", "max_output_tokens": 256}}
    for question, control in [
        ("我有哪些资料库？", "搜索知识库"),
        ("我有哪些待办清单？", "查询待办任务"),
        ("我有哪些账本？", "查询账本流水"),
    ]:
        history = [{"role": "user", "content": question}]
        tools = routed_tools(DEFAULT, {}, question)
        original = routed_tools(DEFAULT, {}, control)
        body = providers.request_body(conn, history, tools, "default")
        assert len(body["tools"]) == 2
        actual = len(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode())
        assert actual + 256 == reservation_estimate(conn, history, tools, "default")["text_tool_tokens"]
        assert actual + 256 < reservation_estimate(conn, history, original, "default")["text_tool_tokens"]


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


def test_only_explicit_short_retries_can_reuse_read_hints():
    for text in (
        "请再试一下。",
        "继续",
        "接着吧",
        "重试",
        "再查一遍",
        "再帮我试一试",
        "Please try again!",
        "retry",
    ):
        assert is_retry(text)
    for text in ("再见", "不要重试", "继续删除", "再来一个笑话", "retry and delete", "再试一下，转账"):
        assert not is_retry(text)
    run = SimpleNamespace(modules=[*DEFAULT, "secret_metadata"], source_scope={})
    tools = routed_tools(run.modules, {}, "继续")
    for name in (
        "kb_create_library",
        "assistant_propose_document",
        "secrets_find_entries",
        "ext_1",
        LOAD_TOOLS,
    ):
        assert with_retry_reads(run, tools, name) == tools
    for name in ("kb_search", "todo_list_items", "finance_statistics", "calendar_events"):
        reads = with_retry_reads(run, tools, name)
        assert name in names(reads) and LOAD_TOOLS in names(reads)
        assert all(
            TOOL_MODULES[n] == TOOL_MODULES[name] and not registry[n].write
            for n in names(reads) - {LOAD_TOOLS}
        )
    full = tools + [{"name": f"ext_{i}"} for i in range(99)]
    assert with_retry_reads(run, full, "kb_search") == full


@pytest.mark.parametrize("boundary", ["disabled", "conversation", "topic", "scope", "revoked"])
def test_retry_respects_current_scope_and_history_cutoffs(client, user, monkeypatch, boundary):
    model = connection(client)
    requests = scripted(monkeypatch, [response("无操作")])
    first = begin(client, model, "我有哪些资料库？", modules=DEFAULT)
    done = wait_run(client, first["id"])
    assert done["state"] == "completed" and not requests
    conv = done["conversation_id"]
    if boundary == "topic":
        seed_run(user, {"id": conv})
    elif boundary == "conversation":
        conv = None
    elif boundary in {"scope", "revoked"}:
        with transaction() as db:
            row = db.get(AssistantRun, first["id"])
            if boundary == "scope":
                row.source_scope = {"mode": "documents", "document_ids": [first["id"]]}
            else:
                row.context_info = {**row.context_info, "documents": {"missing": 1}}
    modules = DEFAULT[1:] if boundary == "disabled" else DEFAULT
    retry = begin(client, model, "再试试", modules=modules, conv=conv)
    result = wait_run(client, retry["id"])
    assert result["state"] == "completed" and len(requests) == 1
    assert names(requests[0]["tools"]) == {LOAD_TOOLS}


@pytest.mark.parametrize("timeout", [False, True])
def test_interrupted_search_only_suggests_reads_after_timeout(client, user, monkeypatch, timeout):
    model = connection(client)
    with monkeypatch.context() as setup:
        setup.setattr(runtime, "launch", lambda *_: None)
        first = begin(client, model, "搜索知识库", modules=DEFAULT)
        request = {"id": "synthetic", "name": "kb_search", "arguments": '{"query":"园艺"}'}
        runtime.save_response(
            first["id"],
            {"role": "assistant", "content": "", "tool_calls": [request]},
            internal_tools(DEFAULT),
            1,
        )
        runtime.finish_run(
            first["id"], "failed" if timeout else "canceled", error_code="timeout" if timeout else None
        )
    requests = scripted(monkeypatch, [response("仅说明")])
    retry = begin(client, model, "再试试", modules=DEFAULT, conv=first["conversation_id"])
    result = wait_run(client, retry["id"])
    assert result["state"] == "completed" and len(requests) == 1
    assert ("kb_search" in names(requests[0]["tools"])) is timeout
    assert all(b["kind"] != "tool" for b in result["blocks"])


def test_retry_reads_survive_discovery_without_reusing_old_grants(client, user, monkeypatch):
    model = connection(client)
    requests = scripted(
        monkeypatch,
        [
            response("", [(LOAD_TOOLS, {"modules": ["todos"]})]),
            response("仅说明"),
        ],
    )
    first = begin(client, model, "我有哪些资料库？", modules=DEFAULT)
    done = wait_run(client, first["id"])
    retry = begin(client, model, "Try again!", modules=DEFAULT, conv=done["conversation_id"])
    result = wait_run(client, retry["id"])
    assert result["state"] == "completed" and len(requests) == 2
    assert requests[0]["tools"] == routed_tools(DEFAULT, {}, "搜索知识库")
    assert "todo_create_list" in names(requests[1]["tools"])
    assert "kb_search" in names(requests[1]["tools"])
    assert "kb_create_library" not in names(requests[1]["tools"])
    assert not any(b.get("name") == "kb_search" for b in result["blocks"])
    for request, usage in zip(requests, result["usage"], strict=True):
        estimate = reservation_estimate(
            runtime.catalog.get_connection(model["id"]),
            request["history"],
            request["tools"],
            request["effort"],
        )
        assert usage["reservation"]["text_tool_tokens"] == estimate["text_tool_tokens"]


def test_duplicate_call_id_and_forbidden_module_are_distinct(client, user, monkeypatch):
    model = connection(client)
    # A catalog question may be answered directly, without a second round.
    prompt = "分析知识库中的园艺说明"
    step = response("查询中", [("kb_list_libraries", {})])
    requests = scripted(monkeypatch, [step, step, step])
    first = begin(client, model, prompt, modules=DEFAULT)
    duplicate = wait_run(client, first["id"])
    assert len(requests) == 2
    assert duplicate["error_code"] == "provider_tool_invalid" and "标识重复" in duplicate["error"]
    assert len([b for b in duplicate["blocks"] if b["kind"] == "tool"]) == 1
    second = begin(client, model, prompt, modules=DEFAULT[1:])
    forbidden = wait_run(client, second["id"])
    assert forbidden["error_code"] == "tool_forbidden" and "未授权" in forbidden["error"]
    assert "标识重复" not in forbidden["error"] and "未加载" not in forbidden["error"]


def test_common_read_does_not_require_a_discovery_round(client, user, monkeypatch):
    requests = scripted(monkeypatch, [])
    run = begin(client, connection(client), prompt="我有哪些资料库？", modules=DEFAULT)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and len(done["usage"]) == len(requests) == 0
    assert done["blocks"][-1]["text"] == "个人资料"
    assert [b["name"] for b in done["blocks"] if b["kind"] == "tool"] == ["kb_list_libraries"]


def test_catalog_metadata_requires_only_the_answer_round(client, user, monkeypatch):
    requests = scripted(monkeypatch, [response("这里是说明")])
    run = begin(client, connection(client), "请列出我的资料库名称和说明。", modules=DEFAULT)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and len(done["usage"]) == len(requests) == 1
    assert not requests[0]["tools"]
    assert requests[0]["history"][-1]["role"] == "tool"
    assert done["usage"][0]["round"] == 1 and done["usage"][0]["total_tokens"] == 120
    assert [b["text"] for b in done["blocks"] if b["kind"] == "text"][-1] == "这里是说明"


def test_catalog_can_expand_and_the_next_turn_starts_fresh(client, user, monkeypatch):
    question = "请只列出我的资料库名称。"
    conv = conversation(client)
    seed_run(user, conv)
    requests = scripted(
        monkeypatch,
        [
            response("", [(LOAD_TOOLS, {"modules": ["knowledge"]})]),
            response("", [("kb_list_documents", {})]),
            response("已处理"),
            response("", [("kb_list_libraries", {})]),
        ],
    )
    model = connection(client)
    first = begin(client, model, question, modules=DEFAULT, conv=conv["id"])
    done = wait_run(client, first["id"])
    assert done["state"] == "completed" and len(requests) == len(done["usage"]) == 3
    assert names(requests[0]["tools"]) == {"kb_list_libraries", LOAD_TOOLS}
    assert names(requests[1]["tools"]) == names(internal_tools(["knowledge"])) | {LOAD_TOOLS}
    assert requests[1]["tools"] == requests[2]["tools"]
    assert "knowledge" not in requests[1]["tools"][-1]["schema"]["properties"]["modules"]["items"]["enum"]
    second = begin(client, model, question, modules=DEFAULT, conv=first["conversation_id"])
    final = wait_run(client, second["id"])
    assert final["state"] == "completed" and len(final["usage"]) == 1
    assert len(requests) == 4 and requests[3]["tools"] == requests[0]["tools"]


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
    assert "本轮未加载" in done["error"]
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
