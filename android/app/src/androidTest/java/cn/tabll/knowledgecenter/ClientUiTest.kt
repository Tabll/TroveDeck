package cn.tabll.knowledgecenter

import android.view.View
import android.view.ViewGroup
import android.webkit.WebView
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import cn.tabll.knowledgecenter.core.*
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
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
            w.documents.article = null
            w.documents.editor = null
            w.speech.dispose()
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
                    w.documents.saveStatus.startsWith("草稿已保存")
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
        compose.runOnIdle { w.page = "凭据保险库" }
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
