package cn.tabll.knowledgecenter.core

import java.time.Instant
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class DocumentRetrievalTest {
    private val selected = obj(
        "library_id" to "one", "document_id" to "doc", "revision" to "r1", "chunk_id" to "c2",
        "source_path" to "private/path.md", "text" to "body", "match_reasons" to listOf("vector", "text"),
    )
    private val previous = selected.with("chunk_id" to "c1")

    @Test
    fun queriesUseJsonBodiesWithoutMutationReceipts() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = Api(debug = true)
            api.configureUnauthenticated(server.url("/").toString())
            for (action in listOf("kb_search", "kb_list_documents")) {
                val payload = obj("query" to "private query")
                server.enqueue(MockResponse().setBody("{}"))
                api.query(action, payload)
                val request = server.takeRequest()
                assertEquals("POST", request.method)
                assertEquals("/api/v1/query/$action", request.path)
                assertEquals(payload.toString(), request.body.readUtf8())
                assertNull(request.getHeader("Idempotency-Key"))
            }
        }
    }

    @Test
    fun filtersAreAppliedBeforeRankingAndTitleLookupHasItsOwnContract() {
        val query = DocumentSearch(
            term = "  CL-042  ", library = "one", mode = "exact", format = "sheet",
            label = " 售后 ", days = 7, ancestor = "root",
        )
        val payload = query.payload(Instant.parse("2026-12-01T12:00:00Z"))
        val filters = payload.child("filters")
        assertEquals("kb_search", query.action)
        assertEquals("CL-042", payload.str("query"))
        assertEquals("exact", payload.str("intent"))
        assertEquals(listOf("one"), payload.strings("library_ids"))
        assertEquals(listOf("xlsx", "csv"), filters.strings("formats"))
        assertEquals("root", filters.str("ancestor_id"))
        assertEquals(listOf("售后"), filters.strings("labels"))
        assertEquals("2026-11-24T12:00:00Z", filters.str("updated_since"))
        val titles = query.copy(mode = "title")
        assertEquals("kb_list_documents", titles.action)
        assertEquals("one", titles.payload().str("library_id"))
        assertEquals(20, titles.payload(offset = 20).int("offset"))
        assertNull(titles.payload()["intent"])
        assertNull(DocumentSearch(term = "any").payload()["library_ids"])
        assertFalse(DocumentSearch(term = "  ").active)
    }

    @Test
    fun groupsKeepTheTopHitAndSkipOtherScopesRevisionsAndDuplicateTitleRows() {
        val titles = listOf(
            obj("id" to "doc", "library_id" to "one"),
            obj("document_id" to "another", "library_id" to "one"),
        )
        val response = obj(
            "items" to listOf(
                selected.with("library_id" to "two", "document_id" to "leak"),
                selected, selected, previous, previous.with("revision" to "r2", "chunk_id" to "c3"),
            ),
            "title_matches" to titles,
        )
        val groups = DocumentSearch(library = "one").groups(response)
        assertEquals(listOf("doc", "another"), groups.map { it.first().id })
        assertEquals(listOf("c2", "c1"), groups.first().map { it.str("chunk_id") })
        assertEquals("", groups.last().first().str("chunk_id"))
    }

    @Test
    fun pinnedContextMustContainTheExpectedHitOnceAndOnlyItsRevision() {
        assertTrue(DocumentEvidence.originalUnavailable(ApiFailure(503, "source_offline", "")))
        assertTrue(DocumentEvidence.originalUnavailable(ApiFailure(404, "revision_not_found", "")))
        assertFalse(DocumentEvidence.originalUnavailable(ApiFailure(404, "not_found", "")))
        assertFalse(DocumentEvidence.originalUnavailable(ApiFailure(403, "source_offline", "")))
        assertEquals(
            obj("document_id" to "doc", "revision" to "r1", "chunk_id" to "c2", "neighbors" to 1),
            DocumentEvidence.request(selected),
        )
        val context = DocumentEvidence.checked(selected, obj("items" to listOf(previous, selected)))
        assertEquals(selected, context.selected)
        assertEquals(2, context.items.size)
        assertEquals(
            "https://kb.example.com/app/knowledge?id=doc&revision=r1&chunk=c2",
            context.link("https://kb.example.com/?q=private#secret"),
        )
        for (items in listOf(
            listOf(previous), listOf(selected, selected),
            listOf(previous.with("document_id" to "other"), selected),
            listOf(selected, previous.with("revision" to "r2")),
        )) assertThrows(IllegalArgumentException::class.java) {
            DocumentEvidence.checked(selected, obj("items" to items))
        }
        assertThrows(IllegalArgumentException::class.java) {
            DocumentEvidence.request(selected.with("revision" to null))
        }
    }

    @Test
    fun partialCoverageAndFreshnessCannotBeConfusedWithCurrentEvidence() {
        val result = obj(
            "coverage" to obj("total" to 7, "indexed" to 4, "stale" to 1, "unknown" to 1, "failed" to 2),
            "degraded" to true, "candidate_limit_reached" to true,
        )
        assertEquals(6, DocumentSearch.notices(result).size)
        assertEquals("原件已有新版", DocumentEvidence.freshness(selected.with("freshness" to "stale")))
        assertEquals("原件版本未核实", DocumentEvidence.freshness(selected.with("freshness" to "unknown")))
        assertEquals("历史修订", DocumentEvidence.freshness(selected.with("is_active_revision" to false)))
        assertEquals("向量匹配 · 正文原词", DocumentEvidence.reasons(selected))
        val location = obj(
            "heading_path" to listOf("售后", "退款"), "row_start" to 3, "row_end" to 5, "chunk_position" to 36,
        )
        assertEquals("售后 › 退款 · 第 3–5 行 · 片段 36", DocumentEvidence.location(location))
    }
}
