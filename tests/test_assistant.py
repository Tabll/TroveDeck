import asyncio
import json
import time
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select

from knowledgecenter import assistant_config as catalog
from knowledgecenter import assistant_network as network
from knowledgecenter import assistant_providers as providers
from knowledgecenter import assistant_runtime as runtime
from knowledgecenter.actions import invoke, registry
from knowledgecenter.assistant_tools import MODULES, TOOL_MODULES, internal_tools
from knowledgecenter.common import Actor, Problem
from knowledgecenter.db import transaction
from knowledgecenter.models import (
    AssistantConnection,
    AssistantToolCall,
    User,
    now,
)


def post(client, path, value, key=None):
    result = client.post(
        "/api/v1/assistant/" + path, json=value, headers={"Idempotency-Key": key or str(uuid4())}
    )
    assert result.status_code == 200, result.text
    return result.json()


def connection(client, **kwargs):
    return post(
        client,
        "connections",
        {
            "name": "Synthetic model",
            "kind": "model",
            "protocol": "chat_completions",
            "endpoint": "https://model.example/v1",
            "model": "synthetic-model",
            "enabled": True,
            "api_key": "synthetic-provider-key",
            **kwargs,
        },
    )


def begin(client, model, prompt="你好", modules=None, key=None, conv=None, **kwargs):
    c = conv or post(client, "conversations", {"id": str(uuid4())})["id"]
    return post(
        client,
        "runs",
        {
            "conversation_id": c,
            "connection_id": model["id"],
            "prompt": prompt,
            "modules": modules or [],
            **kwargs,
        },
        key,
    )


def wait_run(client, id, states=runtime.TERMINAL | {"awaiting_approval"}):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        data = client.get("/api/v1/assistant/runs/" + id).json()
        if data["state"] in states:
            return data
        time.sleep(0.025)
    raise AssertionError(data)


@pytest.fixture(autouse=True)
def stop_assistant_after_test(request):
    yield
    if "client" in request.fixturenames:
        client = request.getfixturevalue("client")
        client.portal.call(runtime.shutdown)
        runtime.stopping = False


def scripted(monkeypatch, steps):
    requests = []

    async def stream(conn, history, tools, effort, accumulator):
        requests.append({"history": history, "tools": tools, "effort": effort})
        step = steps[len(requests) - 1]
        for payload in step:
            for item in accumulator.feed(payload):
                yield item
            await asyncio.sleep(0.001)

    monkeypatch.setattr(providers, "stream_model", stream)
    return requests


def response(text="完成", calls=None, usage=True):
    delta = {"content": text, "reasoning_content": "检查当前资料。"}
    if calls:
        delta["tool_calls"] = [
            {
                "index": i,
                "id": f"call_{i}_{uuid4().hex[:8]}",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
            for i, (name, args) in enumerate(calls)
        ]
    events = [
        {"id": "synthetic-response", "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if calls else "stop"}]},
    ]
    if usage:
        events.append(
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "prompt_tokens_details": {"cached_tokens": 30},
                    "completion_tokens_details": {"reasoning_tokens": 5},
                },
            }
        )
    return events


def test_configuration_secrets_idempotency_and_admin(client, user):
    data = {
        "name": "Model A",
        "kind": "model",
        "protocol": "responses",
        "endpoint": "https://model.example/v1",
        "model": "test",
        "api_key": "synthetic-private-credential",
        "enabled": True,
    }
    key = str(uuid4())
    a = post(client, "connections", data, key)
    b = post(client, "connections", data, key)
    assert a["id"] == b["id"] and "synthetic-private-credential" not in json.dumps(a)
    with transaction(vault=True) as db:
        row = db.get(AssistantConnection, a["id"])
        assert b"synthetic-private-credential" not in row.ciphertext
    assert catalog.get_connection(a["id"])["api_key"] == "synthetic-private-credential"
    public = client.get("/api/v1/assistant/connections").json()["items"][0]
    assert "endpoint" not in public and "config" not in public and "api_key" not in public
    result = client.put(
        "/api/v1/assistant/connections/" + a["id"],
        json={**data, "endpoint": "https://other.example/v1", "api_key": None, "expected_version": 1},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert result.status_code == 422
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert client.get("/api/v1/assistant/connections?admin=true").status_code == 403
    assert client.post("/api/v1/assistant/connections", json=data).status_code == 403
    assert client.get("/api/v1/assistant/connections").status_code == 200


def test_stream_replay_usage_and_request_idempotency(client, user, monkeypatch):
    requests = scripted(monkeypatch, [response("你好，欢迎使用。")])
    model = connection(client)
    conv = post(client, "conversations", {"id": str(uuid4())})["id"]
    key = str(uuid4())
    run = begin(client, model, conv=conv, key=key)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assert done["usage"][0]["input_tokens"] == 100 and done["usage"][0]["cache_read_tokens"] == 30
    assert done["usage"][0]["cache_write_tokens"] is None
    assert done["usage"][0]["reasoning_tokens"] == 5
    replay = client.get(f"/api/v1/assistant/runs/{run['id']}/events").text
    assert "你好，欢迎使用。" in replay and "检查当前资料" in replay and '"kind": "usage"' in replay
    assert client.get(f"/api/v1/assistant/runs/{run['id']}/events?after={done['event_seq']}").text == ""
    assert begin(client, model, conv=conv, key=key)["id"] == run["id"]
    time.sleep(0.08)
    assert len(requests) == 1
    report = client.get("/api/v1/assistant/usage").json()
    assert report["totals"]["input_tokens"]["value"] == 100
    assert report["totals"]["cache_write_tokens"]["unknown_requests"] == 1
    assert client.get("/api/v1/assistant/conversations/" + conv).json()["title"] == "你好"
    assert client.get(f"/api/v1/assistant/runs/{run['id']}/events?after=99999").status_code == 422


@pytest.mark.parametrize("allow", [False, True])
def test_writes_pause_for_bound_approval_and_no_duplicate(client, user, monkeypatch, allow):
    requests = scripted(
        monkeypatch,
        [response(calls=[("todo_create_list", {"name": "Approved synthetic list"})]), response("已处理")],
    )
    run = begin(client, connection(client), modules=["todos"])
    pending = wait_run(client, run["id"])
    assert pending["state"] == "awaiting_approval", pending
    from knowledgecenter.models import TodoList

    with transaction() as db:
        assert (
            db.scalar(
                select(func.count()).select_from(TodoList).where(TodoList.name == "Approved synthetic list")
            )
            == 0
        )
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    bad = client.post(
        "/api/v1/assistant/approvals/" + block["id"], json={"allow": True, "fingerprint": "0" * 64}
    )
    assert bad.status_code == 409
    answer = {"allow": allow, "fingerprint": block["fingerprint"]}
    post(client, "approvals/" + block["id"], answer)
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    post(client, "approvals/" + block["id"], answer)
    time.sleep(0.05)
    with transaction() as db:
        assert db.scalar(
            select(func.count()).select_from(TodoList).where(TodoList.name == "Approved synthetic list")
        ) == int(allow)
    assert len(requests) == 2
    assert any(m["role"] == "tool" for m in requests[1]["history"])


def test_cross_user_read_approval_and_scope_denied(client, user, monkeypatch):
    scripted(monkeypatch, [response(calls=[("todo_create_list", {"name": "Private"})])])
    run = begin(client, connection(client), modules=["todos"])
    pending = wait_run(client, run["id"])
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    from knowledgecenter.cli import create_user

    second = create_user("second", "synthetic-second-password")
    client.cookies.clear()
    login = client.post(
        "/api/v1/auth/login", json={"username": "second", "password": "synthetic-second-password"}
    ).json()
    client.headers["X-CSRF-Token"] = login["csrf_token"]
    assert client.get("/api/v1/assistant/runs/" + run["id"]).status_code == 404
    assert client.get("/api/v1/assistant/conversations/" + run["conversation_id"]).status_code == 404
    assert client.get("/api/v1/assistant/runs/" + run["id"] + "/events").status_code == 404
    assert (
        client.post(
            "/api/v1/assistant/approvals/" + block["id"],
            json={"allow": True, "fingerprint": block["fingerprint"]},
        ).status_code
        == 404
    )
    assert client.get("/api/v1/assistant/usage").json()["items"] == []
    with transaction() as db:
        actor = Actor(second, "assistant:forged", kind="assistant", scopes={"todo:write": ["*"]})
        with pytest.raises(Problem):
            invoke(db, actor, "todo_create_list", {"name": "bypass"}, "k")
    runtime.finish_run(run["id"], "canceled")


def test_tool_outside_selected_module_is_never_executed(client, user, monkeypatch):
    scripted(monkeypatch, [response(calls=[("todo_create_list", {"name": "forbidden"})])])
    run = begin(client, connection(client), modules=["knowledge"])
    done = wait_run(client, run["id"])
    assert done["state"] == "failed" and "未授权" in done["error"]


def test_restart_expires_approval(client, user, monkeypatch):
    scripted(monkeypatch, [response(calls=[("todo_create_list", {"name": "No replay"})])])
    run = begin(client, connection(client), modules=["todos"])
    pending = wait_run(client, run["id"])
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    runtime.fence_running()
    assert post_stop(client, run["id"])["state"] == "interrupted"
    assert (
        client.post(
            "/api/v1/assistant/approvals/" + block["id"],
            json={"allow": True, "fingerprint": block["fingerprint"]},
        ).status_code
        == 409
    )


def post_stop(client, run_id):
    return post(client, "runs/" + run_id + "/stop", {})


def test_expired_approval_returns_denied_tool_result(client, user, monkeypatch):
    scripted(
        monkeypatch, [response(calls=[("todo_create_list", {"name": "Expired"})]), response("授权已过期")]
    )
    run = begin(client, connection(client), modules=["todos"])
    pending = wait_run(client, run["id"])
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    with transaction() as db:
        db.get(AssistantToolCall, block["id"]).approval_expires_at = now() - timedelta(seconds=1)
    post(client, "approvals/" + block["id"], {"allow": True, "fingerprint": block["fingerprint"]})
    done = wait_run(client, run["id"])
    assert done["state"] == "completed"
    assert next(b for b in done["blocks"] if b["kind"] == "tool")["state"] == "expired"


def test_incomplete_output_is_recorded_and_never_calls_tools(client, user, monkeypatch):
    scripted(monkeypatch, [response(calls=[("todo_create_list", {"name": "Not complete"})])[:1]])
    run = begin(client, connection(client), modules=["todos"])
    done = wait_run(client, run["id"])
    assert done["state"] == "failed" and not done["usage"][0]["complete"]
    assert done["usage"][0]["input_tokens"] is None
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(AssistantToolCall)) == 0


def test_tool_policy_has_no_secret_plaintext_or_execution_claim():
    assert set(TOOL_MODULES) <= set(registry)
    tools = internal_tools(MODULES)
    assert all(t["approval"] == (registry[t["name"]].write and not t["name"].startswith("assistant_propose_")) for t in tools)
    assert "todo_claim_item" not in {t["name"] for t in tools}
    assert all(
        t["name"] in {"secrets_find_entries", "secrets_get_metadata"}
        for t in tools
        if t["name"].startswith("secrets_")
    )


@pytest.mark.parametrize(
    "protocol,raw,expected",
    [
        (
            "anthropic",
            {
                "input_tokens": 10,
                "output_tokens": 5,
                "cache_read_input_tokens": 100,
                "cache_creation_input_tokens": 20,
                "cache_creation": {"ephemeral_5m_input_tokens": 20},
            },
            (130, 5, 100, 20, 135),
        ),
        (
            "responses",
            {
                "input_tokens": 100,
                "output_tokens": 15,
                "input_tokens_details": {"cached_tokens": 40},
                "output_tokens_details": {"reasoning_tokens": 3},
            },
            (100, 15, 40, None, 115),
        ),
        (
            "chat_completions",
            {
                "prompt_tokens": 80,
                "completion_tokens": 10,
                "prompt_cache_hit_tokens": 60,
                "prompt_cache_miss_tokens": 20,
            },
            (80, 10, 60, None, 90),
        ),
    ],
)
def test_usage_protocol_accounting(protocol, raw, expected):
    out = providers.normalize_usage(protocol, raw)
    assert (
        tuple(
            out[k]
            for k in (
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
                "total_tokens",
            )
        )
        == expected
    )
    assert out["raw_usage"] == raw
    assert providers.normalize_usage(protocol, {})["total_tokens"] is None


def test_responses_and_anthropic_fragmented_tools_and_native_replay():
    a = providers.ResponseAccumulator("responses", "connection", model="test")
    values = [
        {
            "type": "response.output_item.added",
            "output_index": 1,
            "item": {"type": "function_call", "call_id": "call1", "name": "todo_summary", "arguments": ""},
        },
        {"type": "response.function_call_arguments.delta", "output_index": 1, "delta": "{"},
        {"type": "response.function_call_arguments.delta", "output_index": 1, "delta": "}"},
        {
            "type": "response.completed",
            "response": {
                "id": "r1",
                "output": [
                    {"type": "reasoning", "id": "rs", "encrypted_content": "synthetic-signature"},
                    {"type": "function_call", "call_id": "call1", "name": "todo_summary", "arguments": "{}"},
                ],
                "usage": {"input_tokens": 5, "output_tokens": 2},
            },
        },
    ]
    for value in values:
        a.feed(value)
    msg = a.message()
    assert msg["tool_calls"][0]["index"] == 1 and msg["tool_calls"][0]["arguments"] == "{}"
    c = {"id": "connection", "protocol": "responses", "config": {"model": "test", "max_output_tokens": 4096}}
    assert (
        providers.request_body(c, [msg], [], "low")["input"][0]["encrypted_content"] == "synthetic-signature"
    )
    a = providers.ResponseAccumulator("anthropic", "connection")
    values = [
        {
            "type": "message_start",
            "message": {
                "id": "m1",
                "usage": {
                    "input_tokens": 8,
                    "output_tokens": 1,
                    "cache_read_input_tokens": 0,
                    "cache_creation_input_tokens": 0,
                },
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "检查"}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "signature_delta", "signature": "synthetic-signature"},
        },
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "id": "t1", "name": "todo_summary", "input": {}},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "input_json_delta", "partial_json": "{}"},
        },
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 7}},
        {"type": "message_stop"},
    ]
    for value in values:
        a.feed(value)
    msg = a.message()
    assert msg["native"]["items"][0]["signature"] == "synthetic-signature"
    assert a.raw_usage["output_tokens"] == 7 and msg["tool_calls"][0]["index"] == 1


@pytest.mark.asyncio
async def test_real_http_adapter_sse_framing_and_no_hidden_retries(monkeypatch):
    calls = []

    async def handler(request):
        calls.append(request)
        assert request.url.path == "/v1/chat/completions"
        body = (
            ": ping\n\n" + "".join("data: " + json.dumps(e) + "\n\n" for e in response()) + "data: [DONE]\n\n"
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    async def client_for(connection):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(providers, "client_for", client_for)
    c = {
        "id": "c",
        "protocol": "chat_completions",
        "endpoint": "https://model.example/v1",
        "api_key": "synthetic-key",
        "config": {"model": "test", "max_output_tokens": 1000},
    }
    a = providers.ResponseAccumulator(c["protocol"], c["id"])
    output = [
        event
        async for event in providers.stream_model(c, [{"role": "user", "content": "test"}], [], "default", a)
    ]
    assert len(calls) == 1 and a.message()["content"] == "完成" and output


@pytest.mark.asyncio
async def test_network_blocks_rebinding_metadata_redirect_and_public_http(monkeypatch):
    import socket

    def dns(*args):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80))]

    monkeypatch.setattr(network.socket, "getaddrinfo", dns)
    with pytest.raises(Problem):
        await network.resolve_endpoint("http://metadata.local", True)
    monkeypatch.setattr(
        network.socket,
        "getaddrinfo",
        lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 80))],
    )
    with pytest.raises(Problem):
        await network.resolve_endpoint("https://private.example", False)
    assert await network.resolve_endpoint("http://private.example", True) == "192.168.1.10"
    t = network.pinned_transport(httpx, "https://safe.example/v1", "8.8.8.8")
    with pytest.raises(Problem):
        await t.handle_async_request(httpx.Request("GET", "https://other.example"))
    await t.aclose()


def test_closed_context_does_not_send_orphan_tool_messages():
    history = [
        {"role": "user", "content": "do things"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "a"}, {"id": "b"}]},
        {"role": "tool", "tool_call_id": "a", "content": "known effect"},
    ]
    clean = runtime.closed_context(history)
    assert all(m["role"] != "tool" for m in clean) and "known effect" in clean[-1]["content"]


def test_changed_model_config_blocks_pending_approval(client, user, monkeypatch):
    scripted(monkeypatch, [response(calls=[("todo_create_list", {"name": "blocked"})])])
    model = connection(client)
    run = begin(client, model, modules=["todos"])
    pending = wait_run(client, run["id"])
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    with transaction(vault=True) as db:
        db.get(AssistantConnection, model["id"]).version += 1
    result = client.post(
        "/api/v1/assistant/approvals/" + block["id"],
        json={"allow": True, "fingerprint": block["fingerprint"]},
    )
    assert result.status_code == 409 and result.json()["error"]["code"] == "connection_changed"
    assert post_stop(client, run["id"])["state"] == "canceled"


def test_external_read_tool_also_requires_approval_and_unknown_stops(client, user, monkeypatch):
    from knowledgecenter import assistant_mcp
    from knowledgecenter.assistant_tools import fingerprint

    ext = post(
        client,
        "connections",
        {
            "name": "External",
            "kind": "mcp",
            "protocol": "streamable_http",
            "endpoint": "https://external.example/mcp",
            "enabled": True,
        },
    )
    tool = {
        "name": "read_note",
        "description": "Read synthetic note",
        "schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    }
    tool["schema_hash"] = fingerprint(tool)
    with transaction(vault=True) as db:
        row = db.get(AssistantConnection, ext["id"])
        row.config = {**row.config, "catalog": [tool], "allowed_tools": ["read_note"]}
    alias = assistant_mcp.external_tools(catalog.get_connection(ext["id"], owner_id=user))[0]["name"]
    requests = scripted(monkeypatch, [response(calls=[(alias, {"text": "synthetic"})])])
    sent = []

    async def broken(connection, tool, arguments, progress):
        sent.append(arguments)
        raise TimeoutError("synthetic unknown")

    monkeypatch.setattr(assistant_mcp, "call_external", broken)
    run = begin(client, connection(client), external_ids=[ext["id"]])
    pending = wait_run(client, run["id"])
    assert pending["state"] == "awaiting_approval" and not sent
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    post(client, "approvals/" + block["id"], {"allow": True, "fingerprint": block["fingerprint"]})
    done = wait_run(client, run["id"])
    assert done["state"] == "failed" and len(sent) == 1 and len(requests) == 1
    assert next(b for b in done["blocks"] if b["kind"] == "tool")["state"] == "unknown"
    # Streaming/reopening must never replay an external side effect.
    client.get("/api/v1/assistant/runs/" + run["id"] + "/events")
    assert len(sent) == 1


def test_current_resource_version_is_rechecked_after_approval(client, user, monkeypatch):
    from knowledgecenter.models import TodoList

    with transaction() as db:
        listing = db.scalar(select(TodoList).where(TodoList.owner_id == user))
        actor = Actor(user, "user:" + user)
        todo = invoke(
            db, actor, "todo_create_item", {"list_id": listing.id, "title": "Original"}, str(uuid4())
        )
    scripted(
        monkeypatch,
        [
            response(
                calls=[
                    (
                        "todo_set_status",
                        {
                            "item_id": todo["id"],
                            "expected_version": 1,
                            "status": "done",
                            "result": "synthetic result",
                        },
                    )
                ]
            ),
            response("记录已变化，未修改"),
        ],
    )
    run = begin(client, connection(client), modules=["todos"])
    pending = wait_run(client, run["id"])
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    with transaction() as db:
        from knowledgecenter.models import Todo

        row = db.get(Todo, todo["id"])
        row.title = "Updated by user"
        row.version += 1
    post(client, "approvals/" + block["id"], {"allow": True, "fingerprint": block["fingerprint"]})
    done = wait_run(client, run["id"])
    assert next(b for b in done["blocks"] if b["kind"] == "tool")["state"] == "failed"
    with transaction() as db:
        assert db.get(Todo, todo["id"]).status == "todo"


def test_assistant_credentials_survive_vault_rotation(client, user, tmp_path):
    from knowledgecenter.vault_ops import rotate_vault_key

    model = connection(client)
    with transaction(vault=True) as db:
        before = db.get(AssistantConnection, model["id"]).key_id
        rotate_vault_key(db, user, tmp_path / "recovery.json")
    with transaction(vault=True) as db:
        assert db.get(AssistantConnection, model["id"]).key_id != before
    assert catalog.get_connection(model["id"])["api_key"] == "synthetic-provider-key"


def test_probe_is_admin_only_and_csrf_required(client, user, monkeypatch):
    scripted(monkeypatch, [response()])
    model = connection(client, enabled=False)
    conv = post(client, "conversations", {"id": str(uuid4())})
    payload = {
        "conversation_id": conv["id"],
        "connection_id": model["id"],
        "prompt": "probe",
        "probe": True,
        "modules": [],
    }
    old = client.headers.pop("X-CSRF-Token")
    assert client.post("/api/v1/assistant/runs", json=payload).status_code == 403
    client.headers["X-CSRF-Token"] = old
    with transaction() as db:
        db.get(User, user).is_admin = False
    assert (
        client.post(
            "/api/v1/assistant/runs", json=payload, headers={"Idempotency-Key": str(uuid4())}
        ).status_code
        == 403
    )


def test_mcp_external_schema_never_fetches_remote_refs():
    from knowledgecenter.assistant_mcp import validate_external

    with pytest.raises(Problem):
        validate_external({"schema": {"$ref": "http://169.254.169.254/metadata"}}, {})
    with pytest.raises(Problem):
        validate_external(
            {"schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
            {"text": 99},
        )


def test_concurrent_requests_and_approval_have_one_effect(client, user, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from knowledgecenter.models import TodoList

    requests = scripted(
        monkeypatch,
        [response(calls=[("todo_create_list", {"name": "Concurrent assistant"})]), response("done")],
    )
    model = connection(client)
    conv = post(client, "conversations", {"id": str(uuid4())})
    payload = {
        "conversation_id": conv["id"],
        "connection_id": model["id"],
        "prompt": "Concurrent",
        "modules": ["todos"],
    }
    key = str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: post(client, "runs", payload, key), range(2)))
    assert results[0]["id"] == results[1]["id"]
    pending = wait_run(client, results[0]["id"])
    block = next(b for b in pending["blocks"] if b["kind"] == "tool")
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(
            pool.map(
                lambda _: post(
                    client, "approvals/" + block["id"], {"allow": True, "fingerprint": block["fingerprint"]}
                ),
                range(2),
            )
        )
    assert wait_run(client, pending["id"])["state"] == "completed"
    with transaction() as db:
        assert (
            db.scalar(
                select(func.count()).select_from(TodoList).where(TodoList.name == "Concurrent assistant")
            )
            == 1
        )
    assert len(requests) == 2


def test_session_revocation_cancels_stream_before_tool_execution(client, user, monkeypatch):
    async def stream(conn, history, tools, effort, accumulator):
        for event in accumulator.feed(
            {"choices": [{"index": 0, "delta": {"reasoning_content": "Waiting"}, "finish_reason": None}]}
        ):
            yield event
        await asyncio.sleep(0.2)
        for value in response(calls=[("todo_create_list", {"name": "Must not run"})]):
            for event in accumulator.feed(value):
                yield event

    monkeypatch.setattr(providers, "stream_model", stream)
    run = begin(client, connection(client), modules=["todos"])
    assert client.post("/api/v1/auth/logout").status_code == 200
    time.sleep(0.3)
    login = client.post(
        "/api/v1/auth/login", json={"username": "owner", "password": "synthetic-login-password"}
    ).json()
    client.headers["X-CSRF-Token"] = login["csrf_token"]
    done = wait_run(client, run["id"])
    assert done["state"] == "failed" and "登录会话已过期" in done["error"]
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(AssistantToolCall)) == 0
