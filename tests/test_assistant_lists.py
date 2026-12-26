"""Short-circuit only simple names after the real, scoped business read."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_assistant import begin, connection, post, response, scripted, wait_run

from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.assistant_lists import list_request, list_text
from knowledgecenter.assistant_routing import LOAD_TOOLS
from knowledgecenter.assistant_tools import bounded_result
from knowledgecenter.cli import create_user
from knowledgecenter.common import Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import AssistantRun, AssistantToolCall, Audit, Book, Library, TodoList

LIBRARIES = "kb_list_libraries"
MODULES = ["knowledge", "todos", "finance", "calendar"]
QUESTION = "请查一下我有哪几个资料库，只查询一次资料库列表，只回复资料库名称。"


@pytest.mark.parametrize(
    "prompt",
    [
        "我有哪些资料库？",
        "我的资料库有哪些？",
        "帮我看看我目前有哪些资料库？",
        "请查询我有哪些资料库。",
        "我有哪些知识库？只列出名称。",
        QUESTION,
        "List my libraries, names only.",
    ],
)
def test_recognizes_a_complete_request(prompt):
    assert list_request(prompt, LIBRARIES, standalone=True)
    assert not list_request(prompt, "todo_list_lists", standalone=True)
    assert not list_request(prompt, "kb_search", standalone=True)


@pytest.mark.parametrize(
    "prompt",
    [
        "我有几个资料库？",
        "我有哪些资料库？分别统计文档数。",
        "我有哪些在线资料库？",
        "请查询我有哪些资料库，列出名称和说明。",
        "列出资料库并新增一个。",
        "按时间排序，列出我的资料库。",
        "只列出名称",
        "只回复资料库名称。",
        "List my libraries in JSON.",
    ],
)
def test_ambiguous_or_compound_request_needs_the_model(prompt):
    assert not list_request(prompt, LIBRARIES, standalone=True)


def test_previous_instructions_require_explicit_names_and_untrusted_rows_fall_back():
    assert not list_request("我有哪些资料库？", LIBRARIES, standalone=False)
    assert list_request(QUESTION, LIBRARIES, standalone=False)
    assert list_text({"items": []}, "empty") == "empty"
    assert list_text({"items": [{"name": "A"}, {"name": "B"}, {"name": "A"}]}, "empty") == "A\n\nB\n\nA"
    for result in [
        None,
        {},
        {"items": None},
        {"items": [], "has_more": True},
        {"items": [], "error": "failed"},
        {"items": [{}]},
        {"items": [{"name": 3}]},
        {"items": [{"name": "A"}, None]},
        bounded_result({"items": [{"name": "A", "description": "x" * 24000}]}),
    ]:
        assert list_text(result, "empty") is None
    for name in ["", " ", "A\nB", "[link](https://invalid.example)", "# 标题", "A[[source:id]]", "A\u202eB"]:
        assert list_text({"items": [{"name": name}]}, "empty") is None


def test_restricted_names_one_usage_event_replay_and_followup(client, user, monkeypatch):
    other = create_user("another-owner", "synthetic-test-password")
    with transaction() as db:
        allowed = Library(
            owner_id=user, name="星河资料库", description="不要输出描述", directory=str(uuid4())
        )
        db.add_all(
            [
                allowed,
                Library(owner_id=user, name="未选中的库", directory=str(uuid4())),
                Library(owner_id=other, name="其他账户", directory=str(uuid4())),
            ]
        )
        db.flush()
        scope = {"mode": "libraries", "library_ids": [allowed.id]}

    requests = scripted(monkeypatch, [response("", [(LIBRARIES, {})]), response("继续")])
    model = connection(client)
    run = begin(client, model, QUESTION, modules=MODULES, source_scope=scope)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed"
    assert done["round_count"] == len(done["usage"]) == len(requests) == 1
    assert [b["text"] for b in done["blocks"] if b["kind"] == "text" and b["text"]] == ["星河资料库"]
    assert done["blocks"][-1]["key"] == "2:text"
    assert all(b["key"].startswith("1:") for b in done["blocks"] if b["kind"] == "tool")
    assert "其他账户" not in str(done) and "未选中的库" not in str(done)
    with transaction() as db:
        call = db.scalars(select(AssistantToolCall).where(AssistantToolCall.run_id == run["id"])).one()
        assert call.source == "internal" and call.name == LIBRARIES and call.state == "completed"
        logged = db.scalars(
            select(Audit).where(Audit.object_id == call.id, Audit.action == "assistant.tool_completed")
        ).one()
        assert logged.owner_id == user and logged.details["tool"] == LIBRARIES
        history = db.get(AssistantRun, run["id"]).context
        assert runtime.closed_context(history) == history
        assert [m["role"] for m in history] == ["user", "assistant", "tool", "assistant"]
        assert history[-1] == {"role": "assistant", "content": "星河资料库", "tool_calls": []}
    for protocol in ("responses", "chat_completions", "anthropic"):
        conn = {
            "id": model["id"],
            "protocol": protocol,
            "config": {"model": "demo", "max_output_tokens": 128},
        }
        body = providers.request_body(conn, history, [], "default")
        assert "星河资料库" in json.dumps(body.get("input", body.get("messages"))[-1], ensure_ascii=False)
    events = client.get(f"/api/v1/assistant/runs/{run['id']}/events").text
    frames = [json.loads(line[6:]) for line in events.splitlines() if line.startswith("data: ")]
    text = [e["payload"]["delta"] for e in frames if e["kind"] == "delta" and e["payload"]["type"] == "text"]
    assert [piece for piece in text if piece] == ["星河资料库"] and len(requests) == 1
    assert any(e["kind"] == "delta" and e["payload"]["key"] == "2:text" for e in frames)
    follow = begin(client, model, "继续", modules=MODULES, conv=run["conversation_id"], source_scope=scope)
    assert wait_run(client, follow["id"])["state"] == "completed"
    assert requests[1]["history"][-2] == history[-1]


@pytest.mark.parametrize(
    ("prompt", "name", "table"),
    [
        ("我有哪些待办清单？只查询一次清单列表，回复清单名称即可，不展开任务。", "todo_list_lists", TodoList),
        ("请只列出我的账本名称。", "finance_list_books", Book),
    ],
)
def test_other_allowed_name_lists(client, user, monkeypatch, prompt, name, table):
    with transaction() as db:
        db.add(table(name="示例项目", owner_id=user))
    requests = scripted(monkeypatch, [response("", [(name, {})])])
    run = begin(client, connection(client), prompt, modules=MODULES)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and len(requests) == 1
    block = done["blocks"][-1]
    assert block["kind"] == "text" and "示例项目" in block["text"]


@pytest.mark.parametrize("case", ["failed", "error", "partial", "siblings", "different", "text", "details"])
def test_fallback_keeps_normal_second_round(client, user, monkeypatch, case):
    calls = [(LIBRARIES, {})]
    if case == "siblings":
        calls.append((LIBRARIES, {}))
    if case == "different":
        calls = [(LOAD_TOOLS, {"modules": ["knowledge"]})]
    if case in {"error", "partial"}:
        result = {"error": "failed"} if case == "error" else {"items": [], "has_more": True}
        monkeypatch.setattr(runtime, "invoke", lambda *a: result)
    if case == "failed":

        def reject(*args):
            raise Problem("denied", "读取失败", 403)

        monkeypatch.setattr(runtime, "invoke", reject)
    question = "我有哪些资料库？按名称排序。" if case == "details" else QUESTION
    requests = scripted(
        monkeypatch, [response("正在查询" if case == "text" else "", calls), response("由模型回答")]
    )
    run = begin(client, connection(client), question, modules=MODULES)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and done["round_count"] == len(requests) == 2
    assert [b["text"] for b in done["blocks"] if b["kind"] == "text"][-1] == "由模型回答"


@pytest.mark.parametrize("hidden", ["todo_list_lists", "kb_list_documents"])
def test_unoffered_sibling_blocks_the_whole_batch(client, user, monkeypatch, hidden):
    requests = scripted(monkeypatch, [response("", [(LIBRARIES, {}), (hidden, {})])])
    run = begin(client, connection(client), QUESTION, modules=MODULES)
    done = wait_run(client, run["id"])
    assert done["state"] == "failed" and done["error_code"] == "tool_forbidden" and len(requests) == 1
    assert not any(b["kind"] == "tool" for b in done["blocks"])


def test_model_session_ends_at_approval_and_resumes_with_new_session(client, user, monkeypatch):
    steps = [response("", [("todo_create_list", {"name": "审批测试"})]), response("已拒绝")]
    sessions, closed = [], []
    close = runtime.ModelSession.__aexit__

    async def observe_close(session, *exc):
        await close(session, *exc)
        closed.append(session)

    async def stream(conn, history, tools, effort, accumulator):
        sessions.append(conn["_model_session"])
        for payload in steps[len(sessions) - 1]:
            for item in accumulator.feed(payload):
                yield item

    monkeypatch.setattr(runtime.ModelSession, "__aexit__", observe_close)
    monkeypatch.setattr(providers, "stream_model", stream)
    run = begin(client, connection(client), "新建待办清单", modules=["todos"])
    pending = wait_run(client, run["id"])
    assert pending["state"] == "awaiting_approval"
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    post(client, "approvals/" + block["id"], {"allow": False, "fingerprint": block["fingerprint"]})
    assert wait_run(client, run["id"])["state"] == "completed"
    assert len(sessions) == 2 and sessions[0] in closed and sessions[0] is not sessions[1]
