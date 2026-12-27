package cn.tabll.knowledgecenter

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import cn.tabll.knowledgecenter.core.*
import java.io.File
import java.util.UUID
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** Uses only the explicit Android preview (18066); never a production URL or credential. */
@RunWith(AndroidJUnit4::class)
class LiveIntegrationTest {
    companion object {
        private var sharedApi: Api? = null
    }

    private lateinit var api: Api
    private lateinit var user: Obj
    private var createdRun: String? = null

    @Before
    fun connect() = runBlocking {
        api =
            sharedApi ?: Api(PrivateStore(ApplicationProvider.getApplicationContext()), debug = true).also {
                val restored = it.restore()
                if (restored) require(it.server == "http://127.0.0.1:18066") { "Tests refuse a non-synthetic session" }
                else it.login("http://127.0.0.1:18066", "assistant-preview", "synthetic-assistant-password")
                sharedApi = it
            }
        user = api.call("auth/me")
        assertEquals("assistant-preview", user.str("username"))
        val active = api.call("assistant/conversations").child("active_run")
        if (active.id.isNotEmpty()) {
            val conversation = api.call("assistant/conversations/${active.str("conversation_id")}")
            if (conversation.str("title").startsWith("Android 验收"))
                api.call("assistant/runs/${active.id}/stop", "POST")
        }
    }

    @After
    fun stopOwnUnfinishedRun(): Unit = runBlocking {
        createdRun?.let { id ->
            val current = api.call("assistant/runs/$id")
            if (current.str("state") in setOf("queued", "running", "awaiting_approval"))
                api.call("assistant/runs/$id/stop", "POST")
        }
        Unit
    }

    private suspend fun model(): Obj =
        api.call("assistant/connections").items().first {
            it.str("kind") == "model" && it.bool("enabled")
        }

    private suspend fun run(prompt: String): Obj {
        val conversation = UUID.randomUUID().toString()
        api.call(
            "assistant/conversations",
            "POST",
            obj("id" to conversation, "title" to "Android 验收 · $prompt"),
        )
        return api.call(
                "assistant/runs",
                "POST",
                obj(
                    "conversation_id" to conversation,
                    "connection_id" to model().id,
                    "prompt" to prompt,
                    "modules" to listOf("knowledge", "todos"),
                ),
                idempotent = true,
            )
            .also { createdRun = it.id }
    }

    private suspend fun completed(id: String): Obj =
        withTimeout(25000) {
            while (true) {
                val run = api.call("assistant/runs/$id")
                if (run.str("state") !in setOf("queued", "running")) return@withTimeout run
                delay(150)
            }
            error("unreachable")
        }

    @Test
    fun documentBlocksLinksTemplatesAndSelectiveDraft(): Unit = runBlocking {
        org.junit.Assume.assumeTrue(InstrumentationRegistry.getArguments().getString("kcBlocks") == "true")
        val library = api.query("kb_list_libraries").items().first().id
        val title = "Android 段落 " + UUID.randomUUID().toString().take(7)
        suspend fun create(name: String, body: String) = api.command("kb_create_article",
            obj("library_id" to library, "title" to name, "body" to body))
        suspend fun publish(draft: Obj) = api.command("kb_publish_draft", obj("draft_id" to draft.id,
            "account_id" to user.str("user_id"), "expected_version" to draft.int("version"))).child("document")
        val target = create(title, "<h2>交付</h2><p>申请<strong>七天</strong>退货。</p><p>负责人 {{姓名}}</p>")
        val input = obj("document_id" to target.id, "with_blocks" to true)
        val current = api.query("kb_read_article", input)
        val blocks = api.query("kb_read_blocks", lifecycle(current)).items()
        assertEquals(3, blocks.size)
        assertTrue(current.str("body").contains(blocks[1].str("block_id")))
        val link = PageReference(target.id, blocks[1].str("block_id"), true)
        val peer = create("$title · 入口", "<p><a href=\"${link.path}\">查看</a></p>")
        val incoming = api.query("kb_document_links", obj("document_id" to target.id, "direction" to "incoming"))
        assertEquals(peer.id, incoming.items().single().str("document_id"))
        assertEquals(peer.id, api.query("kb_document_navigation", obj("document_id" to peer.id)).child("document").id)
        val template = api.command("kb_save_template", lifecycle(current).with("name" to title))
        val params = DocumentBlocks.template(template, mapOf("姓名" to "小李"))
        assertTrue(api.query("kb_preview_template", params).str("text").contains("负责人 小李"))
        val copy = api.command("kb_use_template", params.with("title" to "$title · 复用", "search_enabled" to false))
        val report = obj("template_id" to template.id, "field" to "姓名", "value" to "小李")
        assertEquals(0, api.query("kb_template_pages", report).int("total"))
        val published = publish(copy)
        assertEquals(published.id, api.query("kb_template_pages", report).items().single().str("document_id"))
        api.command("kb_archive_template", DocumentBlocks.template(template).with(
            "archived" to true, "expected_archived" to false))
        val connection = api.call("assistant/connections").items().first { it.str("name") == "Synthetic · Chat" }
        val body = DocumentBlocks.request(current, blocks.take(2), connection.id, "精简两段", false)
        val started = api.call("assistant/paragraph-runs", "POST", body, idempotent = true)
        createdRun = started.id
        val result = completed(started.id)
        assertEquals("completed", result.str("state"))
        val id = result.items("artifacts").single().id
        val artifact = api.call("assistant/artifacts/$id")
        assertEquals(2, artifact.child("payload").items("changes").size)
        val decision = DocumentBlocks.decision(artifact, setOf(1))
        val receipt = api.call("assistant/artifacts/$id/decision", "POST", decision, idempotent = true).child("receipt")
        val draft = api.query("article_read_draft", obj("draft_id" to receipt.str("draft_id"),
            "account_id" to user.str("user_id")))
        assertTrue(draft.str("body").contains("<strong>七天</strong>"))
        assertEquals(current.str("content_hash"), api.query("kb_read_article", input).str("content_hash"))
        val edited = publish(draft)
        val after = api.query("kb_read_blocks", lifecycle(edited)).items()
        assertEquals(blocks.map { it.str("block_id") }, after.map { it.str("block_id") })
        assertEquals(blocks[0].str("text"), after[0].str("text"))
        assertTrue(after[1].str("text").startsWith("合成建议"))
        val outgoing = api.query("kb_document_links", obj("document_id" to peer.id)).items().single()
        assertEquals(after[1].str("text"), outgoing.str("excerpt"))
        assertEquals(409, (runCatching { api.query("kb_read_blocks", lifecycle(current)) }.exceptionOrNull() as ApiFailure).status)
        for (doc in listOf(peer, edited, published)) api.command("kb_trash_document", lifecycle(doc))
    }

    @Test
    fun loginCapabilitiesAndAccountIsolation() = runBlocking {
        assertTrue(api.query("kb_list_libraries").items().isNotEmpty())
        assertTrue(
            api.call("membership").child("entitlement").child("plan").str("name").isNotBlank()
        )
        val doc = api.query("kb_list_documents").items().first()
        val other = Api(debug = true)
        other.login("http://127.0.0.1:18066", "assistant-member", "synthetic-member-password")
        try {
            other.query("kb_read_article", obj("document_id" to doc.id))
            fail("cross account read")
        } catch (e: ApiFailure) {
            assertTrue(e.status in setOf(403, 404))
        }
        other.call("auth/logout", "POST")
        try {
            other.call("auth/me")
            fail("revoked session")
        } catch (e: ApiFailure) {
            assertEquals(401, e.status)
        }
    }

    @Test
    fun retrievalKeepsThePinnedVersionAcrossPagesAndSourceUpdates() = runBlocking {
        org.junit.Assume.assumeTrue(
            "Requires the optional local long-document fixture",
            InstrumentationRegistry.getArguments().getString("kcRetrieval") == "true",
        )
        val query = DocumentSearch(term = "CL-042", mode = "exact", label = "售后", format = "html")
        val hit = query.groups(api.query(query.action, query.payload())).single().first()
        assertTrue(hit.child("location").int("chunk_position") > 30)
        val offline = InstrumentationRegistry.getArguments().getString("kcRetrievalOffline") == "true"
        val combined = query.copy(mode = "search")
        val ranked = api.query(combined.action, combined.payload())
        assertEquals(if (offline) "text-only" else "hybrid", ranked.str("mode"))
        assertEquals(offline, ranked.bool("degraded"))
        if (offline) assertTrue(DocumentSearch.notices(ranked).isNotEmpty())
        assertEquals(hit["chunk_id"], combined.groups(ranked).single().first()["chunk_id"])
        val result = api.query("kb_read_chunk", DocumentEvidence.request(hit))
        val evidence = DocumentEvidence.checked(hit, result)
        assertEquals(3, evidence.items.size)
        assertTrue(evidence.selected.str("text").contains("CL-042"))
        val original = api.query(
            "kb_read_article", obj("document_id" to hit.id, "revision" to hit["revision"]),
        )
        assertEquals(hit["revision"], original["revision"])
        assertTrue(original.str("body").contains("CL-042"))
        val policy = query.copy(term = "七个自然日", label = "", library = hit.str("library_id"))
        val old = policy.groups(api.query(policy.action, policy.payload())).single().first()
        assertEquals("stale", old.str("freshness"))
        val now = api.query("kb_read_article", obj("document_id" to old.id))
        assertTrue(now.str("body").contains("十个自然日"))
        assertFalse(now.str("body").contains("七个自然日"))
        val titles = DocumentSearch(term = "验收目录", mode = "title")
        val second = api.query(titles.action, titles.payload(offset = 20))
        assertEquals(21, second.int("total"))
        val last = titles.groups(second).single().first()
        assertEquals("验收目录 21", last.str("title"))
        assertFalse(last.bool("search_enabled"))
        assertNull(last["chunk_id"])
    }

    @Test
    fun draftsPublishConflictVersionRestoreAndTrash() = runBlocking {
        val library = api.query("kb_list_libraries").items().first().id
        val draftId = UUID.randomUUID().toString()
        var draft =
            obj(
                "draft_id" to draftId,
                "account_id" to user.str("user_id"),
                "expected_version" to 0,
                "library_id" to library,
                "title" to "Android 富文本验收 ${draftId.take(6)}",
                "body" to "<h2>合成验收</h2><p><strong>保留格式</strong>，自动保存。</p>",
                "format" to "html",
                "search_enabled" to false,
            )
        val saved = api.command("article_save_draft", draft)
        val restored =
            api.query(
                "article_read_draft",
                obj("draft_id" to draftId, "account_id" to user.str("user_id")),
            )
        assertTrue(restored.str("body").contains("<strong>"))
        try {
            api.command("article_save_draft", draft.with("body" to "<p>过期写入</p>"))
            fail("expected version required")
        } catch (e: ApiFailure) {
            assertEquals(409, e.status)
        }
        val published =
            api.command(
                    "kb_publish_draft",
                    obj(
                        "draft_id" to draftId,
                        "account_id" to user.str("user_id"),
                        "expected_version" to saved.int("version"),
                    ),
                )
                .child("document")
        val first = api.query("kb_read_article", obj("document_id" to published.id))
        assertFalse(first.bool("search_enabled"))
        val lookup = DocumentSearch(term = published.str("title"), library = library, mode = "title")
        assertEquals(published.id, lookup.groups(api.query(lookup.action, lookup.payload())).single().single().id)
        val excluded = lookup.copy(mode = "exact")
        assertTrue(excluded.groups(api.query(excluded.action, excluded.payload())).isEmpty())
        val originalVersion =
            api.query("kb_list_source_versions", obj("document_id" to first.id)).items().first().id
        draft =
            draft.with(
                "draft_id" to UUID.randomUUID().toString(),
                "document_id" to first.id,
                "expected_version" to 0,
                "base_hash" to first["content_hash"],
                "base_version" to first["lifecycle_version"],
                "body" to "<h2>第二版</h2><p>增加内容</p>",
            )
        val secondDraft = api.command("article_save_draft", draft)
        api.command(
            "kb_publish_draft",
            obj(
                "draft_id" to draft.str("draft_id"),
                "account_id" to user.str("user_id"),
                "expected_version" to secondDraft.int("version"),
            ),
        )
        val diff =
            api.query(
                "kb_compare_source_versions",
                obj("document_id" to first.id, "before" to originalVersion, "after" to "current"),
            )
        assertTrue(diff.bool("content_changed"))
        assertTrue(diff.items("blocks").any { it.str("kind") != "equal" })
        api.command(
            "kb_restore_source_version",
            lifecycle(diff.child("document"))
                .with("version_id" to originalVersion, "confirmed" to true),
        )
        val current = api.query("kb_read_article", obj("document_id" to first.id))
        assertEquals(first.str("body"), current.str("body"))
        api.command("kb_trash_document", lifecycle(current))
        val trashed = api.query("kb_list_trash").items().first { it.id == current.id }
        api.command("kb_restore_document", lifecycle(trashed))
        assertEquals(
            current.str("body"),
            api.query("kb_read_article", obj("document_id" to current.id)).str("body"),
        )
    }

    @Test
    fun sseDisconnectSnapshotAndReplayWithoutResending() = runBlocking {
        val submitted = run("请帮我整理一份简洁的周计划")
        val prefix = withTimeout(15000) { api.events(submitted.id, 0).take(2).toList() }
        assertTrue(prefix.isNotEmpty())
        var snapshot = api.call("assistant/runs/${submitted.id}")
        val cursor = snapshot.long("event_seq")
        api.events(submitted.id, cursor).collect { snapshot = applyEvent(snapshot, it) }
        val final = completed(submitted.id)
        assertEquals("completed", final.str("state"))
        assertTrue(
            final.items("blocks").any { it.str("kind") == "text" && it.str("text").isNotBlank() }
        )
        assertTrue(final.items("usage").isNotEmpty())
        val history = api.call("assistant/conversations/${submitted.str("conversation_id")}")
        assertEquals(1, history.items("runs").count { it.id == submitted.id })
    }

    @Test
    fun sensitiveToolDenialAndExplicitApproval() = runBlocking {
        var submitted = run("请创建清单")
        var pending = completed(submitted.id)
        assertEquals("awaiting_approval", pending.str("state"))
        var tool =
            pending.items("blocks").first {
                it.str("kind") == "tool" && it.str("state") == "pending"
            }
        api.call(
            "assistant/approvals/${tool.id}",
            "POST",
            obj("allow" to false, "fingerprint" to tool["fingerprint"]),
        )
        assertEquals("completed", completed(submitted.id).str("state"))
        submitted = run("请创建清单")
        pending = completed(submitted.id)
        assertEquals("awaiting_approval", pending.str("state"))
        tool =
            pending.items("blocks").first {
                it.str("kind") == "tool" && it.str("state") == "pending"
            }
        api.call(
            "assistant/approvals/${tool.id}",
            "POST",
            obj("allow" to true, "fingerprint" to tool["fingerprint"]),
        )
        val final = completed(submitted.id)
        assertEquals("completed", final.str("state"))
        assertTrue(
            final.items("blocks").any { it.str("kind") == "tool" && it.str("state") == "completed" }
        )
    }

    @Test
    fun speechResultReconciliationAndSingleBilling() = runBlocking {
        val connection =
            api.call("assistant/connections").items().first {
                it.str("kind") == "speech" && it.bool("enabled")
            }
        val clip = PcmConverter(16000, 1).apply { add(ByteArray(64000)) }.finish()
        val before = api.call("membership").child("speech").long("used")
        val id = UUID.randomUUID().toString()
        val params =
            mapOf(
                "connection_id" to connection.id,
                "version" to connection.int("version").toString(),
            )
        val first = api.upload("assistant/speech/$id", clip.wav, "audio/wav", params)
        assertEquals("settled", first.str("state"))
        assertTrue(first.str("text").isNotBlank())
        assertEquals(first.str("text"), api.call("assistant/speech/$id").str("text"))
        api.upload("assistant/speech/$id", clip.wav, "audio/wav", params)
        assertEquals(before + 2, api.call("membership").child("speech").long("used"))
        api.call("assistant/speech/$id/result", "DELETE")
        assertFalse(api.call("assistant/speech/$id").bool("result_available"))
    }

    @Test
    fun androidKeystoreEncryptsAndDetectsTampering() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val store = PrivateStore(context)
        val name = "instrumented-only-${UUID.randomUUID()}"
        val plain = "合成敏感内容".toByteArray()
        store.write(name, plain)
        assertArrayEquals(plain, store.read(name))
        val file = File(context.noBackupFilesDir, "private/${digest(name)}")
        val sealed = file.readBytes()
        assertFalse(sealed.toString(Charsets.UTF_8).contains("合成敏感内容"))
        sealed[sealed.lastIndex] = (sealed.last().toInt() xor 1).toByte()
        file.writeBytes(sealed)
        assertThrows(Exception::class.java) { store.read(name) }
        store.remove(name)
    }

    @Test
    fun imagesUploadReadAndRemoveReleaseDraftQuota() = runBlocking {
        val bitmap =
            android.graphics.Bitmap.createBitmap(64, 64, android.graphics.Bitmap.Config.ARGB_8888)
        bitmap.eraseColor(android.graphics.Color.rgb(46, 100, 84))
        val output = java.io.ByteArrayOutputStream()
        bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, output)
        bitmap.recycle()
        val id = UUID.randomUUID().toString()
        val image = api.upload("assistant/images/$id", output.toByteArray(), "image/png")
        assertEquals(id, image.id)
        val bytes = api.bytes("assistant/images/$id")
        assertNotNull(android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size))
        api.call("assistant/images/$id", "DELETE")
        try {
            api.bytes("assistant/images/$id")
            fail("deleted attachment")
        } catch (e: ApiFailure) {
            assertEquals(404, e.status)
        }
        Unit
    }

    @Test
    fun todoFinanceAndCalendarUseSharedBusinessRules() = runBlocking {
        val list = api.query("todo_list_lists").items().first()
        val item =
            api.command(
                "todo_create_item",
                obj(
                    "list_id" to list.id,
                    "title" to "Android 业务验收",
                    "assignee_type" to "human",
                    "due_date" to "2026-11-17",
                ),
            )
        val done =
            api.command(
                "todo_set_status",
                obj(
                    "item_id" to item.id,
                    "expected_version" to item.int("version"),
                    "status" to "done",
                ),
            )
        assertEquals("done", done.str("status"))
        val book = api.query("finance_list_books").items().first()
        val account =
            api.command(
                "finance_create_account",
                obj(
                    "book_id" to book.id,
                    "name" to "Android 精确金额 ${UUID.randomUUID().toString().take(6)}",
                    "opening_date" to "2026-11-17",
                    "opening_balance" to "0.00",
                ),
            )
        val entry =
            api.command(
                "finance_create_entry",
                obj(
                    "book_id" to book.id,
                    "account_id" to account.id,
                    "kind" to "income",
                    "amount" to "0.01",
                    "currency" to "CNY",
                    "category" to "合成验收",
                    "business_date" to "2026-11-17",
                ),
            )
        assertEquals("0.01", entry.str("amount"))
        val latest = api.query("finance_list_accounts").items().first { it.id == account.id }
        assertEquals("0.01", latest.str("balance"))
        val calendar =
            api.query(
                "calendar_events",
                obj(
                    "start_date" to "2026-11-17",
                    "end_date" to "2026-11-18",
                    "timezone" to "Asia/Shanghai",
                ),
            )
        assertTrue(calendar.items().isNotEmpty())
    }

    @Test
    fun nativeAudioRecordProducesCanonicalWav() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        androidx.test.platform.app.InstrumentationRegistry.getInstrumentation()
            .uiAutomation
            .grantRuntimePermission(context.packageName, android.Manifest.permission.RECORD_AUDIO)
        androidx.test.core.app.ActivityScenario.launch(MainActivity::class.java).use {
            val audio = AudioEngine(context)
            try {
                val clip = withTimeout(8000) { audio.record(1) {} }
                assertEquals(16000, clip.samples)
                assertEquals(32044, clip.wav.size)
                assertEquals(1, readPcmWav(clip.wav, 1)!!.reserved)
            } finally {
                audio.stop()
            }
        }
    }
}
