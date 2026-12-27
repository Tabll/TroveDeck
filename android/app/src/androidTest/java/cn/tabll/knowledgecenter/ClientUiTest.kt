package cn.tabll.knowledgecenter

import android.view.View
import android.view.ViewGroup
import android.webkit.WebView
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.dp
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import cn.tabll.knowledgecenter.core.*
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CompletableDeferred
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ClientUiTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val w
        get() = compose.activity.workspace

    @Before
    fun login() {
        compose.waitUntil(15000) { !w.restoring }
        if (w.user == null) compose.onNodeWithText("进入本机合成预览").performClick()
        compose.waitUntil(15000) { w.user != null && w.busy == 0 }
        assertEquals("http://127.0.0.1:18066", w.api.server)
        compose.runOnIdle {
            w.page = ""
            w.documents.closeArticle()
            w.documents.editor = null
            w.speech.dispose()
        }
    }

    // Screenshots are opt-in, stay in the debug app's private cache and require the local fixture.
    private fun capture(name: String) {
        if (InstrumentationRegistry.getArguments().getString("kcWorkspaceShots") != "true") return
        compose.waitForIdle()
        val runner = InstrumentationRegistry.getInstrumentation()
        val device = UiDevice.getInstance(runner)
        check(w.synthetic && w.user?.str("username") == "assistant-preview")
        check(device.currentPackageName == runner.targetContext.packageName)
        check(device.takeScreenshot(java.io.File(runner.targetContext.cacheDir, "trove-$name.png")))
    }

    private fun selectLayout(title: String) {
        compose.onNodeWithTag("assistant.options").performClick()
        compose.onNodeWithText(title).performClick().assertIsSelected()
        compose.onNodeWithTag("options.done").performClick()
    }

    @Test
    fun languagePreservesSettingsRouteAndChatDraft() {
        val original = LanguagePreference.current
        val draft = "登录 {0} · Keep this draft"
        val account = w.accountScope
        try {
            compose.runOnIdle {
                w.assistant.newConversation()
                w.assistant.draft = draft
                w.tab = 2
                w.page = "settings"
            }
            compose.onNodeWithTag("settings.language.en").performScrollTo().performClick()
            compose.onNodeWithText("Interface language").assertIsDisplayed()
            capture("language-settings-en")
            compose.runOnIdle {
                assertEquals("settings", w.page)
                assertEquals(account, w.accountScope)
                LanguagePreference.restore(compose.activity)
                assertEquals(InterfaceLanguage.English, LanguagePreference.current)
                assertEquals("Incorrect username or password.", serviceText("用户名或密码不正确"))
                assertEquals("Create task list", toolLabel("创建待办清单", "todo_create_list"))
                assertEquals("Web search · 登录", toolLabel("网页搜索 · 登录", "web_search"))
                assertEquals(draft, serviceText(draft))
                w.page = ""
            }
            compose.onNodeWithText("Plan my day").assertIsDisplayed()
            compose.onNodeWithContentDescription("Send message").assertIsDisplayed()
            assertEquals(draft, w.assistant.draft)
            capture("language-chat-en")
            compose.runOnIdle { w.page = "settings" }
            compose.onNodeWithTag("settings.language.zh-CN").performScrollTo().performClick()
            compose.onNodeWithText("界面语言").assertIsDisplayed()
            assertEquals("创建待办清单", toolLabel("创建待办清单", "todo_create_list"))
            assertEquals(account, w.accountScope)
            assertEquals(draft, w.assistant.draft)
        } finally {
            compose.runOnIdle {
                LanguagePreference.select(compose.activity, original)
                w.page = ""
                w.assistant.draft = ""
            }
        }
    }

    @Test
    fun localMotionPreviewKeepsDraftAcrossLayouts() {
        compose.runOnIdle {
            w.assistant.newConversation()
            w.tab = 0
        }
        compose.onNodeWithTag("home.assistant").assertIsDisplayed()
        capture("home")
        compose.onNodeWithTag("home.assistant").performClick()
        selectLayout("对话")
        compose.onNodeWithText("安排今天的待办").assertIsDisplayed()
        capture("assistant")
        compose.runOnIdle { w.assistant.draft = "保留这段文字" }
        compose.onNodeWithText("安排今天的待办").performClick()
        compose.waitUntil(5000) { w.assistant.draft.startsWith("保留这段文字\n请查看我的待办") }
        val draft = w.assistant.draft
        compose.onNodeWithTag("assistant.motion").performClick()
        compose.onNodeWithTag("motion.Bloom").assertIsDisplayed().performClick()
        capture("motion")
        for (mark in AgentMark.entries) {
            compose.onNodeWithTag("motion." + mark.name).performClick().assertIsSelected()
        }
        compose.onNodeWithText("本地预览 · 不调用模型或工具").assertIsDisplayed()
        // Large text layouts also spell out each completed tool's status.
        fun stage(label: String) =
            compose.onNode(
                hasText(label) and SemanticsMatcher.keyIsDefined(SemanticsProperties.Selected)
            )
        val buttons = stage("调用工具")
        val top = buttons.fetchSemanticsNode().boundsInWindow.top
        for (phase in listOf("思考中", "已完成", "调用工具")) {
            stage(phase).performClick().assertIsSelected()
            compose.waitForIdle()
            assertEquals(
                "Phase controls moved after selecting $phase",
                top,
                buttons.fetchSemanticsNode().boundsInWindow.top,
                1f,
            )
        }
        val reduced = compose.onNodeWithTag("motion.reduced")
        if (
            reduced.fetchSemanticsNode().config[SemanticsProperties.ToggleableState] ==
                androidx.compose.ui.state.ToggleableState.Off
        )
            reduced.performClick()
        reduced.assertIsOn()
        compose.onNodeWithTag("motion.done").performClick()
        selectLayout("专注")
        selectLayout("分栏")
        compose.onNodeWithTag("assistant.motion").performClick()
        compose.onNodeWithTag("motion.Wave").assertIsSelected()
        reduced.assertIsOn().performClick().assertIsOff()
        compose.onNodeWithTag("motion.Bloom").performClick()
        compose.onNodeWithTag("motion.done").performClick()
        selectLayout("对话")
        compose.runOnIdle {
            assertEquals(draft, w.assistant.draft)
            assertTrue(w.assistant.runs.isEmpty())
            assertFalse(w.assistant.sending)
            w.assistant.draft = ""
        }
    }

    @Test
    fun finishedStepsCollapseButUncertainActionsStayVisible() {
        val tool =
            obj(
                "kind" to "tool",
                "key" to "0:tool:0",
                "state" to "completed",
                "name" to "kb_search",
                "result" to obj("items" to listOf(obj(), obj())),
            )
        val answer = obj("key" to "1:text", "kind" to "text", "text" to "找到了两份笔记。")
        val run =
            obj(
                "id" to "synthetic-trace",
                "usage" to
                    listOf(
                        obj("total_tokens" to 2, "input_tokens" to 1, "cache_read_tokens" to 0),
                        obj("total_tokens" to 3, "cache_read_tokens" to 0),
                    ),
                "state" to "completed",
                "prompt" to "整理最近的设计笔记",
                "blocks" to listOf(tool, answer),
            )
        compose.runOnIdle {
            w.tab = 2
            w.assistant.newConversation()
            w.assistant.runs = listOf(run)
        }
        selectLayout("对话")
        compose.onNodeWithText("搜索知识库").assertDoesNotExist()
        compose.onNodeWithTag("assistant.trace").performClick()
        compose.onNodeWithText("搜索知识库").assertIsDisplayed()
        capture("trace")
        compose.onNodeWithContentDescription("Token 用量").performClick()
        compose.onNodeWithText("未完整报告").assertIsDisplayed()
        compose.onAllNodesWithText("未提供").assertCountEquals(3)
        compose.onNodeWithText("0").assertIsDisplayed()
        compose.onNodeWithText("5").assertIsDisplayed()
        UiDevice.getInstance(InstrumentationRegistry.getInstrumentation()).pressBack()
        compose.waitUntil(5000) {
            compose.onAllNodesWithText("未完整报告").fetchSemanticsNodes().isEmpty()
        }
        compose.onNodeWithTag("assistant.trace").performClick()
        selectLayout("分栏")
        compose.onNodeWithTag("assistant.trace").performClick()
        compose.onNodeWithText("本轮详情").assertIsDisplayed()
        compose.onNodeWithText("搜索知识库").assertIsDisplayed()
        val panel = compose.onNodeWithText("本轮详情")
        if (compose.onAllNodesWithTag("inspector.done").fetchSemanticsNodes().isNotEmpty()) {
            assertNotEquals(
                "true",
                InstrumentationRegistry.getArguments().getString("kcRequireSplit"),
            )
            capture("inspector")
            compose.onNodeWithTag("inspector.done").performClick()
        } else {
            val messages =
                compose.onNodeWithTag("assistant.messages").fetchSemanticsNode().boundsInWindow
            assertTrue(
                "Inspector must be beside the messages",
                panel.fetchSemanticsNode().boundsInWindow.left >= messages.right,
            )
            compose.onNodeWithTag("inspector.column").assertWidthIsAtLeast(319.dp)
            val heading =
                compose.onNodeWithText("搜索知识库", useUnmergedTree = true).getUnclippedBoundsInRoot()
            val fontScale = compose.activity.resources.configuration.fontScale
            assertTrue(
                "Short tool names should fit on one line",
                heading.bottom - heading.top <= (28 * fontScale).dp,
            )
            capture("split")
        }
        selectLayout("专注")
        compose.runOnIdle {
            val uncertain =
                obj(
                    "kind" to "tool",
                    "key" to "1:tool:0",
                    "state" to "unknown",
                    "name" to "todo_create",
                    "preview" to obj("label" to "新建待办"),
                )
            w.assistant.runs =
                listOf(run.with("state" to "interrupted", "blocks" to listOf(tool, uncertain)))
        }
        compose.onNodeWithText("操作结果待核对").assertIsDisplayed()
        compose.onNodeWithText("允许本次操作").assertDoesNotExist()
        compose.onNodeWithText("搜索知识库").assertDoesNotExist()
        selectLayout("对话")
        compose.runOnIdle { w.assistant.newConversation() }
    }

    @Test
    fun switchWeeksAndReturnTodayWithoutChangingTheAccount() {
        val today = java.time.LocalDate.now(java.time.ZoneId.of(w.timezone))
        val next = today.plusWeeks(1)
        compose.runOnIdle { w.tab = 0 }
        compose.onNodeWithContentDescription("日历").performClick()
        compose.onNodeWithTag("calendar.$today").assertIsSelected()
        compose.onNodeWithContentDescription("下一周").performClick()
        compose.onNodeWithTag("calendar.$next").assertIsSelected()
        compose.onNodeWithContentDescription("上一周").performClick()
        compose.onNodeWithContentDescription("上一周").performClick()
        compose.onNodeWithText("今天").performClick()
        compose.onNodeWithTag("calendar.$today").assertIsSelected()
        compose.waitUntil(8000) {
            compose.onAllNodesWithTag("calendar.loading").fetchSemanticsNodes().isEmpty()
        }
        compose.onNodeWithText("重新加载这一天").assertDoesNotExist()
        capture("calendar")
        compose.onNodeWithContentDescription("返回").performClick()
        compose.onNodeWithTag("home.assistant").assertIsDisplayed()
    }

    @Test
    fun searchOpensOnlyVerifiedExcerptsAndMakesCurrentVersionExplicit() {
        org.junit.Assume.assumeTrue(
            "Requires the optional local long-document fixture",
            InstrumentationRegistry.getArguments().getString("kcRetrieval") == "true",
        )
        compose.runOnIdle { w.tab = 1 }
        compose.onNodeWithContentDescription("查找方式").performClick()
        compose.onNodeWithText("综合搜索").performClick()
        compose.onNodeWithText("按原词找").performClick()
        compose.onNodeWithText("按标签筛选").performTextInput("售后")
        compose.onNodeWithText("完成").performClick()
        compose.onNodeWithText("搜索文章与想法").performTextInput("CL-042")
        compose.waitUntil(15000) {
            compose.onAllNodesWithText("收件与退款进度").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText("另一空间的手册").assertDoesNotExist()
        compose.onNodeWithText("收件与退款进度").performScrollTo().performClick()
        compose.waitUntil(15000) { w.documents.evidence != null }
        compose.onNodeWithTag("documents.pinned").assertIsDisplayed()
        compose.onNodeWithText("编辑文章").assertDoesNotExist()
        compose.onNodeWithContentDescription("移入回收站").assertDoesNotExist()
        compose.onNodeWithText("查看上下文").performScrollTo().performClick()
        compose.onNodeWithText("核对前文。").assertExists()
        compose.onNodeWithText("核对后文。").assertExists()
        capture("documents-pinned")
        compose.onNodeWithText("打开当前文档").performScrollTo().performClick()
        compose.waitUntil(15000) { w.documents.article != null && w.documents.evidence == null }
        compose.onNodeWithText("编辑文章").assertExists()
        compose.onNodeWithContentDescription("搜索本页及子页").performClick()
        compose.waitUntil(5000) { w.documents.search.ancestor.isNotEmpty() }
        assertEquals("CL-042", w.documents.search.term)
    }

    @Test
    fun titlePaginationRemainsSeparateFromBodyRetrieval() {
        org.junit.Assume.assumeTrue(
            "Requires the optional local long-document fixture",
            InstrumentationRegistry.getArguments().getString("kcRetrieval") == "true",
        )
        compose.runOnIdle { w.tab = 1 }
        compose.onNodeWithContentDescription("查找方式").performClick()
        compose.onNodeWithText("综合搜索").performClick()
        compose.onNodeWithText("仅标题").performClick()
        compose.onNodeWithText("完成").performClick()
        compose.onNodeWithText("搜索文章与想法").performTextInput("验收目录")
        compose.waitUntil(10000) {
            compose.onAllNodesWithText("验收目录 01").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithTag("documents.list").performScrollToNode(hasText("下一页"))
        compose.onNodeWithText("下一页").performClick()
        compose.waitUntil(10000) {
            compose.onAllNodesWithText("验收目录 21").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText("验收目录 21").performScrollTo().performClick()
        compose.waitUntil(10000) { w.documents.article != null }
        assertFalse(w.documents.article!!.bool("search_enabled"))
        assertNull(w.documents.evidence)
    }

    @Test
    fun workspaceListsRespondToFilteringAndDarkMode() {
        val user = w.user!!
        check(w.synthetic && user.str("username") == "assistant-preview")
        val initial = user.str("theme_mode")
        fun setMode(mode: String) {
            if (w.user?.str("theme_mode") == mode) return
            val save = compose.runOnIdle { w.appearance(user.str("theme_color"), mode) }
            compose.waitUntil(20000) { save.isCompleted }
            compose.runOnIdle {
                assertEquals(
                    "Theme save failed, error displayed: " + (w.error != null),
                    mode,
                    w.user?.str("theme_mode"),
                )
            }
        }
        try {
            compose.runOnIdle { w.tab = 3 }
            compose.onNodeWithText("我的清单").assertIsDisplayed()
            capture("todos")
            compose.onNodeWithText("已完成").performClick().assertIsSelected()
            compose.onNodeWithText("筛选已加载的待办").performTextInput("synthetic-missing-title-4912")
            compose.onNodeWithText("没有匹配的待办").assertExists()
            compose.onNodeWithContentDescription("清空筛选").performClick()
            compose.onNodeWithText("待处理").performClick().assertIsSelected()
            compose.runOnIdle { w.tab = 1 }
            compose.onNodeWithText("我的资料").assertIsDisplayed()
            capture("documents")
            compose.runOnIdle { w.tab = 4 }
            compose.onNodeWithContentDescription("记一笔").assertIsDisplayed()
            capture("ledger")
            setMode("dark")
            compose.runOnIdle {
                w.tab = 2
                w.assistant.newConversation()
            }
            compose.onNodeWithTag("assistant.motion").assertIsDisplayed().performClick()
            compose.onNodeWithTag("motion.Orbit").performClick().assertIsSelected()
            capture("dark")
            compose.onNodeWithTag("motion.Bloom").performClick()
            compose.onNodeWithTag("motion.done").performClick()
        } finally {
            setMode(initial)
        }
    }

    @Test
    fun approvalShowsRiskTargetAndAllDifferencesBeforeDecision() {
        val changes =
            (1..13).map {
                obj("kind" to "replace", "before" to listOf("旧内容$it"), "after" to listOf("新内容$it"))
            }
        val pending =
            obj(
                "id" to "synthetic-only",
                "kind" to "tool",
                "state" to "pending",
                "name" to "kb_update_article",
                "preview" to
                    obj(
                        "label" to "修改文章",
                        "targets" to listOf(obj("title" to "设计系统笔记")),
                        "risk" to "将覆盖当前版本。",
                        "diff" to obj("blocks" to changes),
                    ),
                "arguments" to obj("title" to "设计系统笔记"),
            )
        val run =
            obj(
                "id" to "synthetic",
                "state" to "awaiting_approval",
                "prompt" to "修订这份笔记",
                "blocks" to listOf(pending),
            )
        compose.runOnIdle {
            w.tab = 2
            w.assistant.newConversation()
            w.assistant.runs = listOf(run)
        }
        compose.onNodeWithText("将覆盖当前版本。").assertIsDisplayed()
        compose.onNodeWithText("• 设计系统笔记").assertIsDisplayed()
        compose.onNodeWithText("允许本次操作").assertIsDisplayed()
        capture("approval")
        compose.onNodeWithText("查看修改差异").performClick()
        compose.onNodeWithText("+ 新内容13").assertExists()
        compose.runOnIdle {
            val purge =
                pending.with("name" to "kb_purge_document", "preview" to obj("label" to "彻底删除"))
            w.assistant.runs = listOf(run.with("blocks" to listOf(purge)))
        }
        compose.onNodeWithText("允许彻底删除").assertExists()
        compose.onNodeWithText("允许本次操作").assertDoesNotExist()
        compose.runOnIdle { w.assistant.newConversation() }
    }

    @Test
    fun slowImageSelectionCannotSendOrReplaceAnotherDraft() {
        val a = w.assistant
        val previousModel = a.modelId
        val data = CompletableDeferred<ByteArray>()
        val expected = compose.runOnIdle {
            w.tab = 2
            a.newConversation()
            a.modelId = a.models.first { it.bool("supports_images") }.id
            a.draft = "Draft with a photo"
            a.ticket
        }
        val upload = compose.runOnIdle { a.addImage(expected) { data.await() } }
        try {
            compose.waitUntil(5000) { a.changingAttachments }
            compose.onNodeWithContentDescription("发送消息").assertIsNotEnabled()
            compose.onNodeWithContentDescription("新对话").assertIsNotEnabled()
            compose.onNodeWithContentDescription("对话记录").assertIsNotEnabled()
            compose.runOnIdle { a.newConversation() }
            assertEquals(expected, a.ticket)
            val bitmap =
                android.graphics.Bitmap.createBitmap(
                    64,
                    64,
                    android.graphics.Bitmap.Config.ARGB_8888,
                )
            val stream = java.io.ByteArrayOutputStream()
            bitmap.compress(android.graphics.Bitmap.CompressFormat.JPEG, 90, stream)
            bitmap.recycle()
            data.complete(stream.toByteArray())
            compose.waitUntil(15000) { upload.isCompleted }
            assertEquals(1, a.images.size)
            compose.onNodeWithContentDescription("移除图片").assertIsEnabled().performClick()
            compose.waitUntil(15000) { !a.changingAttachments && a.images.isEmpty() }
            assertEquals("Draft with a photo", a.draft)
            assertTrue(a.runs.isEmpty())
            compose.runOnIdle { a.newConversation() }
            val stale = compose.runOnIdle {
                a.addImage(expected) { error("Stale picker read the photo") }
            }
            compose.waitUntil(5000) { stale.isCompleted }
            assertNull(w.error)
            assertTrue(a.images.isEmpty())
        } finally {
            data.cancel()
            compose.runOnIdle {
                a.modelId = previousModel
                a.draft = ""
            }
        }
    }

    @Test
    fun liveApprovalRemainsActionableInQuietLayoutAndDenialResumesTheSameRun() {
        check(w.synthetic && w.user?.str("username") == "assistant-preview")
        val a = w.assistant
        compose.runOnIdle {
            w.tab = 2
            check(a.active == null)
            a.newConversation()
            a.draft = "请创建清单"
        }
        selectLayout("专注")
        compose.onNodeWithContentDescription("发送消息").performClick()
        compose.waitUntil(15000) { a.runs.size == 1 && a.conversation != null }
        val request = a.runs.single().id
        try {
            compose.waitUntil(25000) { a.active?.str("state") == "awaiting_approval" }
            compose.onNodeWithText("需要你的审批").assertIsDisplayed()
            compose.onNodeWithText("拒绝").assertIsEnabled()
            capture("review")
            compose.onNodeWithText("查看具体操作").performClick()
            compose.onNodeWithText("收起具体操作").assertExists().performClick()
            compose.onNodeWithText("拒绝").performClick()
            compose.waitUntil(25000) { a.runs.lastOrNull()?.str("state") == "completed" }
            val run = a.runs.single()
            assertEquals(request, run.id)
            assertTrue(run.items("blocks").any { it.str("state") == "denied" })
            assertTrue(describeActivity(run).answer.isNotEmpty())
            compose.onNodeWithText("允许本次操作").assertDoesNotExist()
            compose.onNodeWithTag("assistant.trace").performClick()
            compose.onNodeWithText("已拒绝").assertExists()
            capture("after-review")
        } finally {
            if (a.active?.id == request) {
                val stop = compose.runOnIdle { a.stop() }
                compose.waitUntil(15000) { stop.isCompleted }
            }
            selectLayout("对话")
            compose.runOnIdle { a.newConversation() }
        }
    }

    private fun webview(view: View): WebView? {
        if (view is WebView) return view
        if (view is ViewGroup)
            for (i in 0 until view.childCount) webview(view.getChildAt(i))?.let {
                return it
            }
        return null
    }

    private fun evaluate(script: String): String {
        val latch = CountDownLatch(1)
        var result = ""
        compose.runOnIdle {
            val web = checkNotNull(webview(compose.activity.window.decorView))
            web.evaluateJavascript(script) {
                result = it
                latch.countDown()
            }
        }
        assertTrue("WebView callback", latch.await(5, TimeUnit.SECONDS))
        return result
    }

    @Test
    fun landscapeComposerKeepsSendReachableWithTheKeyboardOpen() {
        val device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        try {
            compose.runOnIdle {
                w.tab = 2
                w.assistant.newConversation()
            }
            device.setOrientationLeft()
            compose.waitUntil(8000) {
                compose.onAllNodesWithContentDescription("账本").fetchSemanticsNodes().isNotEmpty()
            }
            compose.onNodeWithTag("assistant.prompt").performClick().performTextInput("Keep draft")
            // Hardware keyboards have no IME insets. The controls must work in either case.
            compose.waitForIdle()
            val keyboard = compose.onAllNodesWithContentDescription("收起键盘")
            if (InstrumentationRegistry.getArguments().getString("kcRequireIme") == "true") {
                compose.waitUntil(8000) {
                    keyboard.fetchSemanticsNodes().isNotEmpty() &&
                        compose.runOnIdle {
                            ViewCompat.getRootWindowInsets(compose.activity.window.decorView)
                                ?.getInsets(WindowInsetsCompat.Type.ime())
                                ?.bottom
                                ?.let { it > 0 } == true
                        }
                }
                device.waitForIdle()
            }
            val visible = keyboard.fetchSemanticsNodes().isNotEmpty()
            if (visible) capture("keyboard")
            compose.onNodeWithTag("assistant.prompt").assertIsDisplayed()
            val send =
                compose
                    .onNodeWithContentDescription("发送消息")
                    .assertIsDisplayed()
                    .assertIsEnabled()
                    .assertHeightIsAtLeast(48.dp)
                    .assertWidthIsAtLeast(48.dp)
            if (visible) {
                val bounds = send.fetchSemanticsNode().boundsInWindow
                compose.runOnIdle {
                    val view = compose.activity.window.decorView
                    val ime =
                        checkNotNull(ViewCompat.getRootWindowInsets(view))
                            .getInsets(WindowInsetsCompat.Type.ime())
                    assertTrue(
                        "Full send target must be visible",
                        bounds.height >= 48 * view.resources.displayMetrics.density - 1,
                    )
                    assertTrue(
                        "Send must clear the soft keyboard",
                        bounds.bottom <= view.height - ime.bottom + 1,
                    )
                }
                keyboard[0].performClick()
            }
            device.setOrientationNatural()
            compose.waitUntil(8000) {
                compose.onAllNodesWithText("工作台").fetchSemanticsNodes().isNotEmpty()
            }
            compose.onNodeWithTag("assistant.prompt").assertTextContains("Keep draft")
            compose.runOnIdle {
                assertTrue(w.assistant.runs.isEmpty())
                w.assistant.draft = ""
            }
        } finally {
            device.setOrientationNatural()
            device.unfreezeRotation()
        }
    }

    @Test
    fun landscapeNavigationKeepsTheLastDestinationReachable() {
        val device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        try {
            device.setOrientationLeft()
            compose.waitUntil(5000) {
                compose.onAllNodesWithContentDescription("账本").fetchSemanticsNodes().isNotEmpty()
            }
            compose.onNodeWithContentDescription("账本").assertIsDisplayed().performClick()
            compose.onNodeWithContentDescription("记一笔").assertIsDisplayed()
            compose.onNodeWithContentDescription("助手").performClick()
            compose.onNodeWithContentDescription("发送消息").assertIsDisplayed()
        } finally {
            device.setOrientationNatural()
            device.unfreezeRotation()
        }
    }

    @Test
    fun unfinishedFormsCanContinueEditingOrBeExplicitlyDiscarded() {
        compose.runOnIdle { w.tab = 3 }
        compose.onNodeWithContentDescription("新建待办").performClick()
        compose.onNodeWithText("待办标题").performTextInput("Keep this unsubmitted task")
        compose.onNodeWithText("取消").performClick()
        compose.onNodeWithText("放弃未提交的待办？").assertIsDisplayed()
        compose.onNodeWithText("取消").performClick()
        compose.onNodeWithText("Keep this unsubmitted task").assertIsDisplayed()
        compose.onNodeWithText("取消").performClick()
        compose.onNodeWithText("确认").performClick()
        compose.onNodeWithText("待办标题").assertDoesNotExist()
        compose.runOnIdle { w.tab = 4 }
        compose.onNodeWithContentDescription("记一笔").performClick()
        compose.onNodeWithText("金额").performTextInput("12.34")
        compose.onNodeWithText("取消").performClick()
        compose.onNodeWithText("放弃未提交的账目？").assertIsDisplayed()
        compose.onNodeWithText("取消").performClick()
        compose.onNodeWithText("12.34").assertIsDisplayed()
        compose.onNodeWithText("取消").performClick()
        compose.onNodeWithText("确认").performClick()
        compose.onNodeWithText("金额").assertDoesNotExist()
    }

    @Test
    fun conversationDraftsStaySeparateAndStreamingDoesNotStealReadingPosition() {
        // A fresh synthetic preview has no history. Do not depend on the
        // integration suite having created a conversation before this test.
        val historyId = java.util.UUID.randomUUID().toString()
        compose.runOnIdle {
            w.tab = 2
            w.assistant.newConversation()
            w.assistant.draft = "Draft for a new conversation"
            w.task {
                w.api.call(
                    "assistant/conversations",
                    "POST",
                    obj("id" to historyId, "title" to "Android 验收 · 对话草稿"),
                )
                w.assistant.history()
            }
        }
        compose.waitUntil(10000) {
            w.busy == 0 && w.assistant.conversations.any { it.id == historyId }
        }
        compose.runOnIdle { w.assistant.open(historyId) }
        compose.waitUntil(10000) { w.busy == 0 }
        assertNotEquals("Draft for a new conversation", w.assistant.draft)
        compose.runOnIdle {
            w.assistant.draft = "Draft for history"
            w.assistant.newConversation()
        }
        assertEquals("Draft for a new conversation", w.assistant.draft)
        compose.runOnIdle { w.assistant.open(historyId) }
        compose.waitUntil(10000) { w.busy == 0 }
        assertEquals("Draft for history", w.assistant.draft)
        compose.runOnIdle {
            w.assistant.runs =
                (1..8).map { number ->
                    obj(
                        "id" to "synthetic-ui-$number",
                        "prompt" to "Question $number",
                        "state" to "completed",
                        "blocks" to
                            listOf(
                                obj(
                                    "kind" to "text",
                                    "text" to "A long synthetic response.\n\n".repeat(12),
                                )
                            ),
                        "event_seq" to 1,
                    )
                }
        }
        compose.waitForIdle()
        compose.onNodeWithTag("assistant.messages").performTouchInput { swipeDown() }
        compose.waitUntil(10000) {
            compose.onAllNodesWithTag("assistant.latest").fetchSemanticsNodes().isNotEmpty()
        }
        compose.runOnIdle {
            val last = w.assistant.runs.last()
            w.assistant.replace(last.with("event_seq" to 2))
        }
        compose.onNodeWithTag("assistant.latest").assertIsDisplayed().performClick()
        compose.waitUntil(5000) {
            compose.onAllNodesWithTag("assistant.latest").fetchSemanticsNodes().isEmpty()
        }
        compose.runOnIdle { w.assistant.newConversation() }
    }

    @Test
    fun readingSurfaceFollowsSystemFontScaleAndBlocksRemoteResources() {
        compose.runOnIdle {
            w.tab = 1
            w.documents.article =
                obj(
                    "id" to "synthetic-font",
                    "title" to "Mobile typography",
                    "format" to "html",
                    "body" to
                        "<p>Readable content</p><table><tr><td>Column A</td><td>Column B</td></tr></table>",
                    "editable" to false,
                )
        }
        compose.waitUntil(10000) { webview(compose.activity.window.decorView) != null }
        compose.waitUntil(10000) {
            evaluate("document.body.textContent.includes('Readable content')") == "true"
        }
        assertEquals("true", evaluate("!!document.querySelector('.table-scroll[tabindex]')"))
        assertEquals(
            "true",
            evaluate("parseFloat(getComputedStyle(document.documentElement).fontSize)>=16"),
        )
        assertEquals(
            "true",
            evaluate(
                "document.querySelector('meta[http-equiv=\"Content-Security-Policy\"]').content.includes(\"connect-src 'none'\")"
            ),
        )
        compose.runOnIdle { w.documents.article = null }
    }

    @Test
    fun paragraphProposalCreatesOneDraftAndEditorCanInsertAnInternalLink() {
        org.junit.Assume.assumeTrue(InstrumentationRegistry.getArguments().getString("kcBlocks") == "true")
        val d = w.documents
        compose.runOnIdle {
            w.tab = 1
            d.open(d.items.first { it.str("title") == "季度回顾 · 改进计划" })
        }
        compose.waitUntil(15000) { d.article != null }
        val original = d.article!!.str("content_hash")
        compose.onNodeWithTag("article.blocks").performClick()
        compose.waitUntil(12000) { compose.onAllNodesWithContentDescription("选择第 2 段").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithContentDescription("选择第 2 段").performClick()
        compose.onNodeWithContentDescription("选择第 3 段").performClick()
        compose.onNodeWithText("交给助手 · 2 段").performClick()
        compose.onNodeWithTag("paragraph.instruction").performTextInput("Rewrite both paragraphs")
        compose.onNodeWithText("生成修改建议").performScrollTo().performClick()
        compose.waitUntil(30000) { compose.onAllNodesWithText("修改建议").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("修改建议").performScrollTo().performClick()
        compose.waitUntil(12000) { compose.onAllNodesWithTag("paragraph.review").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithTag("paragraph.accept.0").assertIsOff().performClick().assertIsOn()
        compose.onNodeWithTag("paragraph.accept.1").assertIsOff()
        compose.onNodeWithTag("paragraph.review").performScrollToNode(hasTestTag("paragraph.saveDraft"))
        compose.onNodeWithTag("paragraph.saveDraft").performClick()
        compose.waitUntil(15000) { d.editor != null && d.capture != null }
        val html = d.editor!!.str("body")
        assertTrue(html.contains("合成建议"))
        assertTrue(html.contains("负责人每周检查服务记录。"))
        assertTrue(html.contains("<strong>七天</strong>"))
        assertEquals(original, d.article!!.str("content_hash"))
        compose.onNodeWithTag("article.link").performClick()
        compose.waitUntil(12000) { compose.onAllNodesWithText("售后操作指南").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("售后操作指南").performClick()
        compose.waitUntil(15000) { d.editor?.str("body")?.contains("/app/knowledge?id=") == true && d.draftSynced }
        assertEquals("true", evaluate("!!document.querySelector('.tiptap a[href^=\"/app/knowledge?id=\"]')"))
        val id = d.editor!!.str("draft_id")
        compose.runOnIdle { d.closeEditor() }
        compose.waitUntil(15000) { d.editor == null && w.busy == 0 }
        assertNull(d.capture)
        compose.runOnIdle { d.openDraft(id) }
        compose.waitUntil(15000) { d.editor?.str("draft_id") == id && w.busy == 0 }
        assertTrue(d.editor!!.str("body").contains("售后操作指南"))
        // Close immediately, even before the next WebView has mounted.
        compose.runOnIdle { d.closeEditor() }
        compose.waitUntil(15000) { d.editor == null && w.busy == 0 }
        assertNull(d.capture)
    }

    @Test
    fun templatePreviewIsReadOnlyAndUsesNamedFields() {
        org.junit.Assume.assumeTrue(InstrumentationRegistry.getArguments().getString("kcBlocks") == "true")
        compose.runOnIdle { w.tab = 1 }
        compose.onNodeWithText("空间模板").performClick()
        compose.waitUntil(10000) { compose.onAllNodesWithText("项目简报").fetchSemanticsNodes().isNotEmpty() }
        compose.onAllNodesWithTag("template.use").onFirst().performClick()
        compose.onNodeWithTag("template.title").performTextInput("Preview QA")
        compose.onNodeWithText("项目").performTextInput("June")
        compose.onNodeWithText("负责人").performTextInput("Iris")
        compose.onNodeWithText("预览文字").performScrollTo().performClick()
        compose.waitUntil(10000) { compose.onAllNodesWithText("负责人 Iris", substring = true).fetchSemanticsNodes().isNotEmpty() }
        assertNull(w.documents.editor)
    }

    @Test
    fun richTextAutosaveLocalRecoveryAndPublish() {
        val title = "Android 界面编辑验收 " + java.util.UUID.randomUUID().toString().take(6)
        compose.runOnIdle {
            w.tab = 1
            w.documents.edit()
        }
        compose.onNodeWithText("文章标题").performTextInput(title)
        compose.waitUntil(10000) { webview(compose.activity.window.decorView) != null }
        var ready = false
        compose.waitUntil(10000) {
            ready = evaluate("!!document.querySelector('[contenteditable=true]')") == "true"
            ready
        }
        assertTrue(ready)
        evaluate(
            "document.querySelector('[contenteditable=true]').focus();document.execCommand('insertHTML',false,'<h2>原生编辑验收</h2><p><strong>保留粗体</strong>与正文。</p>');true"
        )
        try {
            compose.waitUntil(10000) {
                w.documents.editor?.str("body")?.contains("<strong>") == true &&
                    w.documents.draftSynced
            }
        } catch (e: Exception) {
            fail(
                "Synthetic editor state: ${w.documents.saveStatus}; ${w.documents.editor?.str("body")?.take(300)}"
            )
        }
        val id = w.documents.editor!!.str("draft_id")
        compose.onNodeWithContentDescription("保存草稿并返回").performClick()
        compose.waitUntil(10000) { w.documents.editor == null && w.busy == 0 }
        compose.onNodeWithText("草稿箱").performClick()
        compose.waitUntil(10000) {
            w.documents.localBuffers.any { it.child("editor").str("draft_id") == id }
        }
        compose.onNodeWithText("恢复本机草稿 · $title").performClick()
        compose.waitUntil(5000) { w.documents.editor != null }
        assertTrue(w.documents.editor!!.str("body").contains("<strong>"))
        // Wait for the newly created WebView to load the recovered document.
        compose.waitUntil(10000) {
            w.documents.capture != null &&
                evaluate("!!document.querySelector('[contenteditable=true] strong')") == "true"
        }
        compose.onNodeWithText("发布", useUnmergedTree = true).performClick()
        compose.onNodeWithText("确认", useUnmergedTree = true).performClick()
        compose.waitUntil(15000) {
            w.documents.editor == null && w.documents.article?.str("title") == title
        }
        assertTrue(w.documents.article!!.str("body").contains("<strong>"))
        assertTrue(w.documents.localBuffers.none { it.child("editor").str("draft_id") == id })
    }

    @Test
    fun speechPreviewConfirmationAndInsertDoesNotSend() {
        compose.runOnIdle {
            w.tab = 2
            w.assistant.newConversation()
            w.speech.open()
        }
        compose.waitUntil(15000) { w.speech.phase == "idle" && w.speech.enabled }
        compose.onNodeWithText("使用 2 秒合成音频").performClick()
        compose.onNodeWithText("识别为文字").performClick()
        assertTrue(w.speech.confirm)
        assertEquals("ready", w.speech.phase)
        compose.onNodeWithText("确认").performClick()
        compose.waitUntil(15000) { w.speech.phase == "result" }
        val text = w.speech.text
        assertTrue(text.isNotBlank())
        compose.onNodeWithText("插入输入框").performClick()
        compose.waitUntil(5000) { !w.speech.visible }
        assertEquals(text.trim(), w.assistant.draft)
        assertTrue(w.assistant.runs.isEmpty())
    }

    @Test
    fun richContentBlocksScriptsAndUntrustedNavigation() {
        compose.runOnIdle {
            w.tab = 1
            w.documents.edit()
            w.documents.change(
                "title" to "HTML 安全验收",
                "body" to
                    "<p>安全正文</p><script>window.injection=true</script><img src=\"https://untrusted.invalid/x.png\" onerror=\"window.injection=true\" />",
            )
        }
        compose.waitUntil(10000) { webview(compose.activity.window.decorView) != null }
        compose.waitUntil(10000) { evaluate("!!window.kc") == "true" }
        assertEquals("false", evaluate("window.injection===true"))
        assertEquals(
            "0",
            evaluate("document.querySelectorAll('#content script,#content [onerror]').length"),
        )
        assertEquals("false", evaluate("document.cookie.length>0"))
        val device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        device.pressBack()
        compose.runOnIdle { w.documents.closeEditor() }
        compose.waitUntil(10000) { w.documents.editor == null }
    }

    @Test
    fun deviceCredentialCancelSuccessAndBackgroundHide() {
        org.junit.Assume.assumeTrue(
            "Only the dedicated synthetic AVD has this PIN",
            InstrumentationRegistry.getArguments().getString("kcDeviceAuth") == "true",
        )
        val device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        org.junit.Assume.assumeTrue(
            device.executeShellCommand("getprop ro.boot.qemu.avd_name").trim() ==
                "KnowledgeCenter_API_36_1"
        )
        compose.runOnIdle { w.page = "vault" }
        compose.waitUntil(10000) { w.secrets.any { it.str("name") == "演示服务 · 合成凭据" } }
        compose.onNodeWithText("演示服务 · 合成凭据").performClick()
        assertNotNull(
            device.wait(Until.findObject(By.res("com.android.systemui", "lockPassword")), 5000)
        )
        device.pressBack()
        compose.waitUntil(5000) { device.currentPackageName == "cn.tabll.knowledgecenter.debug" }
        assertNull(w.revealed)
        compose.onNodeWithText("演示服务 · 合成凭据").performClick()
        val pin =
            checkNotNull(
                device.wait(Until.findObject(By.res("com.android.systemui", "lockPassword")), 5000)
            )
        pin.text = "246810"
        device.pressEnter()
        compose.waitUntil(10000) { w.revealed != null }
        assertEquals("demo-user", w.revealed!!.str("username"))
        compose.onNodeWithText("••••••••••••").assertExists()
        assertTrue(
            compose.activity.window.attributes.flags and
                android.view.WindowManager.LayoutParams.FLAG_SECURE != 0
        )
        device.pressHome()
        device.wait(Until.gone(By.pkg("cn.tabll.knowledgecenter.debug")), 5000)
        assertNull(w.revealed)
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        context.startActivity(
            context.packageManager
                .getLaunchIntentForPackage(context.packageName)!!
                .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        compose.waitUntil(5000) { w.foreground }
        assertNull(w.revealed)
    }

    @Test
    fun separateLocalDraftsSurviveSessionExpiry() {
        val prefix = "Android 本机恢复 " + java.util.UUID.randomUUID().toString().take(6)
        var first = ""
        var second = ""
        compose.runOnIdle {
            w.tab = 1
            w.documents.edit()
            w.documents.change("title" to "$prefix A", "body" to "<p>第一份未完成内容</p>")
            first = w.documents.editor!!.str("draft_id")
            w.documents.closeEditor()
        }
        compose.waitUntil(10000) { w.documents.editor == null && w.busy == 0 }
        compose.runOnIdle {
            w.documents.edit()
            w.documents.change("title" to "$prefix B", "body" to "<p>第二份未完成内容</p>")
            second = w.documents.editor!!.str("draft_id")
            w.documents.closeEditor()
        }
        compose.waitUntil(10000) { w.documents.editor == null && w.busy == 0 }
        assertTrue(
            w.documents.localBuffers
                .map { it.child("editor").str("draft_id") }
                .containsAll(listOf(first, second))
        )
        compose.runOnIdle { w.clear(preserveDrafts = true) }
        assertNull(w.user)
        compose.onNodeWithText("进入本机合成预览").performClick()
        compose.waitUntil(15000) { w.user != null && w.busy == 0 }
        compose.runOnIdle { w.task { w.documents.loadDrafts() } }
        compose.waitUntil(10000) { w.busy == 0 && w.documents.localBuffers.isNotEmpty() }
        val recovery =
            w.documents.localBuffers.first { it.child("editor").str("draft_id") == first }
        compose.runOnIdle { w.documents.recoverLocal(recovery) }
        assertTrue(w.documents.editor!!.str("body").contains("第一份未完成内容"))
        compose.runOnIdle { w.documents.closeEditor() }
        compose.waitUntil(10000) { w.documents.editor == null && w.busy == 0 }
    }
}
