"""Shared model/MCP catalog; ciphertext and administration remain in the vault role."""

import json
import secrets
from typing import Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import Field, model_validator
from sqlalchemy import or_, select

from .actions import Input
from .assistant_network import validate_endpoint
from .common import Problem, audit, expected, fields, idempotent
from .db import transaction
from .models import AssistantConnection, Vault, now, uid
from .vault import aad, get_vault, unlock

PROTOCOLS = {"responses", "chat_completions", "anthropic"}
EFFORTS = {"default", "none", "minimal", "low", "medium", "high", "xhigh", "max"}


class ConnectionInput(Input):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["model", "mcp", "web", "speech"]
    protocol: Literal["responses", "chat_completions", "anthropic", "streamable_http", "sse", "deepseek_tools", "deepseek_asr"]
    endpoint: str = Field(min_length=1, max_length=2000)
    api_key: str | None = Field(default=None, max_length=8192, repr=False)
    enabled: bool = False
    visibility: Literal["private", "shared"] = "private"
    confirm_shared: bool = False
    allow_private: bool = False
    model: str = Field(default="", max_length=200)
    supports_images: bool = False
    image_token_policy: Literal["auto", "fixed", "bytes", "tiles", "patches"] = "auto"
    image_token_budget: int = Field(default=8192, ge=256, le=262144)
    image_base_tokens: int = Field(default=85, ge=0, le=10000)
    image_tile_tokens: int = Field(default=170, ge=1, le=10000)
    image_patch_budget: int = Field(default=2500, ge=256, le=16384)
    image_multiplier: float = Field(default=1.2, ge=1, le=10)
    reasoning_options: list[str] = Field(default_factory=lambda: ["default"], min_length=1, max_length=8)
    default_reasoning: str = "default"
    max_output_tokens: int = Field(default=4096, ge=256, le=32768)
    context_window: int | None = Field(default=None, ge=4096, le=2000000)
    max_input_tokens: int | None = Field(default=None, ge=1024, le=2000000)
    auto_compact: bool = True
    compact_threshold: int = Field(default=75, ge=50, le=90)
    summary_tokens: int = Field(default=2048, ge=256, le=4096)
    keep_turns: int = Field(default=6, ge=1, le=12)
    thinking_mode: Literal["adaptive", "budget"] = "adaptive"
    thinking_budget: int = Field(default=2048, ge=1024, le=24576)
    chat_token_parameter: Literal["max_tokens", "max_completion_tokens"] = "max_completion_tokens"
    allowed_tools: list[str] = Field(default_factory=list, max_length=64)
    search_enabled: bool = True
    fetch_enabled: bool = True
    daily_search_limit: int = Field(default=1000, ge=0, le=10000000)
    daily_fetch_limit: int = Field(default=1000, ge=0, le=10000000)
    web_max_calls_per_run: int = Field(default=8, ge=1, le=20)
    asr_max_seconds: int = Field(default=120, ge=1, le=120)
    asr_daily_seconds: int = Field(default=3600, ge=0, le=100000000)
    asr_max_concurrent: int = Field(default=2, ge=1, le=4)
    expected_version: int | None = None

    @model_validator(mode="after")
    def compatible(self):
        if self.context_window and self.context_window <= self.max_output_tokens + 1024:
            raise ValueError("上下文窗口必须为输入、输出和安全余量保留空间")
        if self.context_window and self.max_input_tokens and self.max_input_tokens > self.context_window - self.max_output_tokens:
            raise ValueError("输入上限不能超过窗口减去输出预留")
        self.endpoint = validate_endpoint(self.endpoint, self.allow_private)
        if (self.kind == "model") != (self.protocol in PROTOCOLS):
            raise ValueError("协议与连接类型不匹配")
        if (self.kind == "web") != (self.protocol == "deepseek_tools"):
            raise ValueError("联网连接必须使用 DeepSeek Search/Fetch 协议")
        if (self.kind == "speech") != (self.protocol == "deepseek_asr"):
            raise ValueError("语音连接必须使用 DeepSeek ASR 协议")
        if self.kind == "model" and not self.model:
            raise ValueError("请填写模型 ID")
        if set(self.reasoning_options) - EFFORTS or self.default_reasoning not in self.reasoning_options:
            raise ValueError("默认思考级别必须在允许选项内")
        if (
            self.protocol == "anthropic"
            and self.thinking_mode == "budget"
            and self.thinking_budget >= self.max_output_tokens
        ):
            raise ValueError("思考预算需小于输出上限")
        if self.api_key is not None and any(ord(c) < 32 for c in self.api_key):
            raise ValueError("密钥不能包含换行或控制字符")
        if len(set(self.allowed_tools)) != len(self.allowed_tools):
            raise ValueError("工具不能重复")
        return self


def admin_only(actor):
    actor.human()
    if not actor.admin:
        raise Problem("admin_required", "仅管理员可以管理模型和外部连接", 403)


def public_connection(row, *, admin=False):
    result = fields(row, "id", "name", "kind", "protocol", "enabled", "version", "updated_at", "visibility")
    config = row.config
    if row.kind == "model":
        result.update(
            {
                k: config.get(k)
                for k in (
                    "model",
                    "reasoning_options",
                    "default_reasoning",
                    "max_output_tokens",
                    "supports_images",
                    "context_window",
                    "max_input_tokens",
                    "auto_compact",
                    "image_token_policy",
                    "image_token_budget",
                )
            }
        )
        result["supports_images"] = bool(config.get("supports_images", False))
    elif row.kind == "web":
        result.update(search_enabled=config.get("search_enabled", True), fetch_enabled=config.get("fetch_enabled", True))
    elif row.kind == "speech":
        result["asr_max_seconds"] = config.get("asr_max_seconds", 120)
    else:
        result["tools"] = [
            {"name": t["name"], "description": t.get("description", "")}
            for t in config.get("catalog", [])
            if t["name"] in config.get("allowed_tools", [])
        ]
    if admin:
        result.update(
            endpoint=row.endpoint, config=config, key_configured=config.get("key_configured", False)
        )
    return result


def list_connections(actor, *, admin=False, personal=False):
    if admin:
        admin_only(actor)
    allowed = None
    if not admin:
        from .membership import active_account, entitlement
        with transaction() as public_db:
            allowed = entitlement(public_db, active_account(public_db, actor.user_id))["limits"]["allowed_models"]
    with transaction(vault=True) as db:
        query = select(AssistantConnection).order_by(AssistantConnection.name, AssistantConnection.id)
        if personal:
            query = query.where(AssistantConnection.kind == "mcp", AssistantConnection.owner_id == actor.user_id)
        elif admin:
            query = query.where(or_(AssistantConnection.kind == "model", AssistantConnection.visibility == "shared", AssistantConnection.owner_id == actor.user_id))
        else:
            query = query.where(AssistantConnection.enabled.is_(True))
            query = query.where(or_(AssistantConnection.kind == "model", AssistantConnection.visibility == "shared", AssistantConnection.owner_id == actor.user_id))
        return {"items": [public_connection(row, admin=admin or personal) for row in db.scalars(query)
            if admin or allowed is None or row.kind != "model" or row.id in allowed]}


def decrypt_connection(row, db):
    vault = db.get(Vault, row.vault_id)
    if not vault:
        raise Problem("assistant_key_unavailable", "模型配置的恢复密钥不可用", 503)
    try:
        raw = AESGCM(unlock(db, vault, row.key_id)).decrypt(
            row.nonce, row.ciphertext, aad("assistant", row.id, row.vault_id, row.key_id)
        )
        return json.loads(raw)
    except InvalidTag, ValueError:
        raise Problem("assistant_key_unavailable", "模型配置解密失败，请管理员检查恢复状态", 503) from None


def check_access(row, *, owner_id=None, actor=None, manage=False):
    owner_id = actor.user_id if actor else owner_id
    if row.kind in {"model", "web", "speech"}:
        if manage:
            admin_only(actor)
        return
    if row.owner_id == owner_id or (row.visibility == "shared" and (not manage or (actor and actor.admin))):
        return
    raise Problem("connection_forbidden", "外部连接不存在或不属于此账户", 404)


def get_connection(connection_id, *, version=None, allow_disabled=False, owner_id=None, actor=None, manage=False):
    with transaction(vault=True) as db:
        row = db.get(AssistantConnection, connection_id)
        if not row:
            raise Problem("model_unavailable", "模型或外部连接已停用，请重新选择", 409)
        check_access(row, owner_id=owner_id, actor=actor, manage=manage)
        if not row.enabled and not allow_disabled:
            raise Problem("model_unavailable", "模型或外部连接已停用，请重新选择", 409)
        if version is not None and version != row.version:
            raise Problem("connection_changed", "管理员已更新连接配置，请重新开始对话请求", 409)
        return {**public_connection(row, admin=True), **decrypt_connection(row, db)}


def save_connection(actor, data, connection_id=None, key=None):
    actor.human()
    if actor.kind != "human":
        raise Problem("human_required", "请由本人管理连接", 403)
    if data.kind in {"model", "web", "speech"} or data.visibility == "shared" or data.allow_private:
        admin_only(actor)
    with transaction(vault=True) as db:

        def execute():
            if data.kind in {"web", "speech"}:
                from sqlalchemy import text
                db.execute(text("SELECT pg_advisory_xact_lock(84170626)"))
                other = db.scalar(select(AssistantConnection.id).where(AssistantConnection.kind == data.kind))
                if other and other != connection_id:
                    raise Problem(data.kind + "_connection_exists", "系统已有此类连接，请编辑现有配置", 409)
            row = db.get(AssistantConnection, connection_id, with_for_update=True) if connection_id else None
            if connection_id and not row:
                raise Problem("not_found", "连接不存在", 404)
            if row:
                check_access(row, actor=actor, manage=True)
                expected(row, data.expected_version)
                if row.kind != data.kind:
                    raise Problem("invalid_input", "不能更换连接类型", 422)
                credentials = decrypt_connection(row, db)
                # Changing an origin never forwards a previous secret to the new destination.
                if row.endpoint != data.endpoint and data.api_key is None and credentials.get("api_key"):
                    raise Problem(
                        "key_required_for_endpoint", "更换地址时请重新填写密钥（无密钥服务请明确留空）", 422
                    )
                vault = db.get(Vault, row.vault_id)
            else:
                vault = get_vault(db, actor, lock=True)
                row = AssistantConnection(id=uid(), vault_id=vault.id, owner_id=actor.user_id, version=0)
                credentials = {"api_key": ""}
            visibility = "shared" if data.kind in {"model", "web", "speech"} else data.visibility
            if data.kind == "mcp" and visibility == "shared" and not data.confirm_shared:
                raise Problem("sharing_confirmation", "请确认此连接的外部账户和工具可供全体用户使用", 422)
            if data.api_key is not None:
                credentials["api_key"] = data.api_key
            changed_endpoint = row.endpoint != data.endpoint or row.protocol != data.protocol
            catalog = [] if changed_endpoint else (row.config or {}).get("catalog", [])
            if set(data.allowed_tools) - {item["name"] for item in catalog}:
                raise Problem("tools_not_discovered", "请先发现工具，再选择允许使用的工具", 422)
            row.kind, row.name, row.protocol = data.kind, data.name, data.protocol
            row.visibility = visibility
            row.endpoint, row.enabled = data.endpoint, data.enabled
            row.version += 1
            row.config = data.model_dump(
                exclude={"api_key", "kind", "name", "protocol", "endpoint", "enabled", "expected_version", "visibility", "confirm_shared"}
            )
            row.config.update(catalog=catalog, key_configured=bool(credentials.get("api_key")))
            row.key_id, row.nonce = vault.key_id, secrets.token_bytes(12)
            row.ciphertext = AESGCM(unlock(db, vault)).encrypt(
                row.nonce,
                json.dumps(credentials).encode(),
                aad("assistant", row.id, row.vault_id, row.key_id),
            )
            row.updated_at = now()
            db.add(row)
            audit(
                db,
                actor,
                "assistant.connection_saved",
                row.id,
                version=row.version,
                kind=row.kind,
                enabled=row.enabled,
            )
            db.flush()
            return public_connection(row, admin=True)

        return idempotent(
            db,
            actor,
            "assistant_connection_save",
            {"id": connection_id, **data.model_dump(mode="json")},
            key,
            execute,
        )
