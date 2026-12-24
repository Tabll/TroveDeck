package cn.tabll.knowledgecenter.core

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.longOrNull

fun usageTotal(calls: List<Obj>, key: String): String {
    if (calls.none { it[key] != null && it[key] != JsonNull }) return "未提供"
    var total = 0L
    for (call in calls) {
        val value = (call[key] as? JsonPrimitive)?.longOrNull ?: return "未完整报告"
        if (value < 0L || value > Long.MAX_VALUE - total) return "未完整报告"
        total += value
    }
    return total.toString()
}

enum class AgentMark(val title: String) {
    Bloom("绽放"),
    Orbit("星轨"),
    Wave("声波"),
}

enum class ChatLayout(val title: String) {
    Flow("对话"),
    Desk("分栏"),
    Quiet("专注");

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
        "queued" -> "排队中"
        "running" -> "生成中"
        "completed" -> "已完成"
        "failed" -> "未完成"
        "interrupted" -> "已中断"
        "canceled" -> "已停止"
        "denied" -> "已拒绝"
        "pending",
        "awaiting_approval" -> "等待审批"
        "approved" -> "已允许"
        "proposed" -> "准备调用"
        "executing" -> "进行中"
        "expired" -> "已过期"
        "unknown" -> "结果待核对"
        else -> "待核对"
    }

fun activityTitle(step: Obj): String {
    val name = step.str("name")
    return when (step.str("kind")) {
        "reasoning" -> "思考摘要"
        "text" -> "过程说明"
        "tool_stream" -> "准备工具"
        else ->
            step.child("preview").str("label").ifEmpty {
                when (name) {
                    "kb_search" -> "搜索知识库"
                    "kb_read_document" -> "阅读资料"
                    "kb_read_article" -> "阅读文章"
                    "todo_list_items" -> "查看待办"
                    "calendar_events" -> "查看日程"
                    "finance_list_books" -> "查看账本"
                    "finance_list_transactions" -> "查看交易"
                    "finance_statistics" -> "查询账本统计"
                    "web_search" -> "搜索网页"
                    "web_fetch" -> "读取网页"
                    else -> name.ifBlank { "工具调用" }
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
        if (result.bool("truncated")) return "仅返回部分结果"
        val items = result["items"] as? JsonArray
        if (items != null)
            return "返回 ${items.size} 项" + if (result.bool("has_more")) "，还有更多" else ""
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
    return if (targets.size > 1) "${targets.size} 个对象"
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
            unknown -> "结果待核对"
            pending -> "等待你的确认"
            state !in activeStates -> {
                val calls = tools.count { it.str("state") in listOf("completed", "failed") }
                buildList {
                        if (state != "completed") add(toolStateLabel(state))
                        if (calls > 0) add("$calls 次工具调用") else if (steps.isNotEmpty()) add("执行过程")
                        if (failed > 0) add("$failed 次失败")
                    }
                    .joinToString(" · ")
                    .ifEmpty { toolStateLabel(state) }
            }
            paused -> "接收已暂停"
            run.child("context_info").str("state") == "compacting" ||
                run.child("context").str("state") == "compacting" -> "正在整理上下文"
            executing.size > 1 -> "正在同时调用 ${executing.size} 个工具"
            executing.isNotEmpty() ->
                executing.first().child("preview").str("label").ifBlank { "正在调用工具" }
            tools.any { it.str("state") == "approved" } -> "已允许，等待执行"
            state == "queued" -> "正在准备"
            answers.isNotEmpty() -> "正在回复"
            blocks.lastOrNull()?.str("kind") == "tool_stream" ||
                tools.lastOrNull()?.str("state") == "proposed" -> "正在准备工具"
            blocks.lastOrNull()?.str("kind") == "reasoning" -> "正在思考"
            tools.isNotEmpty() -> "正在整理结果"
            else -> "正在处理"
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
