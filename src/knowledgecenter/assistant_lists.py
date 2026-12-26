"""Render a complete, authorized name list only for unambiguous requests."""

import re

# Match the whole request. A count, filter, different format or second task
# needs the normal model round, even if it contains one of these phrases.
_LISTS = {
    "kb_list_libraries": ("资料库", "资料库|知识库", "libraries"),
    "todo_list_lists": ("待办清单", "待办清单|清单", "to-?do lists"),
    "finance_list_books": ("账本", "账本", "ledgers"),
}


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
