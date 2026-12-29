import asyncio
import json
import logging
import secrets
from collections import OrderedDict
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import BackgroundTasks, Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import UUID4, ConfigDict, Field, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (  # noqa: F401
    analytics,
    article_drafts,
    articles,
    assistant_artifacts,
    assistant_runtime,
    assistant_speech,
    auth,
    backup_health,
    document_blocks,
    document_paragraphs,
    document_templates,
    document_trash,
    document_versions,
    document_workspace,
    error_reporting,
    imports,
    knowledge,
    ledger,
    links,
    scheduling,
    storage_migrations,
    todos,
    vault,
)
from .actions import Input, invoke, registry
from .appearance import appearance_fields
from .article_images import router as article_images_router
from .assistant_api import router as assistant_router
from .assistant_memory_api import router as assistant_memory_router
from .billing_api import router as billing_router
from .common import Problem, audit, digest, fields
from .config import settings
from .db import transaction
from .embedding_api import router as embedding_router
from .files import router as files_router
from .imports import router as imports_router
from .internal import router as internal_router
from .mcp_server import MCPApplication, manager
from .membership_api import router as membership_router
from .models import Audit, Client, User, WebSession, now
from .profile import profile_fields
from .speech_api import router as speech_router
from .storage_api import router as storage_router
from .system import router as system_router
from .vault_api import router as vault_router
from .web_tools_api import router as web_tools_router


@asynccontextmanager
async def lifespan(app):
    stage = "startup"
    with error_reporting.reporting(settings(), stage=lambda: stage):
        async with runtime(app):
            stage = "serving"
            yield
            stage = "shutdown"


@asynccontextmanager
async def runtime(app):
    from . import billing_runtime
    await asyncio.to_thread(billing_runtime.fence)
    from .metering import fence_reservations
    await asyncio.to_thread(fence_reservations)
    await asyncio.to_thread(assistant_runtime.fence_running)
    async with manager.run():
        scheduler = (
            asyncio.create_task(scheduling.scheduler_loop()) if scheduling.scheduler_enabled() else None
        )
        storage_task = asyncio.create_task(storage_migrations.loop()) if settings().environment not in {"test", "restore"} else None
        speech_cleanup = asyncio.create_task(assistant_speech.cleanup_loop()) if settings().environment not in {"test", "restore"} else None
        backup_task = asyncio.create_task(backup_health.loop()) if settings().environment == "production" else None
        billing_task = asyncio.create_task(billing_runtime.loop()) if settings().environment not in {"test", "restore"} else None
        try:
            yield
        finally:
            if backup_task:
                backup_task.cancel()
                with suppress(asyncio.CancelledError):
                    await backup_task
            if billing_task:
                billing_task.cancel()
                with suppress(asyncio.CancelledError):
                    await billing_task
            if speech_cleanup:
                speech_cleanup.cancel()
                with suppress(asyncio.CancelledError):
                    await speech_cleanup
            await assistant_speech.shutdown()
            if storage_task:
                storage_task.cancel()
                with suppress(asyncio.CancelledError):
                    await storage_task
            await assistant_runtime.shutdown()
            if scheduler:
                scheduler.cancel()
                with suppress(asyncio.CancelledError):
                    await scheduler


app = FastAPI(
    title="TroveDeck",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[
        urlsplit(settings().public_base_url).hostname,
        "localhost",
        "127.0.0.1",
        "testserver",
        "kb-service",
    ],
)


class ResponsePolicy:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def secure_send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                if not scope["path"].startswith("/app/assets/"):
                    headers.append((b"cache-control", b"no-store"))
                headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"same-origin"),
                        (b"x-frame-options", b"DENY"),
                        (b"permissions-policy", b"camera=(), microphone=(self), geolocation=()"),
                        (
                            b"content-security-policy",
                            b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'",
                        ),
                    ]
                )
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, secure_send)


app.add_middleware(ResponsePolicy)
app.include_router(article_images_router)
app.include_router(assistant_router)
app.include_router(assistant_memory_router)
app.include_router(membership_router)
app.include_router(billing_router)
app.include_router(web_tools_router)
app.include_router(speech_router)
app.include_router(vault_router)
app.include_router(storage_router)
app.include_router(embedding_router)


def check_origin(request):
    origin = request.headers.get("origin")
    if origin and origin != settings().public_base_url:
        raise Problem("origin_rejected", "请求来源不受信任", 403)


def actor_for(db, request, write=False):
    if write:
        check_origin(request)
    return auth.session_actor(
        db, request.cookies.get("kc_session"), request.headers.get("x-csrf-token"), write
    )


@app.exception_handler(Problem)
async def problem_handler(request, error):
    request_id = str(uuid4())
    if error.status >= 500:
        report_request_error(request, error, request_id)
    return JSONResponse(
        {
            "error": {"code": error.code, "message": error.message, **error.details},
            "request_id": request_id,
        },
        status_code=error.status,
    )


@app.exception_handler(RequestValidationError)
async def invalid_handler(request, error):
    return JSONResponse(
        {
            "error": {
                "code": "invalid_input",
                "message": "输入字段不正确",
                "fields": [
                    {"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in error.errors()
                ],
            }
        },
        status_code=422,
    )


@app.exception_handler(IntegrityError)
async def conflict_handler(request, error):
    return JSONResponse(
        {"error": {"code": "constraint_conflict", "message": "记录冲突或数据约束不满足，请刷新后核对"}},
        status_code=409,
    )


def report_request_error(request, error, request_id):
    # Use the registered template only. The incoming path and query can contain private data.
    template = getattr(request.scope.get("route"), "path", "")
    error_reporting.capture(error, "service", route=template, request_id=request_id)


@app.exception_handler(Exception)
async def internal_handler(request, error):
    request_id = str(uuid4())
    report_request_error(request, error, request_id)
    logging.getLogger("knowledgecenter").error(
        "request_failed request_id=%s error_type=%s", request_id, type(error).__name__
    )
    return JSONResponse(
        {
            "error": {"code": "internal_error", "message": "服务暂时无法完成请求，请核对后重试"},
            "request_id": request_id,
        },
        status_code=500,
    )


@app.get("/healthz")
def health():
    return {"status": "ok", "version": "0.1.0"}


@app.get("/healthz/backup")
def backup_probe():
    ok = backup_health.healthy()
    return JSONResponse(
        {"status": "ok" if ok else "unavailable"},
        status_code=200 if ok else 503,
    )


@app.get("/readyz")
def ready():
    with transaction() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ready"}


class Login(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=512)


@app.post("/api/v1/auth/login")
def login(request: Request, data: Login):
    check_origin(request)
    with transaction() as db:
        actor, token, csrf = auth.login(db, data.username, data.password, auth.client_ip(request))
    with transaction(vault=True) as db:
        recovery = vault.ensure_initialized(db, actor.user_id)
    response = JSONResponse(
        {"user_id": actor.user_id, "username": data.username, "timezone": actor.timezone, "csrf_token": csrf,
         "vault_recovery_pending": recovery["state"] == "pending"}
    )
    response.set_cookie(
        "kc_session",
        token,
        httponly=True,
        secure=settings().secure_cookies,
        samesite="strict",
        max_age=settings().session_hours * 3600,
        path="/",
    )
    response.set_cookie(
        "kc_csrf",
        csrf,
        httponly=False,
        secure=settings().secure_cookies,
        samesite="strict",
        max_age=settings().session_hours * 3600,
        path="/",
    )
    return response


@app.get("/api/v1/auth/me")
def me(request: Request):
    with transaction() as db:
        actor = actor_for(db, request)
        user = db.get(User, actor.user_id)
        return {
            **profile_fields(user),
            **appearance_fields(user),
            "timezone": user.timezone,
            "admin": user.is_admin,
            **({"backup_alert": not backup_health.healthy()}
               if user.is_admin and settings().environment == "production" else {}),
            "storage_mode": settings().storage_mode,
            "error_reporting": error_reporting.enabled(),
        }


_web_error_attempts = OrderedDict()


async def web_error_body(request: Request):
    if not error_reporting.enabled():
        raise Problem("not_found", "接口不存在", 404)
    check_origin(request)
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise Problem("invalid_input", "需要 JSON 格式", 415)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 1024:
            raise Problem("invalid_input", "请求超出大小限制", 413)
        body.extend(chunk)
    try:
        return error_reporting.WebError.model_validate_json(body)
    except ValidationError:
        raise Problem("invalid_input", "输入字段不正确", 422) from None


@app.post("/api/v1/diagnostics/web-error", status_code=204)
def web_error(
    request: Request,
    data: error_reporting.WebError = Depends(web_error_body),
    idempotency_key: UUID4 = Header(),
):
    with transaction() as db:
        actor = actor_for(db, request, write=True)
    auth.rate_limit(actor.id, maximum=10, seconds=60, buckets=_web_error_attempts)
    error_reporting.web_error(data, actor.id, idempotency_key)


@app.post("/api/v1/auth/logout")
def logout(request: Request):
    with transaction() as db:
        actor_for(db, request, write=True)
        db.delete(db.get(WebSession, digest(request.cookies["kc_session"])))
    response = JSONResponse({"ok": True})
    response.delete_cookie("kc_session")
    response.delete_cookie("kc_csrf")
    return response


class PasswordChange(Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    current_password: str = Field(max_length=512)
    new_password: str = Field(min_length=12, max_length=512)


@app.post("/api/v1/auth/password")
def password_change(request: Request, data: PasswordChange):
    with transaction() as db:
        actor = actor_for(db, request, write=True)
        user = db.get(User, actor.user_id)
        auth.rate_limit("password:" + actor.id)
        try:
            with auth.kdf_lock:
                auth.hasher.verify(user.password_hash, data.current_password)
        except auth.VerificationError:
            raise Problem("password_incorrect", "当前密码不正确", 403) from None
        user.password_hash = auth.hash_password(data.new_password)
        for session in db.scalars(select(WebSession).where(WebSession.user_id == user.id)):
            db.delete(session)
        audit(db, actor, "auth.password_changed", user.id)
    return {"ok": True, "login_required": True}


class ClientCreate(Input):
    name: str = Field(min_length=1, max_length=120)
    scopes: dict[str, list[str]]
    expires_days: int = Field(default=90, ge=1, le=365)


@app.get("/api/v1/clients")
def list_clients(request: Request):
    with transaction() as db:
        actor = actor_for(db, request)
        return {
            "items": [
                fields(x, "id", "name", "scopes", "expires_at", "revoked_at", "created_at")
                for x in db.scalars(
                    select(Client).where(Client.user_id == actor.user_id).order_by(Client.created_at.desc())
                )
            ]
        }


@app.post("/api/v1/clients")
def create_client(request: Request, data: ClientCreate):
    with transaction() as db:
        actor = actor_for(db, request, write=True)
        if set(data.scopes) - auth.PERMISSIONS or any(len(v) > 100 for v in data.scopes.values()):
            raise Problem("invalid_scope", "授权范围不受支持")
        # A client remains bound to its owner even when a resource ID belongs to another user.
        token = "kc_" + secrets.token_urlsafe(32)
        row = Client(
            user_id=actor.user_id,
            name=data.name,
            token_hash=digest(token),
            scopes=data.scopes,
            expires_at=now() + timedelta(days=data.expires_days),
        )
        db.add(row)
        db.flush()
        audit(db, actor, "client.created", row.id)
        return {**fields(row, "id", "name", "scopes", "expires_at"), "token": token}


@app.delete("/api/v1/clients/{client_id}")
def revoke_client(client_id: str, request: Request):
    with transaction() as db:
        actor = actor_for(db, request, write=True)
        client = db.scalar(
            select(Client).where(Client.id == client_id, Client.user_id == actor.user_id).with_for_update()
        )
        if not client:
            raise Problem("not_found", "客户端不存在", 404)
        client.revoked_at = now()
        audit(db, actor, "client.revoked", client.id)
    return {"ok": True}


@app.get("/api/v1/audit")
def audit_log(request: Request, offset: int = 0):
    with transaction() as db:
        actor = actor_for(db, request)
        return {
            "items": [
                fields(x, "id", "actor_id", "action", "object_id", "details", "created_at")
                for x in db.scalars(
                    select(Audit)
                    .where(Audit.owner_id == actor.user_id)
                    .order_by(Audit.created_at.desc())
                    .offset(max(0, min(offset, 100000)))
                    .limit(100)
                )
            ]
        }


@app.get("/api/v1/query/{name}")
def query(name: str, request: Request, params: str = "{}"):
    entry = registry.get(name)
    if not entry or entry.write:
        raise Problem("not_found", "查询不存在", 404)
    try:
        payload = json.loads(params)
    except ValueError:
        raise Problem("invalid_input", "查询参数不是有效 JSON", 422) from None
    with transaction() as db:
        actor = actor_for(db, request)
    with transaction(vault=name.startswith("secrets_"), repeatable_read=name == "finance_statistics") as db:
        return invoke(db, actor, name, payload)


@app.post("/api/v1/query/{name}")
def query_body(name: str, payload: dict, request: Request):
    """Read-only JSON previews keep full salary/configuration data out of URLs."""
    entry = registry.get(name)
    if not entry or entry.write:
        raise Problem("not_found", "查询不存在", 404)
    with transaction() as db:
        actor = actor_for(db, request, write=True)
    with transaction(vault=name.startswith("secrets_"), repeatable_read=name == "finance_statistics") as db:
        return invoke(db, actor, name, payload)


@app.post("/api/v1/commands/{name}")
def command(name: str, payload: dict, request: Request, background_tasks: BackgroundTasks):
    entry = registry.get(name)
    if not entry or not entry.write:
        raise Problem("not_found", "写入操作不存在", 404)
    with transaction() as db:
        actor = actor_for(db, request, write=True)
    with transaction(vault=name.startswith("secrets_")) as db:
        result = invoke(db, actor, name, payload, request.headers.get("idempotency-key"))
    if name == "kb_purge_document":
        background_tasks.add_task(document_trash.process_purge, result["id"])
    elif name == "kb_purge_documents":
        for item in result["items"]:
            background_tasks.add_task(document_trash.process_purge, item["id"])
    return result


# Resource routes are ordinary HTTP adapters over exactly the same actions as MCP.
@app.get("/api/v1/todos")
def todo_collection(
    request: Request, status: str | None = None, view: str = "all", offset: int = 0, limit: int = 50
):
    with transaction() as db:
        return invoke(
            db,
            actor_for(db, request),
            "todo_list_items",
            {"status": status, "view": view, "offset": offset, "limit": limit},
        )


@app.get("/api/v1/todos/{item_id}")
def todo_item(item_id: str, request: Request):
    with transaction() as db:
        return invoke(db, actor_for(db, request), "todo_get_item", {"item_id": item_id})


@app.post("/api/v1/todos")
def todo_create(payload: todos.TodoCreate, request: Request):
    with transaction() as db:
        return invoke(
            db,
            actor_for(db, request, write=True),
            "todo_create_item",
            payload.model_dump(mode="json"),
            request.headers.get("idempotency-key"),
        )


@app.patch("/api/v1/todos/{item_id}")
def todo_edit(item_id: str, payload: dict, request: Request):
    with transaction() as db:
        return invoke(
            db,
            actor_for(db, request, write=True),
            "todo_update_item",
            {**payload, "item_id": item_id},
            request.headers.get("idempotency-key"),
        )


app.include_router(imports_router)
app.include_router(system_router)
app.include_router(files_router)
app.include_router(internal_router)

app.router.add_route("/mcp", MCPApplication(), methods=["GET", "POST", "DELETE"])


@app.get("/")
def root():
    return RedirectResponse("/app/")


if settings().web_root.is_dir():
    if (settings().web_root / "assets").is_dir():
        app.mount("/app/assets", StaticFiles(directory=settings().web_root / "assets"), name="assets")

    @app.get("/app/{path:path}")
    def frontend(path: str):
        if path in {"manifest.webmanifest", "icon.svg"}:
            return FileResponse(settings().web_root / path)
        return FileResponse(settings().web_root / "index.html")
