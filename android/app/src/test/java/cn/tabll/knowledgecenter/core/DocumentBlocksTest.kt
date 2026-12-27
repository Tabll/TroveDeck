package cn.tabll.knowledgecenter.core

import java.util.UUID
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class DocumentBlocksTest {
    private val document = UUID.randomUUID().toString()
    private val block = UUID.randomUUID().toString()
    private val doc = obj("id" to document, "lifecycle_version" to 7, "content_hash" to "h", "search_enabled" to true)
    private val row = obj("block_id" to block, "document_id" to document, "editable" to true, "text" to "private")

    @Test
    fun canonicalLinkUsesTypedIdsAndEscapesMarkdownAsText() {
        val link = PageReference(document, block, true)
        assertEquals(link, PageReference.parse(link.path))
        val (changed, caret) = PageLinkInsertion("原文", link).insert("🙂改这里。", "markdown", 2, 5)
        assertEquals("🙂[原文](" + link.path + ")。", changed)
        assertEquals(changed.length - 1, caret)
        assertEquals(PageReference(document), PageReference.parse("/app/knowledge?id=$document"))
        listOf("https://example.org" + link.path, link.path + "&token=a", link.path + "#x",
            "/app/knowledge?id=$document&embed=1", "javascript:alert(1)").forEach { assertNull(PageReference.parse(it)) }
        assertThrows(IllegalArgumentException::class.java) { PageReference(document, null, true) }
        assertEquals("[\\[t\\] a](${link.path})", link.insertion("[t]\na", "markdown"))
        assertNotEquals(PageLinkInsertion("a", link).id, PageLinkInsertion("a", link).id)
    }

    @Test
    fun runCarriesSelectedIdsAndBaselineOnly() {
        fun request(rows: List<Obj>, ask: Boolean = false) = DocumentBlocks.request(doc, rows, "m", "  edit ", ask)
        assertEquals(
            obj("document_id" to document, "expected_version" to 7, "expected_hash" to "h", "block_ids" to listOf(block),
                "connection_id" to "m", "instruction" to "edit", "ask_only" to false),
            request(listOf(row)),
        )
        listOf(emptyList(), listOf(row, row), listOf(row.with("document_id" to "other")),
            listOf(row.with("editable" to false)), List(21) { row.with("block_id" to UUID.randomUUID().toString()) }
        ).forEach { assertThrows(IllegalArgumentException::class.java) { request(it) } }
        assertTrue(request(listOf(row.with("editable" to false)), true).bool("ask_only"))
    }

    @Test
    fun onlyExplicitSelectionCanCreateDraftAndStaleProposalCanBeRejected() {
        val artifact = obj("kind" to "paragraphs", "state" to "proposed", "version" to 2, "fingerprint" to "proof",
            "payload" to obj("changes" to listOf(obj(), obj()), "library_id" to "lib"))
        assertEquals(
            obj("operation" to "paragraphs", "selected" to listOf(1), "confirmed" to true,
                "library_id" to "lib", "fingerprint" to "proof", "expected_version" to 2),
            DocumentBlocks.decision(artifact, setOf(1)),
        )
        for (selected in listOf(emptySet(), setOf(2), setOf(-1))) {
            assertThrows(IllegalArgumentException::class.java) { DocumentBlocks.decision(artifact, selected) }
        }
        val stale = artifact.with("conflict" to "changed")
        assertThrows(IllegalArgumentException::class.java) { DocumentBlocks.decision(stale, setOf(1)) }
        val reject = DocumentBlocks.decision(stale, setOf(1), true)
        assertEquals("reject", reject.str("operation"))
        assertFalse(reject.containsKey("selected"))
        assertFalse(reject.bool("confirmed"))
    }

    @Test
    fun templateFieldsAreObjectsAndPrivateQueriesNeverUseUrls() = runBlocking {
        val values = DocumentBlocks.template(obj("id" to "t", "version" to 2), mapOf("姓名" to "<field>"))
        assertEquals(obj("template_id" to "t", "template_version" to 2, "values" to obj("姓名" to "<field>")), values)
        MockWebServer().use { server ->
            server.start()
            val api = Api(debug = true)
            api.configureUnauthenticated(server.url("/").toString())
            for (action in listOf("kb_read_blocks", "kb_preview_template", "kb_template_pages", "kb_paragraph_inbox")) {
                server.enqueue(MockResponse().setBody("{}"))
                api.query(action, values)
                val request = server.takeRequest()
                assertEquals("POST", request.method)
                assertEquals("/api/v1/query/$action", request.path)
                assertEquals(values.toString(), request.body.readUtf8())
            }
        }
    }
}
