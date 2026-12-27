package cn.tabll.knowledgecenter.core

import java.util.UUID
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** These are relative references. The selected server authenticates every navigation. */
data class PageReference(
    val document: String,
    val block: String? = null,
    val embedded: Boolean = false,
) {
    init {
        require(identifier.matches(document) && (block?.let(identifier::matches) ?: !embedded)) {
            tr("无效的段落链接")
        }
    }
    val path: String
        get() = "/app/knowledge?id=" + document + (block?.let { "&block=" + it } ?: "") +
            (if (embedded) "&embed=1" else "")

    fun insertion(label: String, format: String): String {
        if (format != "markdown") return "$label $path "
        val escaped = buildString {
            for (ch in label) {
                if (ch in "\\`*_[]<>") append('\\')
                append(if (ch in "\n\r") ' ' else ch)
            }
        }
        return "[$escaped]($path)"
    }

    companion object {
        val identifier = Regex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
        private val pattern = Regex(
            """/app/knowledge\?id=($identifier)(?:&block=($identifier)(&embed=1)?)?"""
        )
        fun parse(href: String): PageReference? {
            val groups = pattern.matchEntire(href)?.groups ?: return null
            return PageReference(groups[1]!!.value, groups[2]?.value, groups[3] != null)
        }
    }
}

data class PageLinkInsertion(val label: String, val reference: PageReference) {
    val id = UUID.randomUUID()
    val payload get() = obj("label" to label, "href" to reference.path)

    fun insert(body: String, format: String, start: Int, end: Int): Pair<String, Int> {
        require(start in 0..end && end <= body.length)
        val text = reference.insertion(label, format)
        return body.replaceRange(start, end, text) to (start + text.length)
    }
}

object DocumentBlocks {
    val privateQueries = setOf(
        "kb_search", "kb_document_links", "kb_read_blocks", "kb_list_templates",
        "kb_preview_template", "kb_template_pages", "kb_paragraph_inbox",
    )

    fun template(row: Obj, values: Map<String, String>? = null): Obj {
        val key = obj("template_id" to row.id, "template_version" to row.int("version"))
        return if (values == null) key
        else key.with("values" to JsonObject(values.mapValues { JsonPrimitive(it.value) }))
    }

    fun request(doc: Obj, blocks: List<Obj>, model: String, instruction: String, ask: Boolean): Obj {
        val ids = blocks.map { it.str("block_id") }
        val prompt = instruction.trim()
        require(
            ids.size in 1..20 && ids.toSet().size == ids.size &&
                ids.all(PageReference.identifier::matches) &&
                blocks.all { it.str("document_id") == doc.id && (ask || it.bool("editable")) } &&
                doc.bool("search_enabled") && model.isNotBlank() && prompt.isNotEmpty() &&
                prompt.codePointCount(0, prompt.length) <= 4000
        ) { tr("请检查段落、模型和要求。") }
        return lifecycle(doc).with(
            "block_ids" to ids, "connection_id" to model, "instruction" to prompt, "ask_only" to ask,
        )
    }

    fun decision(artifact: Obj, selected: Set<Int>, reject: Boolean = false): Obj {
        require(artifact.str("kind") == "paragraphs" && artifact.str("state") == "proposed") {
            tr("此提案已处理，请刷新。")
        }
        val result = obj(
            "fingerprint" to artifact.str("fingerprint"), "expected_version" to artifact.int("version"),
            "operation" to if (reject) "reject" else "paragraphs", "confirmed" to !reject,
        )
        if (reject) return result
        val payload = artifact.child("payload")
        require(
            selected.isNotEmpty() && artifact.str("conflict").isBlank() &&
                !artifact.bool("source_unavailable") && selected.all { it in payload.items("changes").indices }
        ) { tr("请先核对并勾选需要采纳的段落。") }
        return result.with("selected" to selected.sorted(), "library_id" to payload.str("library_id"))
    }
}
