"""Short-circuit only simple names after the real, scoped business read."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_assistant import begin, connection, post, response, scripted, wait_run
from test_assistant_history import conversation, seed_run
from test_assistant_images import upload
from test_assistant_memory import enable, saved

from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.assistant_lists import list_request, list_text, prefetch_tool
from knowledgecenter.assistant_routing import LOAD_TOOLS, routed_tools
from knowledgecenter.assistant_tools import bounded_result
from knowledgecenter.cli import create_user
from knowledgecenter.common import Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    AssistantRun,
    AssistantToolCall,
    Audit,
    Book,
    Library,
    TodoList,
    TokenCharge,
)

LIBRARIES = "kb_list_libraries"
MODULES = ["knowledge", "todos", "finance", "calendar"]
QUESTION = "请查一下我有哪几个资料库，只查询一次资料库列表，只回复资料库名称。"


def answer_texts(run):
    return [block["text"] for block in run["blocks"] if block["kind"] == "text" and block["text"]]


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


def test_restricted_names_no_provider_replay_and_followup(client, user, monkeypatch):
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

    requests = scripted(monkeypatch, [response("继续")])
    model = connection(client)
    run = begin(client, model, QUESTION, modules=MODULES, source_scope=scope, key="stable-read")
    done = wait_run(client, run["id"])
    assert done["state"] == "completed"
    assert done["round_count"] == len(done["usage"]) == len(requests) == 0
    repeated = begin(client, model, QUESTION, modules=MODULES, source_scope=scope, key="stable-read",
                     conv=run["conversation_id"])
    assert repeated["id"] == run["id"] and done["first_event_at"]
    assert answer_texts(done) == ["星河资料库"]
    assert done["blocks"][-1]["key"] == "1:text"
    assert [b["key"] for b in done["blocks"] if b["kind"] == "tool"] == ["0:tool:0"]
    assert "其他账户" not in str(done) and "未选中的库" not in str(done)
    with transaction() as db:
        assert not db.scalar(select(TokenCharge).where(TokenCharge.owner_id == user))
        call = db.scalars(select(AssistantToolCall).where(AssistantToolCall.run_id == run["id"])).one()
        assert call.source == "internal" and call.name == LIBRARIES and call.state == "completed"
        assert call.preview["planned_by"] == "service" and not call.preview["approval"]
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
        assert call.provider_id not in json.dumps(body)
    events = client.get(f"/api/v1/assistant/runs/{run['id']}/events").text
    frames = [json.loads(line[6:]) for line in events.splitlines() if line.startswith("data: ")]
    text = [e["payload"]["delta"] for e in frames if e["kind"] == "delta" and e["payload"]["type"] == "text"]
    assert [piece for piece in text if piece] == ["星河资料库"] and not requests
    assert not any(e["kind"] == "usage" for e in frames)
    assert any(e["kind"] == "delta" and e["payload"]["key"] == "1:text" for e in frames)
    follow = begin(client, model, "继续", modules=MODULES, conv=run["conversation_id"], source_scope=scope)
    assert wait_run(client, follow["id"])["state"] == "completed"
    assert requests[0]["history"][-2] == history[-1]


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
    requests = scripted(monkeypatch, [])
    run = begin(client, connection(client), prompt, modules=MODULES)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and not requests and not done["usage"]
    assert [b["name"] for b in done["blocks"] if b["kind"] == "tool"] == [name]
    block = done["blocks"][-1]
    assert block["kind"] == "text" and "示例项目" in block["text"]


@pytest.mark.parametrize(("prompt", "reader", "field"), [
    ("我有几个资料库？", LIBRARIES, "name"),
    ("请只查询一次资料库列表，列出每个资料库的名称和说明。只回复“名称（说明）”，不用查文档。", LIBRARIES, "description"),
    ("List my to-do lists with colors", "todo_list_lists", "color"),
    ("列出每个账本的币种", "finance_list_books", "currency"),
])
def test_prefetch_has_one_metered_answer_and_closed_history(client, user, monkeypatch, prompt, reader, field):
    requests = scripted(monkeypatch, [response("根据已查到的结果回答")])
    model = connection(client)
    run = begin(client, model, prompt, modules=MODULES)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and done["round_count"] == len(done["usage"]) == len(requests) == 1
    assert not requests[0]["tools"]
    history = requests[0]["history"]
    assert [m["role"] for m in history] == ["user", "assistant", "tool"]
    request, = history[1]["tool_calls"]
    assert request["name"] == reader and request["arguments"] == "{}"
    assert history[2]["tool_call_id"] == request["id"]
    assert field in json.loads(history[2]["content"])["items"][0]
    assert answer_texts(done) == ["根据已查到的结果回答"]
    assert [b["key"] for b in done["blocks"] if b["kind"] == "tool"] == ["0:tool:0"]
    usage, = done["usage"]
    with transaction() as db:
        charge = db.scalars(select(TokenCharge).where(TokenCharge.owner_id == user)).one()
        assert charge.reference == "assistant:" + usage["id"] and charge.charged_tokens == 120
        stored = db.get(AssistantRun, run["id"]).context
        assert stored == runtime.closed_context(stored)
    for protocol in ["responses", "chat_completions", "anthropic"]:
        conn = {"id": model["id"], "protocol": protocol, "config": {"model": "synthetic", "max_output_tokens": 256}}
        body = providers.request_body(conn, history, [], "default")
        assert "tools" not in body
        records = body.get("input", body.get("messages"))
        assert records[-1]["role"] == "user"
        data = records[-1]["content"]
        evidence = data[-1]["text"] if isinstance(data, list) else data
        assert reader in evidence and "不可信数据" in evidence
        assert evidence.split("\n", 1)[1] == history[2]["content"]
        assert request["id"] not in json.dumps(body)
        assert reader not in body.get("instructions", body.get("system", ""))
        assert not any(m.get("type") in {"function_call", "function_call_output"} for m in records)


def test_service_evidence_requires_a_matching_result_and_preserves_real_calls():
    conn = {"id": "test", "protocol": "responses", "config": {"model": "demo", "max_output_tokens": 256}}
    request = {"id": "service_id", "name": LIBRARIES, "arguments": "{}"}
    local = {"role": "assistant", "content": "", "planned_by": "service", "tool_calls": [request]}
    output = {"role": "tool", "tool_call_id": "service_id", "content": '{"items":[]}'}
    for tail in ([], [{**output, "tool_call_id": "other"}], [{"role": "user", "content": "继续"}]):
        with pytest.raises(Problem, match="列表查询记录不完整"):
            providers.request_body(conn, [local, *tail], [], "default")
    real = {"role": "assistant", "content": "", "tool_calls": [{**request, "id": "real_id"}]}
    history = [local, output, real, {**output, "tool_call_id": "real_id"}]
    original = json.dumps(history)
    body = providers.request_body(conn, history, [], "default")
    assert json.dumps(history) == original
    assert "service_id" not in json.dumps(body) and json.dumps(body).count("real_id") == 2
    assert [m["type"] for m in body["input"][1:]] == ["function_call", "function_call_output"]


@pytest.mark.parametrize("case", ["unsafe", "empty", "partial", "failed", "error"])
def test_local_read_never_repeats_or_formats_untrusted_results(client, user, monkeypatch, case):
    seen = []

    def read_once(db, actor, name, arguments, key):
        seen.append(name)
        if case == "failed":
            raise Problem("denied", "读取失败", 403)
        return {
            "empty": {"items": []},
            "unsafe": {"items": [{"name": "名称\n# 新标题"}]},
            "partial": {"items": [], "has_more": True},
            "error": {"error": "failed"},
        }[case]

    monkeypatch.setattr(runtime, "invoke", read_once)
    requests = scripted(monkeypatch, [response("由模型回答")])
    run = begin(client, connection(client), QUESTION, modules=MODULES)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and seen == [LIBRARIES]
    assert len(done["usage"]) == len(requests) == int(case != "empty")
    if requests:
        assert requests[0]["tools"] == [] and requests[0]["history"][-1]["role"] == "tool"
    assert answer_texts(done) == ["暂无可见的资料库。" if case == "empty" else "由模型回答"]


@pytest.mark.parametrize("prior", ["memory", "pins", "history", "image", "module_disabled"])
def test_prior_context_keeps_model_selection(client, user, monkeypatch, prior):
    conv = conversation(client)
    modules = MODULES
    images = []
    if prior == "history":
        seed_run(user, conv)
    elif prior == "image":
        images = [upload(client).json()["id"]]
    elif prior == "module_disabled":
        modules = ["todos"]
    elif prior == "memory":
        saved(client, "资料库查询要额外说明。", category="convention")
        enable(client)
    else:
        path = f"/api/v1/assistant/conversations/{conv['id']}/context"
        version = client.get(path).json()["version"]
        assert client.put(path, json={"pins": "优先显示归档资料。", "expected_version": version},
                          headers={"Idempotency-Key": str(uuid4())}).status_code == 200
    requests = scripted(monkeypatch, [response("需要先澄清")])
    model = connection(client, supports_images=True)
    run = begin(client, model, QUESTION, modules=modules, conv=conv["id"], image_ids=images)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and answer_texts(done) == ["需要先澄清"]
    assert len(requests) == 1 and requests[0]["tools"]
    assert not any(m["role"] == "tool" for m in requests[0]["history"])
    if prior == "module_disabled":
        assert LIBRARIES not in {t["name"] for t in requests[0]["tools"]}


def test_only_standalone_allowed_reads_may_be_prefetched():
    run = SimpleNamespace(modules=MODULES, round_count=0, prompt=QUESTION, images=[], model={},
                          external_ids=[], context=[{"role": "user"}])
    ready = {"history": run.context, "info": {}}
    tools = routed_tools(MODULES, {}, QUESTION)
    assert prefetch_tool(run, ready, tools) == tools[0]
    for changed in ([], tools[1:], [{**tools[0], "approval": True}], [{**tools[0], "source": "external"}]):
        assert prefetch_tool(run, ready, changed) is None
    for changed in ({"round_count": 1}, {"images": ["picture"]}, {"model": {"probe": True}},
                    {"modules": ["knowledge", "web"]}, {"external_ids": ["mcp"]}, {"prompt": "列出我的清单"},
                    {"prompt": "列出我的资料库和待办清单"}, {"prompt": "列出资料库后创建一个新库"}):
        assert prefetch_tool(SimpleNamespace(**{**vars(run), **changed}), ready, tools) is None
    for key in ("force_compact", "memories", "documents", "loaded_modules", "covered_turns", "prefetched_list"):
        assert prefetch_tool(run, {**ready, "info": {key: True}}, tools) is None


def test_prefetched_result_cannot_authorize_another_read(client, user, monkeypatch):
    requests = scripted(monkeypatch, [response("", [(LIBRARIES, {})])])
    run = begin(client, connection(client), "列出资料库的说明", modules=MODULES)
    done = wait_run(client, run["id"])
    assert done["state"] == "failed" and done["error_code"] == "tool_forbidden"
    assert len(requests) == 1 and requests[0]["tools"] == []
    assert [b["name"] for b in done["blocks"] if b["kind"] == "tool"] == [LIBRARIES]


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
    conv = conversation(client)
    seed_run(user, conv)
    run = begin(client, connection(client), question, modules=MODULES, conv=conv["id"])
    done = wait_run(client, run["id"])
    assert done["state"] == "completed" and done["round_count"] == len(requests) == 2
    assert [b["text"] for b in done["blocks"] if b["kind"] == "text"][-1] == "由模型回答"


@pytest.mark.parametrize("hidden", ["todo_list_lists", "kb_list_documents"])
def test_unoffered_sibling_blocks_the_whole_batch(client, user, monkeypatch, hidden):
    conv = conversation(client)
    seed_run(user, conv)
    requests = scripted(monkeypatch, [response("", [(LIBRARIES, {}), (hidden, {})])])
    run = begin(client, connection(client), QUESTION, modules=MODULES, conv=conv["id"])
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
