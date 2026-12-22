package cn.tabll.knowledgecenter.core

import java.io.ByteArrayInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class CoreTest {
    @Test
    fun ssePreservesUtf8MultilineAndCrLf() {
        val frames = mutableListOf<SseFrame>()
        SseReader()
            .read(
                ByteArrayInputStream(
                    "\uFEFF: heartbeat\r\nid: 7\r\nevent: delta\r\ndata: 你好\r\ndata: 世界\r\n\r\n"
                        .toByteArray()
                ),
                frames::add,
            )
        assertEquals(listOf(SseFrame("7", "delta", "你好\n世界")), frames)
    }

    @Test
    fun sseDropsIncompleteTrailingEvent() {
        val frames = mutableListOf<SseFrame>()
        SseReader()
            .read(
                ByteArrayInputStream("data: complete\n\ndata: partial".toByteArray()),
                frames::add,
            )
        assertEquals(listOf(SseFrame(null, "message", "complete")), frames)
    }

    @Test
    fun sseSupportsCrOnlyAndIgnoresNulId() {
        val frames = mutableListOf<SseFrame>()
        SseReader()
            .read(
                ByteArrayInputStream("id: 9\rdata: a\r\rid: bad\u0000\rdata: b\r\r".toByteArray()),
                frames::add,
            )
        assertEquals(listOf("9", "9"), frames.map { it.id })
    }

    @Test
    fun sseRejectsOversizedLine() {
        assertThrows(IllegalArgumentException::class.java) {
            SseReader(20).read(ByteArrayInputStream("data: ${"x".repeat(30)}\n\n".toByteArray())) {}
        }
    }

    @Test
    fun sseRejectsOversizedCombinedEvent() {
        assertThrows(IllegalArgumentException::class.java) {
            SseReader(20).read(
                ByteArrayInputStream("data: 123456789\ndata: 123456789\ndata: x\n\n".toByteArray())
            ) {}
        }
    }

    @Test
    fun sseRejectsBrokenUtf8() {
        assertThrows(java.nio.charset.CharacterCodingException::class.java) {
            SseReader().read(ByteArrayInputStream(byteArrayOf(0xff.toByte(), 10))) {}
        }
    }

    @Test
    fun duplicateEventsDoNotDuplicateText() {
        val event =
            obj(
                "seq" to 1,
                "kind" to "delta",
                "payload" to obj("key" to "message", "type" to "text", "delta" to "你好"),
            )
        val once = applyEvent(obj("event_seq" to 0), event)
        assertEquals(once, applyEvent(once, event))
        assertEquals("你好", once.items("blocks").single().str("text"))
    }

    @Test
    fun sequenceGapForcesSnapshot() {
        assertThrows(SequenceGap::class.java) { applyEvent(obj("event_seq" to 1), obj("seq" to 3)) }
    }

    @Test
    fun toolUpdateReplacesStreamPlaceholder() {
        val run =
            obj(
                "event_seq" to 1,
                "blocks" to
                    listOf(
                        obj("key" to "stream-a", "kind" to "tool_arguments", "text" to "{\"title\"")
                    ),
            )
        val updated =
            applyEvent(
                run,
                obj(
                    "seq" to 2,
                    "kind" to "tool",
                    "payload" to
                        obj(
                            "id" to "tool-1",
                            "state" to "awaiting_approval",
                            "preview" to obj("stream_key" to "stream-a"),
                        ),
                ),
            )
        assertEquals(1, updated.items("blocks").size)
        assertEquals("tool", updated.items("blocks").single().str("kind"))
    }

    @Test
    fun usageUnknownValuesRemainUnknown() {
        val run =
            applyEvent(
                obj("event_seq" to 0),
                obj(
                    "seq" to 1,
                    "kind" to "usage",
                    "payload" to
                        obj("id" to "usage1", "input_tokens" to null, "output_tokens" to 4),
                ),
            )
        assertEquals(
            kotlinx.serialization.json.JsonNull,
            run.items("usage").single()["input_tokens"],
        )
    }

    @Test
    fun sseMergesSourcesUpsertsArtifactsAndStoresContextInfoAndNotice() {
        var run = obj("event_seq" to 0)
        run =
            applyEvent(
                run,
                obj(
                    "seq" to 1,
                    "kind" to "sources",
                    "payload" to
                        obj("items" to listOf(obj("id" to "s1", "title" to "One", "available" to true))),
                ),
            )
        run =
            applyEvent(
                run,
                obj(
                    "seq" to 2,
                    "kind" to "sources",
                    "payload" to
                        obj(
                            "items" to
                                listOf(
                                    obj("id" to "s1", "title" to "One", "available" to false),
                                    obj("id" to "s2", "title" to "Two", "available" to true),
                                )
                        ),
                ),
            )
        run =
            applyEvent(
                run,
                obj(
                    "seq" to 3,
                    "kind" to "artifact",
                    "payload" to obj("id" to "a1", "state" to "proposed"),
                ),
            )
        run =
            applyEvent(
                run,
                obj(
                    "seq" to 4,
                    "kind" to "artifact",
                    "payload" to obj("id" to "a1", "state" to "adopted"),
                ),
            )
        run =
            applyEvent(
                run,
                obj(
                    "seq" to 5,
                    "kind" to "context",
                    "payload" to obj("state" to "compacted", "input_estimate" to 1234),
                ),
            )
        run =
            applyEvent(
                run,
                obj("seq" to 6, "kind" to "notice", "payload" to obj("message" to "图片预算提示")),
            )
        assertEquals(listOf("s1", "s2"), run.items("sources").map { it.id })
        assertFalse(run.items("sources")[0].bool("available"))
        assertEquals(1, run.items("artifacts").size)
        assertEquals("adopted", run.items("artifacts").single().str("state"))
        assertEquals(1234, run.child("context_info").int("input_estimate"))
        assertEquals("图片预算提示", run.str("notice"))
    }

    @Test
    fun moneyNeverUsesFloatingPoint() {
        assertEquals("100000000000000000.01", money("100000000000000000.01"))
        assertTrue(validAmount("0.01"))
        assertFalse(validAmount("0.001"))
        assertFalse(validAmount("-1"))
    }

    @Test
    fun serverRejectsCredentialAndQueryInjection() {
        for (url in
            listOf(
                "https://x:p@example.com",
                "https://example.com/path",
                "https://example.com/?key=a",
                "https://example.com/#x",
                "http://example.com",
            )) {
            assertThrows(IllegalArgumentException::class.java) { validateServer(url, true) }
        }
    }

    @Test
    fun releaseRefusesCleartextAndDebugAllowsOnlyLoopback() {
        assertEquals("https://example.com", validateServer(" https://example.com/ ", false))
        assertEquals("http://127.0.0.1:18066", validateServer("http://127.0.0.1:18066", true))
        assertThrows(IllegalArgumentException::class.java) {
            validateServer("http://127.0.0.1:18066", false)
        }
        assertThrows(IllegalArgumentException::class.java) {
            validateServer("http://192.168.1.10", true)
        }
    }

    @Test
    fun pcmConvertsStereo48kAndHandlesSplitFrames() {
        val pcm = ByteBuffer.allocate(48000 * 4).order(ByteOrder.LITTLE_ENDIAN)
        repeat(48000) {
            pcm.putShort(12000)
            pcm.putShort(-4000)
        }
        val converter = PcmConverter(48000, 2)
        val bytes = pcm.array()
        bytes.asList().chunked(777).forEach { converter.add(it.toByteArray()) }
        val clip = converter.finish()
        assertEquals(16000, clip.samples)
        assertEquals(1, clip.reserved)
        assertEquals(
            4000,
            ByteBuffer.wrap(clip.wav, 44, 2).order(ByteOrder.LITTLE_ENDIAN).short.toInt(),
        )
        assertArrayEquals(clip.wav, readPcmWav(clip.wav, 120)!!.wav)
    }

    @Test
    fun pcmRejectsOverQuotaAndIncompleteFrame() {
        assertThrows(IllegalArgumentException::class.java) {
            PcmConverter(16000, 1, 1).add(ByteArray(32002))
        }
        assertThrows(IllegalArgumentException::class.java) {
            PcmConverter(16000, 1).apply { add(ByteArray(4001)) }.finish()
        }
    }

    @Test
    fun pcmRejectsTooShortAndInvalidWav() {
        assertThrows(IllegalArgumentException::class.java) {
            PcmConverter(16000, 1).apply { add(ByteArray(100)) }.finish()
        }
        assertNull(readPcmWav("not a wav".toByteArray(), 120))
        val wav = PcmConverter(16000, 1).apply { add(ByteArray(3200)) }.finish().wav
        wav[20] = 3
        assertThrows(IllegalArgumentException::class.java) { readPcmWav(wav, 120) }
    }

    @Test
    fun unknownPostRetainsKeyAndNeverAutomaticallyRetries() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = Api(debug = true)
            api.configureUnauthenticated(server.url("/").toString())
            server.enqueue(
                MockResponse()
                    .setResponseCode(503)
                    .setBody("{\"error\":{\"code\":\"temporarily_unavailable\"}}")
            )
            try {
                api.command("synthetic", obj("value" to 1))
                fail()
            } catch (_: ApiFailure) {}
            assertEquals(1, server.requestCount)
            val first = server.takeRequest()
            server.enqueue(MockResponse().setBody("{\"id\":\"once\"}"))
            api.command("synthetic", obj("value" to 1))
            assertEquals(
                first.getHeader("Idempotency-Key"),
                server.takeRequest().getHeader("Idempotency-Key"),
            )
            server.enqueue(MockResponse().setBody("{}"))
            api.command("synthetic", obj("value" to 1))
            assertNotEquals(
                first.getHeader("Idempotency-Key"),
                server.takeRequest().getHeader("Idempotency-Key"),
            )
        }
    }

    @Test
    fun malformedSuccessRetainsMutationKey() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = Api(debug = true)
            api.configureUnauthenticated(server.url("/").toString())
            server.enqueue(MockResponse().setBody("truncated"))
            try {
                api.command("synthetic", obj())
                fail()
            } catch (_: IOException) {}
            val key = server.takeRequest().getHeader("Idempotency-Key")
            server.enqueue(MockResponse().setBody("{}"))
            api.command("synthetic", obj())
            assertEquals(key, server.takeRequest().getHeader("Idempotency-Key"))
        }
    }

    @Test
    fun authHeadersAndRedirectIsolation() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = Api(debug = true)
            server.enqueue(
                MockResponse()
                    .addHeader("Set-Cookie", "kc_session=synthetic; HttpOnly; Path=/")
                    .setBody("{\"csrf_token\":\"synthetic-csrf\"}")
            )
            server.enqueue(MockResponse().setBody("{\"user_id\":\"synthetic\"}"))
            api.login(server.url("/").toString(), "user", "password")
            server.takeRequest()
            val me = server.takeRequest()
            assertEquals("kc_session=synthetic", me.getHeader("Cookie"))
            assertEquals("synthetic-csrf", me.getHeader("X-CSRF-Token"))
            assertEquals(server.url("/").toString().removeSuffix("/"), me.getHeader("Origin"))
            server.enqueue(
                MockResponse()
                    .setResponseCode(302)
                    .addHeader("Location", "https://untrusted.invalid/")
            )
            try {
                api.call("anything")
                fail()
            } catch (e: ApiFailure) {
                assertEquals("redirect_rejected", e.code)
            }
            assertEquals(3, server.requestCount)
        }
    }

    @Test
    fun sseResumeSendsOnlyGetAndCursor() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = Api(debug = true)
            api.configureUnauthenticated(server.url("/").toString())
            server.enqueue(
                MockResponse()
                    .setHeader("Content-Type", "text/event-stream")
                    .setBody(
                        "id: 4\ndata: {\"seq\":4,\"kind\":\"status\",\"payload\":{\"state\":\"completed\"}}\n\n"
                    )
            )
            assertEquals(4, api.events("synthetic", 3).toList().single().int("seq"))
            val request = server.takeRequest()
            assertEquals("GET", request.method)
            assertEquals("3", request.getHeader("Last-Event-ID"))
            assertTrue(request.path!!.endsWith("?after=3"))
        }
    }

    @Test
    fun safeReadRecoversFromClosedConnection() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val api = Api(debug = true)
            api.configureUnauthenticated(server.url("/").toString())
            server.enqueue(
                MockResponse()
                    .setSocketPolicy(okhttp3.mockwebserver.SocketPolicy.DISCONNECT_AT_START)
            )
            server.enqueue(MockResponse().setBody("{\"recovered\":true}"))
            assertTrue(api.call("synthetic").bool("recovered"))
            assertEquals(2, server.requestCount)
        }
    }
}
