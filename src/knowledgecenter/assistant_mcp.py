"""Remote MCP with explicit catalog pinning and per-call human approval upstream."""

import asyncio
from contextlib import asynccontextmanager

import httpx2
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import PaginatedRequestParams
from referencing import Registry

from .assistant_config import check_access, get_connection, public_connection
from .assistant_network import client_for
from .assistant_tools import bounded_result, fingerprint
from .common import Problem, audit
from .db import transaction
from .models import AssistantConnection, now


@asynccontextmanager
async def session_for(connection):
    client = await client_for(connection, library=httpx2)
    if connection.get("api_key"):
        client.headers["Authorization"] = "Bearer " + connection["api_key"]
    try:
        async with client:
            if connection["protocol"] == "sse":

                @asynccontextmanager
                async def factory(**kwargs):
                    # The factory owns no additional network identity; the surrounding client pins it.
                    yield client

                transport = sse_client(
                    connection["endpoint"], httpx_client_factory=factory, timeout=10, sse_read_timeout=60
                )
            else:
                transport = streamable_http_client(
                    connection["endpoint"], http_client=client, max_sse_event_size=1024 * 1024
                )
            async with transport as streams:
                async with ClientSession(streams[0], streams[1], read_timeout_seconds=45) as session:
                    await session.initialize()
                    yield session

    except ExceptionGroup as error:
        # MCP task groups wrap body exceptions. Preserve a sole validation
        # Problem so callers can distinguish "not called" from unknown effects.
        leaf = error
        while isinstance(leaf, ExceptionGroup) and len(leaf.exceptions) == 1:
            leaf = leaf.exceptions[0]
        if isinstance(leaf, Problem):
            raise leaf from None
        raise


async def catalog_for(session):
    items, cursor = [], None
    for _ in range(8):
        result = await session.list_tools(params=PaginatedRequestParams(cursor=cursor) if cursor else None)
        for tool in result.tools:
            value = tool.model_dump(mode="json", by_alias=True, exclude_none=True)
            schema = value.get("inputSchema", {})
            if len(str(schema)) > 20000 or len(tool.name) > 150 or not tool.name:
                continue
            try:
                Draft202012Validator.check_schema(schema)
            except Exception:
                raise Problem("mcp_schema_invalid", "外部工具 schema 无效，未保存工具", 502) from None
            item = {
                "name": tool.name,
                "description": (tool.description or "外部 MCP 工具")[:2000],
                "schema": schema,
            }
            item["schema_hash"] = fingerprint(item)
            items.append(item)
            if len(items) > 128:
                raise Problem("mcp_tool_limit", "外部服务工具过多，请使用较小的服务范围", 422)
        cursor = result.next_cursor
        if not cursor:
            break
    else:
        raise Problem("mcp_tool_limit", "工具分页超过限制", 422)
    if len({t["name"] for t in items}) != len(items):
        raise Problem("mcp_catalog_invalid", "外部服务返回重复工具名称", 502)
    return items


async def discover(actor, connection_id, version):
    actor.human()
    connection = get_connection(connection_id, version=version, allow_disabled=True, actor=actor, manage=True)
    if connection["kind"] != "mcp":
        raise Problem("invalid_connection", "请选择外部 MCP 连接", 422)
    try:
        async with asyncio.timeout(60), session_for(connection) as session:
            catalog = await catalog_for(session)
    except Problem:
        raise
    except Exception:
        raise Problem("mcp_unavailable", "MCP 工具发现失败，请检查地址、协议和认证", 502) from None
    with transaction(vault=True) as db:
        row = db.get(AssistantConnection, connection_id, with_for_update=True)
        check_access(row, actor=actor, manage=True)
        if row.version != version:
            raise Problem("connection_changed", "连接配置已变化，请重新发现工具", 409)
        previous = {t["name"]: t["schema_hash"] for t in row.config.get("catalog", [])}
        allowed = [
            t["name"]
            for t in catalog
            if t["name"] in row.config.get("allowed_tools", [])
            and previous.get(t["name"]) == t["schema_hash"]
        ]
        row.config = {**row.config, "catalog": catalog, "allowed_tools": allowed}
        row.version += 1
        row.updated_at = now()
        audit(db, actor, "assistant.mcp_discovered", row.id, tool_count=len(catalog), version=row.version)
        return public_connection(row, admin=True)


def external_tools(connection):
    return [
        {
            **t,
            "name": "ext_" + connection["id"].replace("-", "")[:12] + "_" + fingerprint(t["name"])[:16],
            "original_name": t["name"],
            "label": connection["name"] + " / " + t["name"],
            "source": connection["id"],
            "connection_version": connection["version"],
            "approval": True,
        }
        for t in connection["config"].get("catalog", [])
        if t["name"] in connection["config"].get("allowed_tools", [])
    ]


def validate_external(tool, arguments):
    try:
        validator = Draft202012Validator(tool["schema"], registry=Registry())
        validator.validate(arguments)
    except Exception:
        raise Problem(
            "mcp_arguments_invalid", "外部工具参数不符合已授权定义，未调用；不解析远程 schema 引用", 422
        ) from None


async def call_external(connection, tool, arguments, progress):
    validate_external(tool, arguments)
    async with asyncio.timeout(90), session_for(connection) as session:
        catalog = await catalog_for(session)
        current = next((t for t in catalog if t["name"] == tool["original_name"]), None)
        if not current or current["schema_hash"] != tool["schema_hash"]:
            raise Problem(
                "mcp_tool_changed", "外部工具定义已变化，本次未调用；请管理员重新发现并授权工具", 409
            )

        async def on_progress(value, total=None, message=None):
            await progress({"progress": value, "total": total, "message": (message or "")[:500]})

        if connection.get("before_call"):
            await connection["before_call"]()
        result = await session.call_tool(
            tool["original_name"], arguments, progress_callback=on_progress, read_timeout_seconds=60
        )
        value = result.model_dump(mode="json", by_alias=True, exclude_none=True)
        # Never fetch resource links or execute requests nested in the result.
        content = [
            {"type": "text", "text": block.get("text", "")[:24000]}
            for block in value.get("content", [])
            if block.get("type") == "text"
        ]
        return bounded_result(
            {
                "content": content,
                "structuredContent": value.get("structuredContent"),
                "isError": value.get("isError", False),
            }
        )
