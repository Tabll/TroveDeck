package cn.tabll.knowledgecenter.core

import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction

data class SseFrame(val id: String?, val event: String, val data: String)

/**
 * Bounded UTF-8 parsing; preserves blank lines, CR, LF, multi-data fields and heartbeat comments.
 */
class SseReader(private val limit: Int = 2 * 1024 * 1024) {
    fun read(input: InputStream, receive: (SseFrame) -> Unit) {
        val line = ByteArrayOutputStream()
        val data = StringBuilder()
        var id: String? = null
        var event = "message"
        var previousCR = false
        var first = true
        fun consume() {
            var value =
                Charsets.UTF_8.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .decode(ByteBuffer.wrap(line.toByteArray()))
                    .toString()
            line.reset()
            if (first) {
                value = value.removePrefix("\uFEFF")
                first = false
            }
            if (value.isEmpty()) {
                if (data.isNotEmpty()) receive(SseFrame(id, event, data.dropLast(1).toString()))
                data.clear()
                event = "message"
                return
            }
            if (value.startsWith(':')) return
            val field = value.substringBefore(':')
            val content = value.substringAfter(':', "").removePrefix(" ")
            when (field) {
                "data" -> {
                    require(data.length + content.length < limit) { tr("流事件超过限制") }
                    data.append(content).append('\n')
                }
                "id" -> if (!content.contains('\u0000')) id = content
                "event" -> event = content
            }
        }
        while (true) {
            val byte = input.read()
            if (byte < 0) break
            if (byte == 10 && previousCR) {
                previousCR = false
                continue
            }
            previousCR = byte == 13
            if (byte == 10 || byte == 13) consume()
            else {
                require(line.size() < limit) { tr("流数据行超过限制") }
                line.write(byte)
            }
        }
        // EOF without a blank line is an incomplete event; reconnect from the last applied
        // sequence.
    }
}

class SequenceGap : Exception(tr("事件序号不连续，需要重新读取快照"))

fun applyEvent(run: Obj, event: Obj): Obj {
    val seq = event.long("seq")
    val current = run.long("event_seq")
    if (seq <= current) return run
    if (seq != current + 1) throw SequenceGap()
    val payload = event.child("payload")
    val blocks = run.items("blocks").toMutableList()
    var result = run
    when (event.str("kind")) {
        "delta" -> {
            val index = blocks.indexOfFirst { it.str("key") == payload.str("key") }
            if (index < 0)
                blocks +=
                    obj(
                        "key" to payload["key"],
                        "kind" to payload["type"],
                        "text" to payload["delta"],
                    )
            else
                blocks[index] =
                    blocks[index].with("text" to blocks[index].str("text") + payload.str("delta"))
        }
        "tool" -> {
            val block =
                payload.with(
                    "kind" to "tool",
                    "key" to payload.child("preview").str("stream_key").ifEmpty { payload.id },
                )
            val index = blocks.indexOfFirst {
                it.str("key") == block.str("key") || (it.id.isNotEmpty() && it.id == block.id)
            }
            if (index < 0) blocks += block else blocks[index] = block
        }
        "status" -> result = result.with("state" to payload["state"], "error" to payload["error"])
        "usage" ->
            result =
                result.with(
                    "usage" to (run.items("usage").filterNot { it.id == payload.id } + payload)
                )
        "tool_progress" ->
            blocks
                .indexOfFirst { it.id == payload.id }
                .takeIf { it >= 0 }
                ?.let { blocks[it] = blocks[it].with("progress" to payload) }
        "context" -> result = result.with("context_info" to payload)
        "memory" -> result = result.with("memory_candidate" to payload)
        "notice" -> result = result.with("notice" to payload["message"])
        "sources" -> {
            val merged = LinkedHashMap<String, Obj>()
            run.items("sources").forEach { merged[it.id] = it }
            payload.items("items").forEach { merged[it.id] = it }
            result = result.with("sources" to merged.values.toList())
        }
        "artifact" -> {
            val items = run.items("artifacts").toMutableList()
            val index = items.indexOfFirst { it.id == payload.id }
            if (index < 0) items += payload else items[index] = payload
            result = result.with("artifacts" to items)
        }
    }
    return result.with("event_seq" to seq, "blocks" to blocks)
}
