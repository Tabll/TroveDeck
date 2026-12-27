package cn.tabll.knowledgecenter.core

import java.time.Instant
import java.time.temporal.ChronoUnit
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.HttpUrl.Companion.toHttpUrl

/** Everything that narrows a query is sent before the server ranks excerpts. */
data class DocumentSearch(
    val term: String = "",
    val library: String = "",
    val mode: String = "search",
    val format: String = "",
    val label: String = "",
    val days: Int = 0,
    val ancestor: String = "",
    val ancestorTitle: String = "",
) {
    val action get() = if (mode == "title") "kb_list_documents" else "kb_search"
    val active get() = term.isNotBlank()
    val filtered get() = format.isNotEmpty() || label.isNotBlank() || days > 0 || ancestor.isNotEmpty()

    fun payload(at: Instant = Instant.now(), offset: Int = 0): Obj {
        val formats = when (format) {
            "html" -> listOf("html", "htm")
            "sheet" -> listOf("xlsx", "csv")
            "image" -> listOf("jpg", "jpeg", "webp", "png")
            "code" -> listOf("py", "js", "ts", "json", "yaml", "yml")
            "" -> emptyList()
            else -> listOf(format)
        }
        var filters = obj()
        if (formats.isNotEmpty()) filters = filters.with("formats" to formats)
        if (label.isNotBlank()) filters = filters.with("labels" to listOf(label.trim()))
        if (ancestor.isNotBlank()) filters = filters.with("ancestor_id" to ancestor)
        if (days > 0) filters = filters.with("updated_since" to at.minus(days.toLong(), ChronoUnit.DAYS).toString())
        val base = obj("query" to term.trim(), "filters" to filters)
        if (mode == "title")
            return base.with("limit" to 20, "offset" to offset, "sort" to "title", "library_id" to library.ifBlank { null })
        val search = base.with("intent" to mode, "top_k" to 20)
        return if (library.isBlank()) search else search.with("library_ids" to listOf(library))
    }

    fun groups(result: Obj): List<List<Obj>> =
        (result.items() + result.items("title_matches"))
            .filter { library.isEmpty() || it.str("library_id") == library }
            .map { it.with("id" to it.str("document_id").ifBlank { it.id }) }
            .filter { it.id.isNotBlank() }
            .groupBy { it.id }
            .values.map { hits ->
                val first = hits.first()
                listOf(first) + hits.drop(1).filter {
                    it["revision"] == first["revision"] && it.str("chunk_id").isNotEmpty() &&
                        it["chunk_id"] != first["chunk_id"]
                }.distinctBy { it.str("chunk_id") }
            }

    companion object {
        fun notices(result: Obj): List<String> = buildList {
            val notice = result.str("notice")
            if (notice.isNotEmpty()) add(serviceText(notice))
            else if (result.bool("degraded")) add(tr("检索已降级，当前只查原词。"))
            val coverage = result.child("coverage")
            val missing = coverage.int("total") - coverage.int("indexed")
            if (missing > 0) add(tr("尚无索引的文档数为 {0}。", missing))
            if (coverage.int("stale") > 0) add(tr("仍在使用旧版索引的文档数为 {0}。", coverage.int("stale")))
            if (coverage.int("unknown") > 0) add(tr("版本未核实的文档数为 {0}。", coverage.int("unknown")))
            if (coverage.int("failed") > 0) add(tr("处理失败的文档数为 {0}。", coverage.int("failed")))
            if (result.bool("candidate_limit_reached")) add(tr("候选结果可能不完整，试试缩小范围。"))
        }
    }
}

data class DocumentEvidence private constructor(val selected: Obj, val items: List<Obj>) {
    fun link(server: String): String =
        server.toHttpUrl().newBuilder()
            .username("").password("").encodedPath("/app/knowledge").query(null).fragment(null)
            .addQueryParameter("id", selected.str("document_id"))
            .addQueryParameter("revision", selected.str("revision"))
            .addQueryParameter("chunk", selected.str("chunk_id"))
            .build().toString()

    companion object {
        fun originalUnavailable(e: ApiFailure) =
            (e.status == 503 && e.code == "source_offline") ||
                (e.status == 404 && e.code == "revision_not_found")

        fun request(hit: Obj): Obj {
            require(listOf("document_id", "chunk_id", "revision").all { hit.str(it).isNotBlank() }) {
                tr("无法核对这条证据，请重新搜索。")
            }
            return obj(
                "document_id" to hit["document_id"], "chunk_id" to hit["chunk_id"],
                "revision" to hit["revision"], "neighbors" to 1,
            )
        }

        fun checked(hit: Obj, result: Obj): DocumentEvidence {
            request(hit)
            val parts = result.items()
            val selected = parts.singleOrNull { it["chunk_id"] == hit["chunk_id"] }
            require(selected != null && parts.all {
                it.str("chunk_id").isNotBlank() && it["document_id"] == hit["document_id"] && it["revision"] == hit["revision"]
            }) { tr("无法核对这条证据，请重新搜索。") }
            return DocumentEvidence(selected, parts)
        }

        fun freshness(item: Obj): String = when {
            item.str("freshness") == "stale" -> tr("原件已有新版")
            item.str("freshness") == "unknown" -> tr("原件版本未核实")
            item["is_active_revision"] == JsonPrimitive(false) || item.bool("historical") -> tr("历史修订")
            else -> ""
        }

        fun reasons(item: Obj): String =
            item.strings("match_reasons").mapNotNull {
                when (it) {
                    "text" -> tr("正文原词")
                    "title" -> tr("标题匹配")
                    "vector" -> tr("向量匹配")
                    else -> null
                }
            }.joinToString(" · ")

        fun location(value: Obj): String = buildList {
            fun range(first: Int, last: Int) = if (last > first) "$first–$last" else first.toString()
            val path = value.strings("heading_path").joinToString(" › ")
                .ifEmpty { value.str("heading") }.ifEmpty { value.str("section") }
            if (path.isNotBlank()) add(path)
            val page = maxOf(value.int("page"), value.int("page_start"))
            if (page > 0) add(tr("第 {0} 页", range(page, value.int("page_end"))))
            if (value.int("slide") > 0) add(tr("第 {0} 张", value.int("slide")))
            if (value.str("sheet").isNotBlank()) add(value.str("sheet"))
            if (value.int("table") > 0) add(tr("表 {0}", value.int("table")))
            val row = maxOf(value.int("row"), value.int("row_start"))
            if (row > 0) add(tr("第 {0} 行", range(row, value.int("row_end"))))
            if (value.int("line_start") > 0) add(tr("源文件第 {0} 行", range(value.int("line_start"), value.int("line_end"))))
            if (value.int("paragraph") > 0) add(tr("段落 {0}", value.int("paragraph")))
            if (value.int("chunk_position") > 0) add(tr("片段 {0}", value.int("chunk_position")))
        }.joinToString(" · ")
    }
}
