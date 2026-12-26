"""Exercise real TCP and the installed MCP SDK for both supported transports."""

import asyncio
import json
import socket
import subprocess
import sys
import time

import httpx
import pytest

from knowledgecenter import assistant_mcp, assistant_network, assistant_providers
from knowledgecenter.common import Problem


@pytest.fixture(scope="module")
def fixture_url(tmp_path_factory):
    path = tmp_path_factory.mktemp("assistant-http")
    with socket.socket() as listener, (path / "server.log").open("wb") as log:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "tools.dev.assistant_fixture:fixture",
                "--fd",
                str(listener.fileno()),
                "--no-access-log",
            ],
            pass_fds=(listener.fileno(),),
            stdout=log,
            stderr=log,
        )
        url = f"http://127.0.0.1:{port}"
        try:
            for _ in range(100):
                assert proc.poll() is None
                try:
                    if httpx.get(url + "/openapi.json", timeout=0.2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("synthetic server failed to start")
            yield url
        finally:
            proc.terminate()
            proc.wait(timeout=10)


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
async def test_model_socket_lifetime_and_fresh_cookie_jar(fixture_url, monkeypatch, protocol):
    events, lookups, cookies = [], [], []
    send = httpx.AsyncHTTPTransport.handle_async_request
    resolver = socket.getaddrinfo

    async def observe(transport, request):
        async def trace(name, _):
            events.append(name)

        cookies.append(request.headers.get("cookie"))
        request.extensions["trace"] = trace
        response = await send(transport, request)
        response.headers["set-cookie"] = "provider=discard; Path=/"
        return response

    def rotating_dns(host, port, *args, **kwargs):
        if host != "model.example":
            return resolver(host, port, *args, **kwargs)
        lookups.append(host)
        ips = ["127.0.0.1", "127.0.0.2"]
        if len(lookups) == 2:
            ips.reverse()
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", observe)
    monkeypatch.setattr(socket, "getaddrinfo", rotating_dns)
    connection = {
        "id": "model", "version": 1, "protocol": protocol,
        "endpoint": fixture_url.replace("127.0.0.1", "model.example") + "/v1",
        "config": {"allow_private": True, "model": "synthetic", "max_output_tokens": 1000},
    }

    async def ask(**extra):
        a = assistant_providers.ResponseAccumulator(protocol, "model")
        history = [{"role": "user", "content": "连接测试"}]
        async for _ in assistant_providers.stream_model({**connection, **extra}, history, [], "default", a):
            pass
        assert a.message()["content"]

    async with assistant_network.ModelSession() as session:
        await ask(_model_session=session)
        await ask(_model_session=session)
        assert events.count("connection.connect_tcp.started") == 1
        assert len(lookups) == 2 and cookies == [None, None]
        await ask(_model_session=session, version=2)
        assert events.count("connection.connect_tcp.started") == 2
    async with assistant_network.ModelSession() as other:
        await ask(_model_session=other, version=2)
    await ask()
    await ask()
    assert events.count("connection.connect_tcp.started") == 5
    assert len(lookups) == 6 and not any(cookies)


async def test_model_session_rechecks_dns_and_closes_on_rejection(monkeypatch):
    answers = iter([
        ["8.8.8.8", "8.8.4.4"], ["8.8.4.4", "8.8.8.8"],
        ["8.8.4.4"], ["8.8.4.4", "169.254.169.254"],
    ])
    monkeypatch.setattr(
        assistant_network.socket, "getaddrinfo",
        lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in next(answers)],
    )
    closed = []
    close = httpx.AsyncHTTPTransport.aclose

    async def observed(pool):
        closed.append(pool)
        await close(pool)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "aclose", observed)
    with pytest.raises(Problem) as denied:
        async with assistant_network.ModelSession() as session:
            conn = {
                "id": "model", "version": 1, "protocol": "responses", "endpoint": "https://test.invalid",
                "config": {"model": "synthetic"}, "_model_session": session,
            }
            for expected_closures in (0, 0, 1, None):
                async with await assistant_network.client_for(conn):
                    assert len(closed) == expected_closures
    assert denied.value.code == "endpoint_rejected"
    assert len(closed) == 2 and closed[0] is not closed[1]


@pytest.mark.parametrize("tail", ["hang", "disconnect", "extra", "cancel"])
async def test_done_marker_drain_is_bounded_and_never_replays(tail):
    class Stream:
        async def aiter_lines(self):
            for line in ('data: {"ok":true}', "", "data: [DONE]", ""):
                yield line
            if tail == "cancel":
                raise asyncio.CancelledError
            if tail == "disconnect":
                raise httpx.ReadError("fixture closed")
            if tail == "hang":
                await asyncio.Event().wait()
            yield "data: invalid after end"
            yield ""

    if tail == "cancel":
        with pytest.raises(asyncio.CancelledError):
            _ = [value async for value in assistant_providers.sse_json(Stream(), keepalive=True)]
    else:
        async with asyncio.timeout(1):
            assert [value async for value in assistant_providers.sse_json(Stream(), keepalive=True)] == [{"ok": True}]


@pytest.mark.parametrize("protocol", ["streamable_http", "sse"])
def test_external_mcp_sdk_discovery_and_tool_call(fixture_url, protocol):
    c = {
        "id": "00000000-0000-0000-0000-000000000001",
        "name": "Synthetic external",
        "version": 1,
        "endpoint": fixture_url + ("/sse" if protocol == "sse" else "/mcp"),
        "protocol": protocol,
        "config": {"allow_private": True},
        "api_key": "",
    }

    async def verify():
        async with assistant_mcp.session_for(c) as session:
            items = await assistant_mcp.catalog_for(session)
        assert len(items) == 1 and items[0]["name"] == "echo_note"
        c["config"].update(catalog=items, allowed_tools=["echo_note"])
        tool = assistant_mcp.external_tools(c)[0]

        async def progress(data):
            pass

        result = await assistant_mcp.call_external(c, tool, {"text": "synthetic"}, progress)
        assert result["content"][0]["text"] == "外部合成结果：synthetic"
        with pytest.raises(Problem) as mismatch:
            await assistant_mcp.call_external(
                c, {**tool, "schema_hash": "0" * 64}, {"text": "synthetic"}, progress
            )
        assert mismatch.value.code == "mcp_tool_changed"

        async def revoked():
            raise Problem("external_not_dispatched", "revoked", 409)

        with pytest.raises(Problem, match="revoked"):
            await assistant_mcp.call_external({**c, "before_call": revoked}, tool, {"text": "must not send"}, progress)

    asyncio.run(verify())


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
@pytest.mark.parametrize("operation,prompt", [("search", "联网搜索"), ("fetch", "网页抓取")])
def test_web_tools_real_http_all_protocols(fixture_url, protocol, operation, prompt, client, user):
    from test_assistant import begin, connection, post, wait_run
    from test_web_tools import setup

    from knowledgecenter import assistant_config

    public, _ = setup(client, user)
    payload = {"kind": "web", "protocol": "deepseek_tools", "name": "Synthetic web HTTP",
        "endpoint": fixture_url, "api_key": "synthetic-only", "allow_private": True, "enabled": True,
        "expected_version": public["version"]}
    from knowledgecenter.common import Actor
    assistant_config.save_connection(Actor(user, "user:" + user, admin=True),
        assistant_config.ConnectionInput(**payload), public["id"], "web-fixture-" + protocol + operation)
    model = connection(client, protocol=protocol, endpoint=fixture_url + "/v1", allow_private=True)
    run = begin(client, model, prompt=prompt, modules=["web"], use_memory=False)
    pending = wait_run(client, run["id"])
    assert pending["state"] == "awaiting_approval", pending
    call = next(block for block in pending["blocks"] if block["kind"] == "tool")
    assert call["name"] == "web_" + operation
    post(client, "approvals/" + call["id"], {"allow": True, "fingerprint": call["fingerprint"]})
    done = wait_run(client, run["id"])
    assert done["state"] == "completed", done
    assert len(done["sources"]) == 1 and done["sources"][0]["kind"] == "web"
    assert any("[[source:" in block.get("text", "") for block in done["blocks"])
    assert client.get("/api/v1/membership").json()["web"][operation]["confirmed"] == 1


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
def test_capability_suite_over_real_http(fixture_url, protocol, client, user):
    from test_assistant import begin, connection, wait_run
    model = connection(client, protocol=protocol, endpoint=fixture_url + "/v1", allow_private=True,
        supports_images=True, reasoning_options=["default", "low"], default_reasoning="low")
    run = begin(client, model, probe=True, capability_checks=["text", "tools", "images", "reasoning", "structured"])
    result = wait_run(client, run["id"])
    assert result["state"] == "completed", result
    assert all(value["state"] == "passed" for value in result["capability_report"]["checks"].values()), result["capability_report"]
    assert len(result["usage"]) == 6 and all(value["complete"] for value in result["usage"])


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
def test_private_maintenance_prompts_over_real_sse(fixture_url, protocol):
    from knowledgecenter.assistant_context import MEMORY_SYSTEM, SUMMARY_SYSTEM, Summary, parse_json
    c = {"id": "model", "endpoint": fixture_url + "/v1", "protocol": protocol, "api_key": "",
        "config": {"allow_private": True, "model": "synthetic", "max_output_tokens": 1000}}

    async def verify():
        for system, content in [
            (SUMMARY_SYSTEM, json.dumps({"source_ids": ["synthetic-source"], "new_turns": [], "previous": None})),
            (MEMORY_SYSTEM, "请记住：先给结论，再使用清晰的步骤说明。"),
        ]:
            accumulator = assistant_providers.ResponseAccumulator(protocol, "model")
            async for _ in assistant_providers.stream_model({**c, "private_system": system},
                    [{"role": "user", "content": content}], [], "default", accumulator):
                pass
            message = accumulator.message()
            assert not message["tool_calls"]
            result = parse_json(message["content"])
            if system == SUMMARY_SYSTEM:
                assert Summary.model_validate(result).source_ids == ["synthetic-source"]
            else:
                assert result["content"]
            assert assistant_providers.normalize_usage(protocol, accumulator.raw_usage)["input_tokens"] > 0
    asyncio.run(verify())


@pytest.mark.parametrize("protocol", ["responses", "chat_completions", "anthropic"])
@pytest.mark.parametrize("with_image", [False, True])
def test_all_provider_adapters_over_pinned_http(fixture_url, protocol, with_image):
    c = {
        "id": "model",
        "endpoint": fixture_url + "/v1",
        "protocol": protocol,
        "api_key": "",
        "config": {"allow_private": True, "model": "synthetic", "max_output_tokens": 1000},
    }

    async def verify():
        a = assistant_providers.ResponseAccumulator(protocol, "model")
        message = {"role": "user", "content": "连接测试"}
        if with_image:
            message["images"] = [
                {
                    "mime": "image/png",
                    "data": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC",
                }
            ]
        events = [event async for event in assistant_providers.stream_model(c, [message], [], "default", a)]
        assert {kind for kind, _ in events} >= {"text", "reasoning"}
        assert ("1 张图片" if with_image else "合成模型") in a.message()["content"]
        assert assistant_providers.normalize_usage(protocol, a.raw_usage)["input_tokens"] > 0

    asyncio.run(verify())
