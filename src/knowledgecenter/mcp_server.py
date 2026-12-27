import json
import logging
from urllib.parse import urlsplit

import anyio
from mcp import types
from mcp.server import Server, ServerRequestContext
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from . import error_reporting
from .actions import invoke, registry
from .auth import token_actor
from .common import Problem
from .config import settings
from .db import transaction


def request_token(context: ServerRequestContext):
    request = context.request
    header = request.headers.get("authorization", "") if request else ""
    return header[7:] if header.lower().startswith("bearer ") else ""


def has_scope(actor, permission):
    """Advertise the tool only if its required grants overlap on at least one space."""
    if permission not in {"kb:structure", "kb:propose"}:
        return bool(actor.allowed(permission))
    grants = ["kb:read", "kb:structure"]
    if permission == "kb:propose":
        grants.append(permission)
    allowed = [set(actor.allowed(key)) for key in grants if "*" not in actor.allowed(key)]
    return not allowed or bool(set.intersection(*allowed))


async def list_tools(context: ServerRequestContext, params: types.PaginatedRequestParams | None):
    token = request_token(context)

    def collect():
        with transaction() as db:
            actor = token_actor(db, token)
            result = []
            for entry in registry.values():
                if not entry.mcp or not has_scope(actor, entry.permission):
                    continue
                schema = entry.schema.model_json_schema()
                if entry.write:
                    schema["properties"]["idempotency_key"] = {
                        "type": "string",
                        "maxLength": 128,
                        "description": "同次写入重试使用同一唯一键",
                    }
                    schema.setdefault("required", []).append("idempotency_key")
                result.append(
                    types.Tool(
                        name=entry.name,
                        description=entry.description or entry.name,
                        input_schema=schema,
                        annotations=types.ToolAnnotations(
                            read_only_hint=not entry.write,
                            destructive_hint=entry.write and entry.name != "kb_propose_paragraphs",
                            idempotent_hint=True,
                            open_world_hint=False,
                        ),
                    )
                )
            return result

    try:
        return types.ListToolsResult(tools=await anyio.to_thread.run_sync(collect))
    except Exception as error:
        error_reporting.capture(error, "mcp", route="tools/list")
        raise


async def call_tool(context: ServerRequestContext, params: types.CallToolRequestParams):
    token = request_token(context)
    name, arguments = params.name, params.arguments or {}

    def execute():
        with transaction() as db:
            actor = token_actor(db, token)
        payload = dict(arguments)
        key = payload.pop("idempotency_key", None)
        with transaction(vault=name.startswith("secrets_")) as db:
            return invoke(db, actor, name, payload, key)

    is_error = False
    try:
        result = await anyio.to_thread.run_sync(execute)
    except Problem as error:
        error_reporting.capture(error, "mcp", route="tools/call")
        is_error = True
        result = {"error": {"code": error.code, "message": error.message, **error.details}}
    except Exception as error:
        error_reporting.capture(error, "mcp", route="tools/call")
        is_error = True
        logging.getLogger("knowledgecenter").error("mcp_action_failed error_type=%s", type(error).__name__)
        result = {"error": {"code": "internal_error", "message": "操作未完成，请查询状态后重试"}}
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
        structured_content=result,
        is_error=is_error,
    )


server = Server("TroveDeck", version="0.1.0", on_list_tools=list_tools, on_call_tool=call_tool)
domain = urlsplit(settings().public_base_url).netloc
manager = StreamableHTTPSessionManager(
    server,
    json_response=True,
    stateless=True,
    security_settings=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[domain, "127.0.0.1:*", "localhost:*", "testserver"],
        allowed_origins=[settings().public_base_url],
    ),
)


class MCPApplication:
    async def __call__(self, scope, receive, send):
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        raw = headers.get(b"authorization", b"").decode("latin1")
        token = raw[7:] if raw.lower().startswith("bearer ") else ""
        try:

            def authenticate():
                with transaction() as db:
                    token_actor(db, token)

            await anyio.to_thread.run_sync(authenticate)
        except Problem as error:
            response = JSONResponse(
                {"error": {"code": error.code, "message": error.message}},
                status_code=error.status,
                headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
            )
            return await response(scope, receive, send)
        await manager.handle_request(scope, receive, send)
