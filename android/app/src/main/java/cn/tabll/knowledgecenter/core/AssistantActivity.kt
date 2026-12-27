package cn.tabll.knowledgecenter.core

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.longOrNull

fun usageTotal(calls: List<Obj>, key: String): String {
    if (calls.none { it[key] != null && it[key] != JsonNull }) return tr("未提供")
    var total = 0L
    for (call in calls) {
        val value = (call[key] as? JsonPrimitive)?.longOrNull ?: return tr("未完整报告")
        if (value < 0L || value > Long.MAX_VALUE - total) return tr("未完整报告")
        total += value
    }
    return total.toString()
}

enum class AgentMark(private val source: String) {
    Bloom("绽放"),
    Orbit("星轨"),
    Wave("声波");

    val title
        get() = tr(source)
}

enum class ChatLayout(private val source: String) {
    Flow("对话"),
    Desk("分栏"),
    Quiet("专注");

    val title
        get() = tr(source)

    fun showsColumn(width: Float, fontScale: Float) =
        this == Desk && width >= 780f && fontScale < 1.5f
}

data class AssistantLook(
    val mark: AgentMark = AgentMark.Bloom,
    val layout: ChatLayout = ChatLayout.Flow,
    val reduced: Boolean = false,
) {
    companion object {
        fun key(accountScope: String) = "assistant." + digest(accountScope)

        fun read(mark: String?, layout: String?, reduced: Boolean) =
            AssistantLook(
                AgentMark.entries.firstOrNull { it.name == mark } ?: AgentMark.Bloom,
                ChatLayout.entries.firstOrNull { it.name == layout } ?: ChatLayout.Flow,
                reduced,
            )
    }
}

data class AssistantActivity(
    val answer: String,
    val steps: List<Obj>,
    val attention: List<Obj>,
    val summary: String,
    val live: Boolean,
    val warning: Boolean,
)

private val attentionStates = setOf("pending", "unknown")
private val activeStates = setOf("queued", "running")
private val toolStates = setOf("tool", "tool_stream")

fun toolStateLabel(state: String) =
    when (state) {
        "queued" -> tr("排队中")
        "running" -> tr("生成中")
        "completed" -> tr("已完成")
        "failed" -> tr("未完成")
        "interrupted" -> tr("已中断")
        "canceled" -> tr("已停止")
        "denied" -> tr("已拒绝")
        "pending",
        "awaiting_approval" -> tr("等待审批")
        "approved" -> tr("已允许")
        "proposed" -> tr("准备调用")
        "executing" -> tr("进行中")
        "expired" -> tr("已过期")
        "unknown" -> tr("结果待核对")
        else -> tr("待核对")
    }

fun activityTitle(step: Obj): String {
    val name = step.str("name")
    return when (step.str("kind")) {
        "reasoning" -> tr("思考摘要")
        "text" -> tr("过程说明")
        "tool_stream" -> tr("准备工具")
        else ->
            toolLabel(step.child("preview").str("label"), name).ifEmpty {
                when (name) {
                    "kb_read_blocks" -> tr("文档段落")
                    "kb_document_links" -> tr("双向链接")
                    "kb_list_templates" -> tr("空间模板")
                    "kb_preview_template" -> tr("预览文字")
                    "assistant_propose_paragraphs" -> tr("逐段修改")
                    "kb_search" -> tr("搜索知识库")
                    "kb_read_document" -> tr("阅读资料")
                    "kb_read_article" -> tr("阅读文章")
                    "todo_list_items" -> tr("查看待办")
                    "calendar_events" -> tr("查看日程")
                    "finance_list_books" -> tr("查看账本")
                    "finance_list_transactions" -> tr("查看交易")
                    "finance_statistics" -> tr("查询账本统计")
                    "web_search" -> tr("搜索网页")
                    "web_fetch" -> tr("读取网页")
                    else -> name.ifBlank { tr("工具调用") }
                }
            }
    }
}

// Only the server's preview, progress and counts are visible before opening a tool.
// A partial JSON argument stream is not a call or a result.
fun activityDetail(step: Obj): String {
    if (step.str("kind") != "tool") return ""
    val result = step.child("result")
    if (step.str("state") == "completed") {
        if (result.bool("truncated")) return tr("仅返回部分结果")
        val items = result["items"] as? JsonArray
        if (items != null)
            return tr("返回 {0} 项", items.size) + if (result.bool("has_more")) tr("，还有更多") else ""
    }
    if (step.str("state") == "executing") {
        val progress = step.child("progress")
        val value = progress.str("progress")
        val amount =
            if (value.isNotEmpty() && progress.int("total") > 0) "$value / ${progress.int("total")}"
            else value
        val details = listOf(progress.str("message"), amount).filter { it.isNotBlank() }
        if (details.isNotEmpty()) return details.joinToString(" · ")
    }
    val targets = step.child("preview").items("targets")
    return if (targets.size > 1) tr("{0} 个对象", targets.size)
    else targets.firstOrNull()?.str("title").orEmpty()
}

fun describeActivity(run: Obj, paused: Boolean = false): AssistantActivity {
    val blocks = run.items("blocks")
    val state = run.str("state")
    fun round(block: Obj) = block.str("key").substringBefore(':').toIntOrNull()
    val last = blocks.mapNotNull(::round).maxOrNull()
    val hasTool = blocks.any { round(it) == last && it.str("kind") in toolStates }
    val (answers, rest) =
        blocks.partition {
            it.str("kind") == "text" && (round(it) == null || (round(it) == last && !hasTool))
        }
    val tools = blocks.filter { it.str("kind") == "tool" }
    val (attention, steps) =
        rest
            .filter {
                it.str("kind") in toolStates || it.str("kind") in listOf("reasoning", "text")
            }
            .partition { it.str("kind") == "tool" && it.str("state") in attentionStates }
    val pending = state == "awaiting_approval" || attention.any { it.str("state") == "pending" }
    val unknown = attention.any { it.str("state") == "unknown" }
    val failed = tools.count { it.str("state") == "failed" }
    val executing = tools.filter { it.str("state") == "executing" }
    val live = state in activeStates && !unknown && !pending && !paused
    val summary =
        when {
            unknown -> tr("结果待核对")
            pending -> tr("等待你的确认")
            state !in activeStates -> {
                val calls = tools.count { it.str("state") in listOf("completed", "failed") }
                buildList {
                        if (state != "completed") add(toolStateLabel(state))
                        if (calls > 0) add(tr("{0} 次工具调用", calls))
                        else if (steps.isNotEmpty()) add(tr("执行过程"))
                        if (failed > 0) add(tr("{0} 次失败", failed))
                    }
                    .joinToString(" · ")
                    .ifEmpty { toolStateLabel(state) }
            }
            paused -> tr("接收已暂停")
            run.child("context_info").str("state") == "compacting" ||
                run.child("context").str("state") == "compacting" -> tr("正在整理上下文")
            executing.size > 1 -> tr("正在同时调用 {0} 个工具", executing.size)
            executing.isNotEmpty() ->
                toolLabel(
                        executing.first().child("preview").str("label"),
                        executing.first().str("name"),
                    )
                    .ifBlank { tr("正在调用工具") }
            tools.any { it.str("state") == "approved" } -> tr("已允许，等待执行")
            state == "queued" -> tr("正在准备")
            answers.isNotEmpty() -> tr("正在回复")
            blocks.lastOrNull()?.str("kind") == "tool_stream" ||
                tools.lastOrNull()?.str("state") == "proposed" -> tr("正在准备工具")
            blocks.lastOrNull()?.str("kind") == "reasoning" -> tr("正在思考")
            tools.isNotEmpty() -> tr("正在整理结果")
            else -> tr("正在处理")
        }
    return AssistantActivity(
        answers.joinToString("\n\n") { it.str("text") },
        steps,
        attention,
        summary,
        live,
        unknown || pending || failed > 0 || state in listOf("failed", "interrupted"),
    )
}
