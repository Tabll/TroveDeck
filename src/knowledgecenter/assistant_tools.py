"""Explicit builtin tool policy; no permission is inferred from a model or MCP annotation."""

import hashlib
import json
from typing import Literal

from pydantic import Field, ValidationError, field_validator
from sqlalchemy import select

from .actions import Input, action, registry
from .common import Actor, Problem
from .db import transaction
from .models import (
    Book,
    CalendarSchedule,
    Document,
    LedgerTransaction,
    Library,
    Link,
    Salary,
    Todo,
    TodoList,
    User,
)

MODULES = {"knowledge", "finance", "todos", "calendar", "secret_metadata", "web"}
TOOL_MODULES = {
    "assistant_propose_document": "knowledge",
    "assistant_propose_todos": "todos",
    **dict.fromkeys(
        (
            "kb_list_libraries",
            "kb_list_documents",
            "kb_read_document",
            "kb_read_chunk",
            "kb_search",
            "kb_status",
            "kb_read_article",
            "kb_create_article",
            "kb_update_article",
            "kb_create_library",
            "kb_retry_document",
            "kb_list_trash",
            "kb_read_trashed_document",
            "kb_trash_document",
            "kb_restore_document",
            "kb_purge_document",
            "kb_trash_documents",
            "kb_restore_documents",
            "kb_purge_documents",
        ),
        "knowledge",
    ),
    **dict.fromkeys(
        (
            "finance_list_books",
            "finance_list_accounts",
            "finance_list_transactions",
            "finance_get_transaction",
            "finance_summarize",
            "finance_statistics",
            "finance_prepare_entry",
            "finance_create_entry",
            "finance_commit_draft",
            "finance_reverse_entry",
            "finance_update_draft",
            "finance_discard_draft",
            "finance_create_account",
            "finance_attach_document",
            "finance_get_salary",
            "finance_list_salaries",
            "finance_contributions",
            "finance_preview_salary",
            "finance_save_salary",
            "finance_confirm_salary",
            "finance_change_salary",
        ),
        "finance",
    ),
    **dict.fromkeys(
        (
            "todo_list_lists",
            "todo_list_items",
            "todo_get_item",
            "todo_summary",
            "todo_create_list",
            "todo_create_item",
            "todo_update_item",
            "todo_set_status",
            "todo_add_note",
            "todo_from_document",
            "link_list",
            "link_references",
            "link_create",
            "link_delete",
        ),
        "todos",
    ),
    **dict.fromkeys(
        (
            "calendar_events",
            "calendar_list_schedules",
            "calendar_get_schedule",
            "calendar_preview",
            "calendar_save_schedule",
            "calendar_set_state",
            "calendar_change_run",
        ),
        "calendar",
    ),
    **dict.fromkeys(("secrets_find_entries", "secrets_get_metadata"), "secret_metadata"),
}

# Heavy or infrequent specialist tools stay deferred until requested via assistant_load_tools,
# keeping default per-turn tool schema overhead low while preserving full capability on demand.
DEFERRED_GROUPS = {
    "knowledge_trash": {
        "module": "knowledge",
        "description": "知识库回收站（查看、读取、移入、恢复、彻底删除及批量操作）",
        "tools": (
            "kb_list_trash",
            "kb_read_trashed_document",
            "kb_trash_document",
            "kb_restore_document",
            "kb_purge_document",
            "kb_trash_documents",
            "kb_restore_documents",
            "kb_purge_documents",
        ),
    },
    "knowledge_admin": {
        "module": "knowledge",
        "description": "直接创建/编辑文章、创建资料库与重新导入失败文档",
        "tools": ("kb_create_article", "kb_update_article", "kb_create_library", "kb_retry_document"),
    },
    "finance_salary": {
        "module": "finance",
        "description": "工资单与社保公积金（查询/预览/保存/确认/修改工资及缴纳统计）",
        "tools": (
            "finance_get_salary",
            "finance_list_salaries",
            "finance_contributions",
            "finance_preview_salary",
            "finance_save_salary",
            "finance_confirm_salary",
            "finance_change_salary",
        ),
    },
    "finance_advanced": {
        "module": "finance",
        "description": "账本草稿、冲销与账户管理（准备/编辑/提交/丢弃草稿、冲销分录、创建资金账户）",
        "tools": (
            "finance_prepare_entry",
            "finance_update_draft",
            "finance_commit_draft",
            "finance_discard_draft",
            "finance_reverse_entry",
            "finance_create_account",
        ),
    },
    "calendar_manage": {
        "module": "calendar",
        "description": "日程计划管理（预览规则、新建/修改日程计划、启停状态、单次重试/跳过）",
        "tools": (
            "calendar_preview",
            "calendar_save_schedule",
            "calendar_set_state",
            "calendar_change_run",
        ),
    },
}
DEFERRED_TOOLS = {name for group in DEFERRED_GROUPS.values() for name in group["tools"]}

LABELS = {
    "assistant_load_tools": "加载更多专业工具",
    "assistant_propose_document": "准备文档成果（等待本人保存）",
    "assistant_propose_todos": "准备待办建议（等待本人确认）",
    "kb_list_documents": "查看资料列表",
    "kb_read_article": "阅读可编辑文章原文（仅 .html/.md/.txt；PDF/DOCX 请用 kb_read_document）",
    "kb_create_article": "创建文章",
    "kb_update_article": "编辑文章",
    "kb_list_trash": "查看回收站",
    "kb_read_trashed_document": "阅读回收站资料",
    "kb_trash_document": "移入回收站",
    "kb_restore_document": "恢复资料",
    "kb_purge_document": "彻底删除资料",
    "kb_trash_documents": "批量移入回收站",
    "kb_restore_documents": "批量恢复资料",
    "kb_purge_documents": "批量彻底删除资料",
    "kb_create_library": "创建资料库",
    "kb_retry_document": "重新导入资料",
    "todo_create_list": "创建待办清单",
    "todo_from_document": "从文档创建待办",
    "link_list": "查看待办关联",
    "link_references": "查看反向关联",
    "link_create": "建立跨模块关联",
    "link_delete": "移除跨模块关联",
    "finance_statistics": "查询账本统计",
    "finance_create_account": "创建资金账户",
    "finance_attach_document": "为交易关联凭证文档",
    "finance_update_draft": "编辑记账草稿",
    "finance_discard_draft": "丢弃记账草稿",
    "finance_confirm_salary": "确认工资并入账",
    "finance_save_salary": "保存工资待确认单",
    "finance_change_salary": "修改工资状态",
    "finance_list_salaries": "查看工资列表",
    "finance_get_salary": "查看工资详情",
    "finance_preview_salary": "预览工资计算",
    "finance_contributions": "查询工资缴纳",
    "calendar_events": "查看日历",
    "calendar_list_schedules": "查看日程计划",
    "calendar_get_schedule": "查看日程详情",
    "calendar_preview": "预览日程",
    "calendar_save_schedule": "保存日程计划",
    "calendar_set_state": "更改日程计划状态",
    "calendar_change_run": "更改单次日程",
}

FIELD_DESCRIPTIONS = {
    "query": "搜索关键词",
    "library_id": "资料库 ID",
    "library_ids": "限定的资料库 ID 列表",
    "document_id": "文档 ID",
    "chunk_id": "片段 ID",
    "revision": "文档不可变解析版本号",
    "cursor": "起始片段序号（0 开始）",
    "length_budget": "本次返回字符上限（最高 12000）",
    "top_k": "返回条数上限",
    "expected_version": "目标记录当前版本号，须先读取",
    "expected_hash": "目标文档当前 64 位 SHA-256 摘要",
    "source_ids": "本轮工具实际返回的来源 UUID 列表",
    "format": "原文格式（markdown/html/text），编辑须与原文一致",
    "book_id": "账本 ID",
    "transaction_id": "交易 ID",
    "list_id": "待办清单 ID",
    "item_id": "待办 ID",
    "todo_id": "待办 ID",
    "link_id": "关联记录 ID",
    "target_type": "关联目标类型（document/transaction/secret）",
    "target_id": "关联目标 ID",
    "priority": "优先级 0低/1普通/2高/3紧急",
    "due_date": "截止日期 YYYY-MM-DD（与 due_at 互斥）",
    "due_at": "截止时刻 ISO8601 含时区（与 due_date 互斥）",
    "start_date": "开始日期 YYYY-MM-DD（含）",
    "end_date": "结束日期 YYYY-MM-DD",
    "currency": "币种代码，如 CNY",
    "amount": "十进制金额字符串，如 '128.50'",
    "limit": "每页条数",
    "offset": "分页偏移量",
}

TOOL_FIELD_DESCRIPTIONS = {
    "finance_attach_document": {"expected_version": "交易记录当前 version（非文档版本）"},
    "kb_search": {"top_k": "返回片段数（助手上限 6）"},
    "todo_list_items": {"view": "视图筛选：all/today/week/overdue/completed/inbox"},
}

ToolGroupName = Literal[
    "knowledge_trash",
    "knowledge_admin",
    "finance_salary",
    "finance_advanced",
    "calendar_manage",
]


class ToolGroupRequest(Input):
    groups: list[ToolGroupName] = Field(min_length=1, max_length=5, description="需要展开的工具分组名列表")

    @field_validator("groups")
    @classmethod
    def unique_groups(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("分组不能重复")
        return value


@action(
    "assistant_load_tools",
    ToolGroupRequest,
    "assistant:tools",
    write=False,
    mcp=False,
    description="按需展开当前会话已授权模块内的低频专业工具分组，不扩大用户权限",
)
def load_tool_groups(db, actor, data):
    if actor.kind != "assistant" or not actor.id.startswith("assistant:"):
        raise Problem("assistant_required", "仅内置助手会话可展开工具分组", 403)
    from .assistant_runtime import checked_run

    run = checked_run(db, actor.id.removeprefix("assistant:"))
    if run.owner_id != actor.user_id:
        raise Problem("not_found", "执行不存在", 404)
    allowed = available_deferred_groups(run.modules, run.source_scope)
    disallowed = [name for name in data.groups if name not in allowed]
    if disallowed:
        raise Problem("tool_forbidden", f"所选分组未在当前会话授权范围内：{', '.join(disallowed)}", 403)
    existing = set((run.context_info or {}).get("tool_groups", []))
    merged = sorted(existing | set(data.groups))
    run.context_info = {**(run.context_info or {}), "tool_groups": merged}
    loaded_tools = [
        {"name": t["name"], "label": t["label"], "approval": t["approval"]}
        for t in internal_tools(run.modules, run.source_scope, expanded_groups=merged)
        if t["name"] in {tool for g in data.groups for tool in DEFERRED_GROUPS[g]["tools"]}
    ]
    return {
        "loaded_groups": list(data.groups),
        "enabled_tools": loaded_tools,
        "notice": "所选分组工具已加载，可在下一轮直接调用。",
    }


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def compact_schema(schema, tool_name=None):
    """Strip noisy Pydantic-generated 'title' keys, simplify nullable anyOf, and attach Chinese field hints."""
    overrides = TOOL_FIELD_DESCRIPTIONS.get(tool_name, {})

    def walk(node, *, inside_properties=False):
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        out = {}
        for key, value in node.items():
            if not inside_properties and key == "title":
                continue
            if key == "properties" and isinstance(value, dict):
                props = {}
                for prop_name, prop_schema in value.items():
                    cleaned = walk(prop_schema)
                    if isinstance(cleaned, dict) and "description" not in cleaned:
                        desc = overrides.get(prop_name) or FIELD_DESCRIPTIONS.get(prop_name)
                        if desc:
                            cleaned["description"] = desc
                    props[prop_name] = cleaned
                out[key] = props
            elif key == "$defs" and isinstance(value, dict):
                out[key] = {def_name: walk(def_schema) for def_name, def_schema in value.items()}
            else:
                out[key] = walk(value)
        if not inside_properties and isinstance(out.get("anyOf"), list) and len(out["anyOf"]) == 2:
            branches = out["anyOf"]
            null_branch = next((b for b in branches if b == {"type": "null"}), None)
            other = next((b for b in branches if b != {"type": "null"}), None)
            if null_branch is not None and isinstance(other, dict) and isinstance(other.get("type"), str):
                merged = {**other, "type": [other["type"], "null"]}
                for extra_key, extra_val in out.items():
                    if extra_key == "anyOf" or (extra_key == "default" and extra_val is None):
                        continue
                    merged[extra_key] = extra_val
                return merged
        return out

    return walk(schema)


def available_deferred_groups(modules, source_scope=None):
    from .assistant_scope import allowed_tool

    result = {}
    for group_name, spec in DEFERRED_GROUPS.items():
        if spec["module"] not in modules:
            continue
        if any(tool in registry and allowed_tool(source_scope, tool) for tool in spec["tools"]):
            result[group_name] = spec
    return result


def internal_tools(modules, source_scope=None, expanded_groups=None):
    from .assistant_scope import allowed_tool

    include_all = expanded_groups == "all"
    expanded = set(expanded_groups or ())
    enabled_deferred = {
        tool
        for group_name, spec in DEFERRED_GROUPS.items()
        if include_all or group_name in expanded
        for tool in spec["tools"]
    }
    tools = []
    for name, module in TOOL_MODULES.items():
        if module not in modules or name not in registry or not allowed_tool(source_scope, name):
            continue
        if name in DEFERRED_TOOLS and name not in enabled_deferred:
            continue
        entry = registry[name]
        label = LABELS.get(name, entry.description or name)
        detail = (entry.description or "").strip()
        summary = f"{label}：{detail}" if detail and detail != label and detail not in label else label
        schema = compact_schema(entry.schema.model_json_schema(), name)
        suffix = (
            "。只生成待审阅提案，不执行文档或待办写入。"
            if name.startswith("assistant_propose_")
            else (
                "。此操作必须等待用户审批，参数需要完整精确。"
                if entry.write
                else "。仅读取当前用户有权限的数据。"
            )
        )
        tools.append(
            {
                "name": name,
                "label": label,
                "description": summary + suffix,
                "schema": schema,
                "schema_hash": fingerprint(schema),
                "source": "internal",
                "approval": entry.write and not name.startswith("assistant_propose_"),
            }
        )
    if not include_all:
        available = available_deferred_groups(modules, source_scope)
        unloaded = {k: v for k, v in available.items() if k not in expanded}
        if unloaded:
            entry = registry["assistant_load_tools"]
            schema = compact_schema(entry.schema.model_json_schema(), "assistant_load_tools")
            group_hint = "；".join(f"{k}（{v['description']}）" for k, v in unloaded.items())
            tools.append(
                {
                    "name": "assistant_load_tools",
                    "label": LABELS["assistant_load_tools"],
                    "description": f"{LABELS['assistant_load_tools']}：{entry.description}。当前可展开分组：{group_hint}。",
                    "schema": schema,
                    "schema_hash": fingerprint(schema),
                    "source": "internal",
                    "approval": False,
                }
            )
    return tools


def delegated_actor(db, run, action_name):
    from .assistant_scope import allowed_tool, library_ids

    if action_name == "assistant_load_tools":
        if not available_deferred_groups(run.modules, run.source_scope):
            raise Problem("tool_forbidden", "当前会话没有可展开的专业工具分组", 403)
        user = db.get(User, run.owner_id)
        return Actor(
            run.owner_id,
            "assistant:" + run.id,
            kind="assistant",
            scopes={"assistant:tools": ["*"]},
            timezone=user.timezone,
            delegated_action=action_name,
            document_scope=run.source_scope,
        )
    if TOOL_MODULES.get(action_name) not in run.modules or action_name not in registry or not allowed_tool(run.source_scope, action_name):
        raise Problem("tool_forbidden", "该工具未在此会话授权范围内", 403)
    user = db.get(User, run.owner_id)
    permissions = {
        registry[name].permission: ["*"]
        for name, module in TOOL_MODULES.items()
        if module in run.modules and name in registry
    }
    for permission in ("kb:read", "kb:write"):
        if permission in permissions:
            permissions[permission] = library_ids(db, run.owner_id, run.source_scope)
    return Actor(
        run.owner_id,
        "assistant:" + run.id,
        kind="assistant",
        scopes=permissions,
        timezone=user.timezone,
        delegated_action=action_name,
        document_scope=run.source_scope,
    )


def validate_arguments(name, arguments):
    try:
        value = registry[name].schema.model_validate(arguments).model_dump(mode="json")
        if name == "kb_read_document":
            value["length_budget"] = min(value["length_budget"], 12000)
        if name == "kb_search":
            value["top_k"] = min(value["top_k"], 6)
        return value
    except ValidationError as exc:
        details = [
            {"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
            for e in exc.errors(include_input=False, include_context=False)
        ][:12]
        raise Problem("tool_arguments_invalid", "工具参数不符合业务要求，未执行", 422, fields=details) from None


def _preview_document(db, run, name, item, *, check_doc_version):
    if "knowledge" not in run.modules:
        raise Problem("tool_forbidden", "未开放知识库权限，无法访问或关联文档", 403)
    row = db.scalar(
        select(Document)
        .join(Library)
        .where(Document.id == item["document_id"], Library.owner_id == run.owner_id)
    )
    trash_tool = name in {
        "kb_read_trashed_document",
        "kb_restore_document",
        "kb_purge_document",
        "kb_restore_documents",
        "kb_purge_documents",
    }
    if not row or not row.search_enabled or (row.deleted_at is not None and not trash_tool):
        raise Problem("not_found", "目标资料不存在或无权访问", 404)
    from .document_policy import check_read

    check_read(delegated_actor(db, run, name), row)
    if check_doc_version and (
        item.get("expected_hash", row.content_hash) != row.content_hash
        or item.get("expected_version", row.lifecycle_version) != row.lifecycle_version
    ):
        raise Problem("version_conflict", "目标资料已变化，请重新读取后再提出操作", 409)
    return {"type": "document", "id": row.id, "title": row.title}


def preview_targets(db, run, name, arguments):
    """Titles come from authorized rows, never from model-authored descriptions."""
    items = []
    check_doc_version = name.startswith("kb_") or name == "assistant_propose_document"
    documents = arguments.get("documents", [])
    if arguments.get("document_id"):
        documents = [{**arguments}]
    for item in documents:
        items.append(_preview_document(db, run, name, item, check_doc_version=check_doc_version))
    targets = {
        "library_id": Library,
        "book_id": Book,
        "list_id": TodoList,
        "item_id": Todo,
        "todo_id": Todo,
        "transaction_id": LedgerTransaction,
        "schedule_id": CalendarSchedule,
        "salary_id": Salary,
    }
    for field, cls in targets.items():
        if not arguments.get(field):
            continue
        query = select(cls).where(cls.id == arguments[field])
        if cls in (LedgerTransaction, Salary):
            query = query.join(Book).where(Book.owner_id == run.owner_id)
        else:
            query = query.where(cls.owner_id == run.owner_id)
        row = db.scalar(query)
        if not row:
            raise Problem("not_found", "目标记录不存在或无权访问", 404)
        if name == "finance_attach_document" and cls is LedgerTransaction and arguments.get("expected_version") != row.version:
            raise Problem("version_conflict", "目标交易已变化，请重新读取后再提出操作", 409)
        items.append(
            {
                "type": field,
                "id": row.id,
                "title": getattr(row, "title", None)
                or getattr(row, "name", None)
                or getattr(row, "merchant", None)
                or getattr(row, "note", None)
                or "记录",
            }
        )
    if arguments.get("target_type") and arguments.get("target_id"):
        kind, tid = arguments["target_type"], arguments["target_id"]
        if kind == "document":
            items.append(_preview_document(db, run, name, {"document_id": tid}, check_doc_version=False))
        elif kind == "transaction":
            if "finance" not in run.modules:
                raise Problem("tool_forbidden", "未开放账本权限，无法关联交易", 403)
            tx = db.scalar(select(LedgerTransaction).join(Book).where(LedgerTransaction.id == tid, Book.owner_id == run.owner_id))
            if not tx:
                raise Problem("not_found", "目标记录不存在或无权访问", 404)
            items.append({"type": "transaction", "id": tx.id, "title": f"{tx.business_date} {tx.merchant or tx.category}"})
        elif kind == "secret":
            if "secret_metadata" not in run.modules:
                raise Problem("tool_forbidden", "未开放凭据目录权限，无法关联凭据", 403)
            from .vault import get_secret, metadata

            with transaction(vault=True) as secret_db:
                row = get_secret(secret_db, delegated_actor(db, run, name), tid)
                items.append({"type": "secret", "id": row.id, "title": metadata(row)["name"]})
    if arguments.get("link_id"):
        link = db.get(Link, arguments["link_id"])
        todo = db.scalar(select(Todo).where(Todo.id == link.todo_id, Todo.owner_id == run.owner_id)) if link else None
        if not link or not todo:
            raise Problem("not_found", "目标关联不存在或无权访问", 404)
        items.append({"type": "link", "id": link.id, "title": f"{todo.title} → {link.target_type}"})
    purge = name in {"kb_purge_document", "kb_purge_documents"}
    risk = (
        "彻底清理原件和检索内容，无法从回收站恢复；历史归档与备份按原规则保留。"
        if purge
        else "将修改所列记录。请核对目标和全部参数后决定。"
    )
    if name.startswith("finance_"):
        risk = "将修改内部账本记录，影响余额或统计；不会实际进行银行划款。"
    if name.startswith("calendar_"):
        risk = "将修改日程；自动计划启用后可按配置创建待办或内部记账，请核对周期及金额。"
    if name.startswith("link_") or name == "todo_from_document":
        risk = "将创建或移除跨模块记录关联，不修改所关联文档或凭据正文。"
    result = {"label": LABELS.get(name, registry[name].description or name), "targets": items, "risk": risk}
    if name == "kb_update_article":
        from .assistant_artifacts import changes, check_target

        # Bind legacy calls with an optional version to the exact baseline being displayed.
        doc = db.get(Document, arguments["document_id"])
        arguments["expected_version"] = arguments.get("expected_version") or doc.lifecycle_version
        _, before = check_target(db, delegated_actor(db, run, name), arguments)
        result["diff"] = changes(before, arguments)
        if result["diff"]["truncated"]:
            raise Problem("preview_too_large", "原文过长，无法完整预览；请在文档编辑器分段修改", 422)
    return result


def bounded_result(result):
    raw = json.dumps(result, ensure_ascii=False)
    if len(raw) > 24000:
        return {
            "truncated": True,
            "preview": raw[:24000],
            "notice": "结果过长，请缩小范围或分页；预览不能用于完整汇总。",
        }
    return result if isinstance(result, dict) else {"result": result}
