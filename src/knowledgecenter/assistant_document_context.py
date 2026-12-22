"""Recheck stored knowledge tool evidence before carrying it into another model call."""

import json
import re

from sqlalchemy import select

from .models import AssistantToolCall, Document, Library


def references(value):
    result = set()
    if isinstance(value, dict):
        if isinstance(value.get("document_id"), str):
            result.add(value["document_id"])
        if "source_path" in value and isinstance(value.get("id"), str):
            result.add(value["id"])
        if value.get("truncated") and isinstance(value.get("preview"), str):
            # Truncated JSON cannot be parsed reliably; unknown IDs fail closed below.
            result.update(re.findall(r'"(?:document_id|id)"\s*:\s*"([a-f0-9-]{36})"', value["preview"]))
        for item in value.values():
            if isinstance(item, (list, dict)):
                result.update(references(item))
    elif isinstance(value, list):
        for item in value:
            result.update(references(item))
    return result


def revoked_calls(db, owner_id, run_ids):
    calls = list(db.scalars(select(AssistantToolCall).where(AssistantToolCall.run_id.in_(run_ids), AssistantToolCall.name.like("kb_%"), AssistantToolCall.result.is_not(None))))
    refs = {call.id: references(call.result) for call in calls}
    all_ids = set().union(*refs.values()) if refs else set()
    allowed = set(db.scalars(select(Document.id).join(Library).where(Document.id.in_(all_ids), Library.owner_id == owner_id, Document.search_enabled.is_(True), Document.deleted_at.is_(None)))) if all_ids else set()
    return [(call.run_id, call.provider_id) for call in calls if refs[call.id] - allowed]


def redact_current(context, rejected):
    result, tainted = [], False
    for message in context:
        if message.get("tool_call_id") in rejected:
            tainted = True
            message = {**message, "content": json.dumps({"unavailable": True, "notice": "文档已关闭检索或不可访问，请勿使用先前取得的内容。"}, ensure_ascii=False)}
        elif tainted and message.get("role") == "assistant" and not message.get("tool_calls"):
            continue
        result.append(message)
    return result
