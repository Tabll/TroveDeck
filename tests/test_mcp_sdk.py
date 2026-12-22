"""Real HTTP SDK connections verify the v2 migration without using any production token."""

import asyncio
import os
import socket
import subprocess
import sys
import time

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


@pytest.fixture
def mcp_url(user, tmp_path):
    with socket.socket() as listener, (tmp_path / "mcp-server.log").open("wb") as log:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "knowledgecenter.app:app",
                "--fd",
                str(listener.fileno()),
                "--no-access-log",
                "--no-proxy-headers",
            ],
            pass_fds=(listener.fileno(),),
            env=os.environ.copy(),
            stdout=log,
            stderr=log,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(100):
                assert process.poll() is None, "isolated MCP server exited before readiness"
                try:
                    if httpx.get(base + "/healthz", timeout=0.2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("isolated MCP server did not become ready")
            yield base + "/mcp"
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_sdk_scope_isolation_idempotency_errors_and_revocation(client, call, mcp_url, mode):
    lists = [call("todo_create_list", {"name": "Synthetic MCP " + name}).json()["id"] for name in ("A", "B")]
    other = call("todo_create_item", {"list_id": lists[1], "title": "Other scope"}).json()
    grants = [
        {"todo:read": [lists[0]], "todo:write": [lists[0]]},
        {"todo:read": [lists[1]]},
    ]
    access = [
        client.post("/api/v1/clients", json={"name": "Synthetic SDK", "scopes": scope}).json()
        for scope in grants
    ]

    async def connection(index):
        async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + access[index]["token"]}) as http:
            transport = streamable_http_client(mcp_url, http_client=http)
            async with Client(transport, mode=mode, cache=None) as sdk:
                listing = await sdk.list_tools()
                assert listing.cache_scope == "private" and listing.ttl_ms == 0
                names = {tool.name for tool in listing.tools}
                assert "todo_get_item" in names and not any(name.startswith("secrets_") for name in names)
                assert ("todo_create_item" in names) == (index == 0)
                result = await sdk.call_tool("todo_list_lists", {})
                assert not result.is_error
                assert {item["id"] for item in result.structured_content["items"]} == {lists[index]}
                forbidden = await sdk.call_tool("finance_list_books", {})
                assert forbidden.is_error and forbidden.structured_content["error"]["code"] == "forbidden"
                if index == 0:
                    denied = await sdk.call_tool("todo_get_item", {"item_id": other["id"]})
                    assert denied.is_error
                    payload = {
                        "list_id": lists[0],
                        "title": "SDK idempotency",
                        "idempotency_key": "sdk-create",
                    }
                    created = await sdk.call_tool("todo_create_item", payload)
                    replay = await sdk.call_tool("todo_create_item", payload)
                    assert not created.is_error and created.structured_content == replay.structured_content
                    missing_key = await sdk.call_tool(
                        "todo_create_item", {"list_id": lists[0], "title": "Missing key"}
                    )
                    assert missing_key.is_error
                    items = await sdk.call_tool("todo_list_items", {"list_id": lists[0]})
                    assert items.structured_content["total"] == 1

    async def concurrent_clients():
        await asyncio.gather(connection(0), connection(1))

    try:
        asyncio.run(concurrent_clients())
    finally:
        for entry in access:
            assert client.delete("/api/v1/clients/" + entry["id"]).status_code == 200
    for entry in access:
        assert (
            httpx.post(
                mcp_url,
                headers={"Authorization": "Bearer " + entry["token"]},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            ).status_code
            == 401
        )
