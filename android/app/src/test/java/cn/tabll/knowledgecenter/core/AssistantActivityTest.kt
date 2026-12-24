package cn.tabll.knowledgecenter.core

import org.junit.Assert.*
import org.junit.Test

class AssistantActivityTest {
    private fun run(vararg blocks: Obj, state: String = "running") =
        obj("state" to state, "blocks" to blocks.toList())

    @Test
    fun usageDistinguishesMissingPartialAndZeroCounts() {
        val calls =
            listOf(
                obj("total_tokens" to 2, "input_tokens" to 1, "cache_read_tokens" to 0),
                obj("total_tokens" to 3, "input_tokens" to null, "cache_read_tokens" to 0),
            )
        assertEquals("5", usageTotal(calls, "total_tokens"))
        assertEquals("0", usageTotal(calls, "cache_read_tokens"))
        assertEquals("未完整报告", usageTotal(calls, "input_tokens"))
        assertEquals("未提供", usageTotal(calls, "output_tokens"))
    }

    @Test
    fun finalAnswerIsSeparateFromIntermediateText() {
        val activity =
            describeActivity(
                run(
                    obj("key" to "0:text", "kind" to "text", "text" to "intro"),
                    obj("key" to "0:tool:0", "kind" to "tool", "state" to "completed"),
                    obj("key" to "0:tool:1", "kind" to "tool", "state" to "failed"),
                    obj("key" to "1:text", "kind" to "text", "text" to "answer"),
                    state = "completed",
                )
            )
        assertEquals("answer", activity.answer)
        assertEquals(3, activity.steps.size)
        assertEquals("2 次工具调用 · 1 次失败", activity.summary)
        assertTrue(activity.warning)
        assertFalse(activity.live)
        assertEquals("old", describeActivity(run(obj("kind" to "text", "text" to "old"))).answer)
    }

    @Test
    fun pendingAndUnknownActionsAreNeverInsideTheCollapsibleList() {
        val tools = listOf("unknown", "pending").map { obj("kind" to "tool", "state" to it) }
        val activity = describeActivity(run(*tools.toTypedArray()))
        assertFalse(activity.live)
        assertEquals(tools, activity.attention)
        assertTrue(activity.steps.isEmpty())
        assertEquals("结果待核对", activity.summary)
        assertEquals("等待你的确认", describeActivity(run(tools.last())).summary)
        assertFalse(describeActivity(run(), paused = true).live)
    }

    @Test
    fun progressKeepsZeroAndDistinguishesPartialResults() {
        val item =
            obj(
                "kind" to "tool",
                "state" to "executing",
                "preview" to obj("label" to "查看账本"),
                "progress" to obj("message" to "正在读取", "progress" to 0, "total" to 7),
            )
        assertEquals("正在读取 · 0 / 7", activityDetail(item))
        assertEquals("查看账本", describeActivity(run(item)).summary)
        assertEquals("正在同时调用 2 个工具", describeActivity(run(item, item)).summary)
        val done = item.with("state" to "completed")
        assertEquals("仅返回部分结果", activityDetail(done.with("result" to obj("truncated" to true))))
        assertEquals(
            "返回 0 项，还有更多",
            activityDetail(
                done.with("result" to obj("items" to emptyList<Obj>(), "has_more" to true))
            ),
        )
    }

    @Test
    fun streamingArgumentsAreNotExposedInTitles() {
        val partial = obj("kind" to "tool_stream", "text" to "private test input")
        assertEquals("准备工具", activityTitle(partial))
        assertEquals("", activityDetail(partial))
        assertEquals("正在准备工具", describeActivity(run(partial)).summary)
    }

    @Test
    fun preferencesAreScopedAndUnknownFutureChoicesUseDefaults() {
        val key = AssistantLook.key("one|account")
        assertFalse(key.contains("account"))
        assertEquals(key, AssistantLook.key("one|account"))
        assertNotEquals(key, AssistantLook.key("two|account"))
        assertEquals(AssistantLook(), AssistantLook.read("other", null, false))
        val saved = AssistantLook.read("Wave", "Desk", true)
        assertEquals(AgentMark.Wave, saved.mark)
        assertEquals(ChatLayout.Desk, saved.layout)
        assertTrue(saved.reduced)
    }

    @Test
    fun readableWidthIsRequiredForSideBySideDetails() {
        assertFalse(ChatLayout.Desk.showsColumn(420f, 1f))
        assertTrue(ChatLayout.Desk.showsColumn(900f, 1f))
        assertFalse(ChatLayout.Desk.showsColumn(900f, 1.8f))
        assertFalse(ChatLayout.Quiet.showsColumn(1000f, 1f))
    }

    @Test
    fun sourceChangesInvalidateOldTargetsAndPreserveOrder() {
        fun sources(seq: Int, entries: List<Obj>) =
            obj("seq" to seq, "kind" to "sources", "payload" to obj("items" to entries))
        val first = obj("id" to "first", "available" to true, "title" to "original")
        val other = obj("id" to "other", "available" to true)
        val initial = applyEvent(run(), sources(1, listOf(first, other)))
        val unavailable = obj("id" to "first", "available" to false)
        val last = applyEvent(initial, sources(2, listOf(unavailable)))
        assertEquals(listOf(unavailable, other), last.items("sources"))
        assertEquals("", last.items("sources").first().str("title"))
    }
}
