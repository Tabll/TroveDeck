"""Explicit builtin tool policy; no permission is inferred from a model or MCP annotation."""

import hashlib
import json
from functools import lru_cache

from pydantic import ValidationError
from sqlalchemy import select

from .actions import registry
from .common import Actor, Problem
from .models import Book, CalendarSchedule, Document, LedgerTransaction, Library, Salary, Todo, TodoList, User

MODULES = {"knowledge", "finance", "todos", "calendar", "secret_metadata", "web"}
RESULT_LIMIT = 24000
TOOL_MODULES = {
    "assistant_propose_document": "knowledge",
    "assistant_propose_paragraphs": "knowledge",
    "kb_read_blocks": "knowledge",
    "kb_document_links": "knowledge",
    "kb_list_templates": "knowledge",
    "kb_preview_template": "knowledge",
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
LABELS = {
    "assistant_propose_document": "准备文档成果（等待本人保存）",
    "assistant_propose_todos": "准备待办建议（等待本人确认）",
    "kb_list_documents": "查看资料列表",
    "kb_read_article": "阅读文章原文",
    "assistant_propose_paragraphs": "提出逐段修改，使用本轮 kb_read_blocks 返回的原文标识和摘要",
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
    "finance_statistics": "查询账本统计",
    "finance_create_account": "创建资金账户",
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


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def permitted_names(modules, source_scope=None):
    from .assistant_scope import allowed_tool

    return [
        name for name, module in TOOL_MODULES.items()
        if module in modules and name in registry and allowed_tool(source_scope, name)
    ]


@lru_cache(maxsize=128)
def _static_schema(model):
    """Cache only immutable built-in schema bytes, never a user's selection or data."""
    schema = model.model_json_schema()
    return json.dumps(schema, ensure_ascii=False, separators=(",", ":")), fingerprint(schema)


def internal_tools(modules, source_scope=None, *, names=None):
    tools = []
    for name in permitted_names(modules, source_scope):
        if names is not None and name not in names:
            continue
        entry = registry[name]
        label = LABELS.get(name, entry.description or name)
        schema, schema_hash = _static_schema(entry.schema)
        description = label + ("。只生成待审阅提案，不执行文档或待办写入。" if name.startswith("assistant_propose_") else (
            "。此操作必须等待用户审批，参数需要完整精确。"
            if entry.write
            else "。仅读取当前用户有权限的数据。"
        ))
        tools.append(
            {
                "name": name,
                "label": label,
                "description": description,
                "schema": json.loads(schema),
                "schema_hash": schema_hash,
                "source": "internal",
                "approval": entry.write and not name.startswith("assistant_propose_"),
            }
        )
    return tools


def delegated_actor(db, run, action_name):
    from .assistant_scope import allowed_tool, library_ids
    if TOOL_MODULES.get(action_name) not in run.modules or action_name not in registry or not allowed_tool(run.source_scope, action_name):
        raise Problem("tool_forbidden", "该工具未在此会话授权范围内", 403)
    user = db.get(User, run.owner_id)
    permissions = {
        registry[name].permission: ["*"]
        for name, module in TOOL_MODULES.items()
        if module in run.modules and name in registry
    }
    for permission in ("kb:read", "kb:write", "kb:structure"):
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
        if name == "kb_read_blocks":
            # The first read has no expected version yet. Preserve explicit preconditions on later pages.
            value = {k: v for k, v in value.items() if v is not None}
        if name == "kb_read_document":
            value["length_budget"] = min(value["length_budget"], 12000)
        if name == "kb_search":
            value["top_k"] = min(value["top_k"], 6)
        return value
    except ValidationError:
        raise Problem("tool_arguments_invalid", "工具参数不符合业务要求，未执行", 422) from None


def preview_targets(db, run, name, arguments):
    """Titles come from authorized rows, never from model-authored descriptions."""
    items = []
    documents = arguments.get("documents", [])
    if arguments.get("document_id"):
        documents = [{**arguments}]
    for item in documents:
        row = db.scalar(
            select(Document)
            .join(Library)
            .where(Document.id == item["document_id"], Library.owner_id == run.owner_id)
        )
        if not row or not row.search_enabled:
            raise Problem("not_found", "目标资料不存在或无权访问", 404)
        from .document_policy import check_read
        check_read(delegated_actor(db, run, name), row)
        if (
            item.get("expected_hash", row.content_hash) != row.content_hash
            or item.get("expected_version", row.lifecycle_version) != row.lifecycle_version
        ):
            raise Problem("version_conflict", "目标资料已变化，请重新读取后再提出操作", 409)
        items.append({"type": "document", "id": row.id, "title": row.title})
    targets = {
        "library_id": Library,
        "book_id": Book,
        "list_id": TodoList,
        "item_id": Todo,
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
        items.append(
            {
                "type": field,
                "id": row.id,
                "title": getattr(row, "title", None)
                or getattr(row, "name", None)
                or getattr(row, "note", "记录"),
            }
        )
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
    if len(raw) > RESULT_LIMIT:
        return {
            "truncated": True,
            "preview": raw[:RESULT_LIMIT],
            "notice": "结果过长，请缩小范围或分页；预览不能用于完整汇总。",
        }
    return result if isinstance(result, dict) else {"result": result}
