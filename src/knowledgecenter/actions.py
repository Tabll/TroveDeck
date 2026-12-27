from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .common import Problem, idempotent, json_value


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Empty(Input):
    pass


class Page(Input):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=100000)


@dataclass
class Action:
    name: str
    schema: type[Input]
    function: Callable
    permission: str
    write: bool
    description: str
    mcp: bool


registry: dict[str, Action] = {}


def action(name, schema, permission, *, write=False, description="", mcp=True):
    def register(function):
        registry[name] = Action(name, schema, function, permission, write, description, mcp)
        return function

    return register


def invoke(db, actor, name, payload, key=None):
    entry = registry.get(name)
    if not entry:
        raise Problem("unknown_action", "操作不存在", 404)
    if not actor.allowed(entry.permission):
        raise Problem("forbidden", "没有此操作的权限", 403)
    if actor.kind == "ai" and not entry.mcp:
        raise Problem("forbidden", "此操作需要网页会话", 403)
    if actor.kind == "assistant" and actor.delegated_action != name:
        raise Problem("approval_required", "助手操作必须经过服务端工具授权与审批", 403)
    try:
        data = entry.schema.model_validate(payload)
    except ValidationError as exc:
        raise Problem(
            "invalid_input",
            "请检查输入字段",
            422,
            fields=[
                {"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
                for e in exc.errors(include_input=False, include_context=False)
            ],
        ) from None

    if name.startswith("kb_") or name == "assistant_propose_paragraphs":
        from . import document_policy, embedding
        from .storage import fence
        fence(db, write=entry.write)
        # A policy decision waits for older reads; new reads observe the committed flag.
        # Keep storage -> embedding -> document-policy -> library/job lock order.
        embedding.fence(db, write=entry.write)
        document_policy.fence(db, exclusive=name in document_policy.POLICY_WRITES)

    def execute():
        return json_value(entry.function(db, actor, data))

    result = (
        idempotent(db, actor, name, data.model_dump(mode="json"), key, execute) if entry.write else execute()
    )
    if name == "kb_propose_paragraphs":
        # Idempotent replay must still respect a later reading-only switch, deletion or scope change.
        from .document_paragraphs import target
        target(db, actor, data)
    if name in {"article_save_draft", "kb_use_template"}:
        # A delayed retry must not report a stale successful save after another tab published,
        # discarded, or advanced the draft. The cached response contains metadata, never its body.
        from .article_drafts import active_version, identity, owned
        if name == "article_save_draft":
            identity(actor, data.account_id)
        active_version(owned(db, actor, result["id"]), result["version"])
    return result
