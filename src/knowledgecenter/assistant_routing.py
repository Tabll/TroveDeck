"""Choose a small first tool set without a separate model call.

Hints only affect what we advertise. A model can request missing definitions, but
the run's module selection and document scope always bound the result.
"""

import re

from .actions import registry
from .assistant_lists import list_tool
from .assistant_tools import TOOL_MODULES, fingerprint, internal_tools, permitted_names
from .common import Problem

LOAD_TOOLS = "assistant_load_tools"
MAX_TOOLS = 100

# Stable order across clients and across rounds. Each shortcut covers a common
# read path including the tools needed to resolve IDs before reading details.
_READS = {
    "knowledge": (
        r"段落|模板|反链|paragraph|backlink|template|知识库|知识空间|文档|资料|文章|笔记|文件|原文|检索|回收站|\b(?:knowledge|documents?|articles?|notes?|files?|libraries|library)\b",
        {
            "kb_search",
            "kb_list_libraries",
            "kb_list_documents",
            "kb_read_article",
            "kb_read_blocks",
            "kb_document_links",
            "kb_read_document",
            "kb_read_chunk",
        },
    ),
    "todos": (
        r"待办|待做|任务|清单|提醒|要做|安排|\b(?:to-?dos?|tasks?|reminders?|checklists?)\b",
        {"todo_summary", "todo_list_lists", "todo_list_items", "todo_get_item"},
    ),
    "finance": (
        r"账|记一笔|收支|收入|支出|消费|花了|开销|余额|流水|交易|工资|薪资|社保|公积金|\b(?:ledger|accounts?|payments?|spending|expenses?|income|salary|transactions?)\b",
        {
            "finance_list_books",
            "finance_list_accounts",
            "finance_list_transactions",
            "finance_statistics",
            "finance_summarize",
        },
    ),
    "calendar": (
        r"日历|日程|安排|会议|议程|行程|周期计划|\b(?:calendar|agenda|events?|meetings?|schedules?)\b",
        {"calendar_events", "calendar_list_schedules", "calendar_get_schedule"},
    ),
    "secret_metadata": (
        r"凭据|密码|保险库|密钥|\b(?:credentials?|passwords?|secrets?|vault)\b",
        {"secrets_find_entries", "secrets_get_metadata"},
    ),
}
_FULL = re.compile(
    r"润色|改写|重写|polish|rewrite|创建|新建|新增|添加|建一个|加一个|写一篇|生成|保存|修改|编辑|更新|移入|删除|恢复|清空|撤销|"
    r"(?<!未)(?<!已)完成|标记|设置|调整|"
    r"记账|记一笔|入账|转账|工资|薪资|社保|公积金|回收站|草稿|提案|"
    r"\b(?:create|add|save|edit|update|delete|restore|complete|mark|schedule|draft|propose|salary|transfer)\b"
)

_RETRY = re.compile(
    r"(?:麻烦|请)?你?(?:帮我)?(?:重来|重试|继续|接着|"
    r"(?:再|重新)(?:帮我)?(?:来|试一试|试试?|重试|查查?|搜搜?|找找?|看看?|尝试|检索))"
    r"(?:一下子?|一遍|一次|下|看看|试试|上次的|刚才的)?(?:吧|呢|啊|呀|可以吗|好吗)?"
    r"|(?:please )?(?:try again|retry|again|continue|go on|search again|check again)(?: please)?"
)


def is_retry(prompt):
    text = prompt.strip().casefold().rstrip("。？！?!….,，").strip()
    return len(text) <= 32 and _RETRY.fullmatch(text) is not None


def with_retry_reads(run, tools, previous_name):
    """Offer one module's read shortcut without restoring its full tool set."""
    module = TOOL_MODULES.get(previous_name)
    if module not in {"knowledge", "todos", "finance", "calendar"}:
        return tools
    allowed = permitted_names(run.modules, run.source_scope)
    reads = {name for name in allowed if name in _READS[module][1] and not registry[name].write}
    missing = reads - {t["name"] for t in tools}
    if previous_name not in missing or len(tools) + len(missing) > MAX_TOOLS:
        return tools
    return internal_tools(run.modules, run.source_scope, names=missing) + tools


def _loader(groups):
    schema = {
        "type": "object",
        "properties": {
            "modules": {
                "type": "array",
                "items": {"type": "string", "enum": sorted(groups)},
                "minItems": 1,
                "maxItems": len(groups),
                "uniqueItems": True,
            }
        },
        "required": ["modules"],
        "additionalProperties": False,
    }
    return {
        "name": LOAD_TOOLS,
        "source": "internal",
        "approval": False,
        "label": "加载本次工具定义",
        "description": (
            "需要操作或查询个人资料而缺少相应工具时，选择所需模块，下一步再调用实际工具。"
            "仅补充本次已授权的工具定义，不读取或修改数据。普通问答无需调用。"
        ),
        "schema": schema,
        "schema_hash": fingerprint(schema),
    }


def routed_tools(modules, scope, prompt, loaded=(), *, has_images=False):
    allowed = permitted_names(modules, scope)
    text = prompt.casefold()
    full = set(loaded)
    # An attachment can add instructions beyond the text. Only narrow a
    # complete text request for a catalog the user has actually enabled.
    focus = None if has_images else list_tool(prompt)
    if focus in allowed:
        direct = {focus}
    elif len(allowed) <= 10:
        # Keep small selections immediately usable for implicit follow-ups.
        return internal_tools(modules, scope)
    else:
        direct = set()
        expand = _FULL.search(text)
        for module, (pattern, reads) in _READS.items():
            if module in modules and re.search(pattern, text):
                if expand:
                    full.add(module)
                else:
                    direct.update(reads)
    selected = {name for name in allowed if TOOL_MODULES[name] in full or name in direct or name in text}
    remaining = {TOOL_MODULES[name] for name in allowed if name not in selected}
    tools = internal_tools(modules, scope, names=selected)
    if remaining:
        tools.append(_loader(remaining))
    return tools


def tools_for_run(run):
    return routed_tools(
        run.modules,
        run.source_scope,
        run.prompt,
        run.context_info.get("loaded_modules", []),
        has_images=bool(run.images),
    )


def load_definitions(run, tool, arguments):
    """Pure metadata operation, committed with the model response. No business dispatch."""
    offered = tool["schema"]["properties"]["modules"]["items"]["enum"]
    permitted = {TOOL_MODULES[name] for name in permitted_names(run.modules, run.source_scope)}
    choice = arguments.get("modules") if isinstance(arguments, dict) else None
    if (
        not isinstance(choice, list)
        or not 1 <= len(choice) <= len(offered)
        or set(arguments) != {"modules"}
        or not all(isinstance(m, str) and m in offered and m in permitted for m in choice)
        or len(set(choice)) != len(choice)
    ):
        raise Problem("tool_arguments_invalid", "工具参数不符合业务要求，未执行", 422)
    loaded = sorted(set(run.context_info.get("loaded_modules", [])) | set(choice))
    run.context_info = {**run.context_info, "loaded_modules": loaded}
    return {"loaded_modules": choice}
