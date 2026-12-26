"""Recognize catalog reads and render only unambiguous, complete name lists."""

import re

# Match the whole request. A count, filter, different format or second task
# needs the normal model round, even if it contains one of these phrases.
_LISTS = {
    "kb_list_libraries": ("资料库", "资料库|知识库", "libraries"),
    "todo_list_lists": ("待办清单", "待办清单|清单", "to-?do lists"),
    "finance_list_books": ("账本", "账本", "ledgers"),
}

# These fields come from the list itself. They still need a model answer.
_FIELDS = {
    "kb_list_libraries": ("说明|描述|简介|在线状态", "descriptions?|online status"),
    "todo_list_lists": ("颜色|归档状态", "colou?rs?|archive status"),
    "finance_list_books": ("币种|时区", "currenc(?:y|ies)|time zones?"),
}


def list_tool(prompt):
    """Identify the single catalog that can supply the requested fields."""
    if len(prompt) > 160:
        return None
    text = re.sub(r"\s+", " ", prompt.strip()).casefold()
    for tool, (_, nouns, english) in _LISTS.items():
        noun = f"(?:{nouns})"
        if not re.search(rf"{noun}|\b{english}\b", text):
            continue
        if list_request(text, tool, standalone=True):
            return tool

        field, en_field = _FIELDS[tool]
        if tool == "kb_list_libraries":
            text = re.sub(r"[，,](?:不用|无需|不要)(?:查|查询|读取)文档(?=[。？?！!]?$)", "", text)
        if re.fullmatch(
            rf"(?:请|麻烦)?(?:帮我)?(?:查询|查一下|看看)?我?(?:现在|目前|一共)?有(?:多少个?|几个){noun}[？?。]?"
            rf"|how many {english} do i have\??",
            text,
        ):
            return tool
        if re.fullmatch(
            rf"(?:请|麻烦)?(?:帮我)?(?:只?查询一次{noun}列表[，,])?"
            rf"(?:列出|列一下|显示|查看|查询|给出)(?:我的?)?(?:每个|所有|全部)?{noun}的?"
            rf"(?:(?:名称|名字)(?:及|和|与|、))?(?:{field})"
            rf"(?:[。，,](?:只回复|格式为|只返回)[“「]?名称[（(](?:{field})[）)][”」]?)?[。？?！!]?"
            rf"|(?:please )?(?:list|show) my {english} (?:with|and) (?:their )?(?:{en_field})[.!?]?",
            text,
        ):
            return tool
    return None


def prefetch_tool(run, prepared, tools):
    """Use only a complete, standalone request and an already offered read."""
    if (
        run.round_count or len(run.context) != 1 or len(prepared["history"]) != 1
        or run.images or run.external_ids or "web" in run.modules
        or run.model.get("probe") or run.model.get("capability_checks")
        or any(prepared["info"].get(k) for k in (
            "force_compact", "covered_turns", "memories", "documents", "loaded_modules", "prefetched_list",
        ))
    ):
        return None
    name = list_tool(run.prompt)
    # A bare 清单 can also refer to a shopping list or a list of documents.
    if not name or (name == "todo_list_lists" and "清单" in run.prompt and "待办清单" not in run.prompt):
        return None
    return next((
        t for t in tools if t["name"] == name and t["source"] == "internal" and not t["approval"]
    ), None)


def list_request(prompt, tool, *, standalone):
    if tool not in _LISTS or len(prompt) > 160:
        return None
    label, noun, english = _LISTS[tool]
    noun = f"(?:{noun})"
    text = re.sub(r"\s+", " ", prompt.strip())
    if tool == "todo_list_lists":
        text = re.sub(r"[，,]不展开任务(?=[。？?！!]?$)", "", text)
    text = re.sub(rf"^(?:我的)?({noun})有哪(些|几个)", r"我有哪\2\1", text)
    question = re.fullmatch(
        rf"(?:请|麻烦)?(?:帮我)?(?:(?:查一下|查询|看一下|看看)?我?(?:现在|目前)?有哪(?:些|几个)|"
        rf"(?:只)?(?:列出|列一下|显示|查看|查询|查一下)(?:我(?:的)?)?(?:所有|全部)?)"
        rf"{noun}(?:列表)?(?P<names>(?:的)?(?:名称|名字))?[？?，,。]?"
        rf"(?:只查询一次{noun}列表[，,。])?"
        rf"(?P<only>(?:请)?(?:只)?(?:列出|回复|返回|显示|要)(?:{noun})?(?:名称|名字)(?:即可)?)?"
        r"[。？?！!]?",
        text,
    )
    # Respect earlier instructions (including pins and memory) unless the
    # current question explicitly asks for names.
    if question and (standalone or question["names"] or question["only"]):
        return f"暂无可见的{label}。"
    en = re.fullmatch(
        rf"(?:please )?(?:list|show(?: me)?|what are) my {english}(?P<only>,? names only)?[.!?]?",
        text.casefold(),
    )
    if en and (standalone or en["only"]):
        return "No matching items."
    return None


def list_text(result, empty):
    # Read the bounded, persisted tool result, never a model-provided answer.
    # Reject partial results, notices and unknown response shapes.
    if not isinstance(result, dict) or set(result) != {"items"} or not isinstance(result["items"], list):
        return None
    names = []
    for item in result["items"]:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip() or not name.isprintable():
            return None
        # Keep display names literal in Markdown, including on native clients.
        if not name[0].isalnum() or not all(
            c.isalnum() or c in "（）()【】「」《》、·，。！？： /-" for c in name
        ):
            return None
        names.append(name)
    return "\n\n".join(names) or empty
