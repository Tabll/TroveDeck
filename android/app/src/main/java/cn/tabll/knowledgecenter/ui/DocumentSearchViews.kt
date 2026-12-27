package cn.tabll.knowledgecenter.ui

import android.content.ClipData
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.ClipEntry
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import cn.tabll.knowledgecenter.core.*
import kotlinx.coroutines.*

internal class SearchResults {
    var groups by mutableStateOf<List<List<Obj>>>(emptyList())
    var total by mutableIntStateOf(0)
    var notices by mutableStateOf<List<String>>(emptyList())
    var loading by mutableStateOf(true)
    var error by mutableStateOf("")
    var retry by mutableIntStateOf(0)
}

@Composable
internal fun rememberDocumentResults(w: Workspace, offset: Int): SearchResults {
    val d = w.documents
    val request = d.search
    val account = w.accountScope
    val results = remember(account, request, d.trash, d.searchRevision, offset) { SearchResults() }
    LaunchedEffect(results, results.retry) {
        if (!request.active || d.trash) return@LaunchedEffect
        results.loading = true
        results.error = ""
        delay(350)
        try {
            val response = w.api.query(request.action, request.payload(offset = offset))
            ensureActive()
            if (account != w.accountScope || request != d.search || d.trash) return@LaunchedEffect
            results.groups = request.groups(response)
            results.total = response.int("total")
            results.notices = DocumentSearch.notices(response)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            ensureActive()
            if (account != w.accountScope || request != d.search || d.trash) return@LaunchedEffect
            if (e is ApiFailure && e.status == 401) w.fail(e)
            results.error = e.message ?: tr("操作未完成，请重试")
        } finally {
            results.loading = false
        }
    }
    return results
}

@Composable
internal fun DocumentSearchControls(d: DocumentsState) {
    val s = d.search
    val modes = listOf("search" to tr("综合搜索"), "exact" to tr("按原词找"), "title" to tr("仅标题"))
    val formats = listOf(
        "" to tr("全部格式"), "html" to tr("页面"), "md" to "Markdown", "txt" to tr("文本"),
        "pdf" to "PDF", "docx" to "Word", "pptx" to "PowerPoint", "sheet" to "Excel / CSV",
        "image" to tr("图片"), "code" to tr("代码与配置"),
    )
    var draft by remember { mutableStateOf<DocumentSearch?>(null) }
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.weight(1f)) {
                WorkspaceSearch(s.term, tr("搜索文章与想法")) { d.search = d.search.copy(term = it) }
            }
            IconButton(onClick = { draft = s }) { Icon(Icons.Outlined.Tune, tr("查找方式")) }
        }
        if (s.active || s.filtered || s.mode != "search")
            TextButton(onClick = { draft = s }) {
                Text(listOfNotNull(
                    modes.first { it.first == s.mode }.second,
                    s.ancestorTitle.ifBlank { null }, s.label.trim().ifBlank { null },
                    formats.firstOrNull { it.first == s.format && s.format.isNotEmpty() }?.second,
                    if (s.days == 0) null else tr("近 {0} 天", s.days),
                ).joinToString(" · "), maxLines = 2)
            }
    }
    draft?.let { edit ->
        AlertDialog(
            onDismissRequest = { draft = null },
            title = { Text(tr("查找方式")) },
            text = {
                Column(
                    Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Choice(tr("查找方式"), edit.mode, modes, { draft = edit.copy(mode = it) })
                    Choice(tr("文件格式"), edit.format, formats, { draft = edit.copy(format = it) })
                    Choice(
                        tr("更新时间"), edit.days.toString(),
                        listOf("0" to tr("全部时间"), "7" to tr("近 7 天"), "30" to tr("近 30 天"), "90" to tr("近 90 天")),
                        { draft = edit.copy(days = it.toInt()) },
                    )
                    OutlinedTextField(
                        edit.label, { draft = edit.copy(label = it) }, singleLine = true,
                        isError = edit.label.length > 32, label = { Text(tr("按标签筛选")) },
                    )
                    if (edit.ancestor.isNotEmpty()) {
                        Caption(tr("本页及子页") + " · " + edit.ancestorTitle)
                        TextButton(onClick = { draft = edit.copy(ancestor = "", ancestorTitle = "") }) {
                            Text(tr("移除本页范围"))
                        }
                    }
                    TextButton(onClick = { draft = DocumentSearch(term = s.term, library = s.library) }) {
                        Text(tr("清除筛选"))
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { d.search = edit; draft = null }, enabled = edit.label.length <= 32) {
                    Text(tr("完成"))
                }
            },
            dismissButton = { TextButton(onClick = { draft = null }) { Text(tr("取消")) } },
        )
    }
}

@Composable
internal fun EvidenceDetails(value: Obj) {
    val location = DocumentEvidence.location(value.child("location"))
    if (location.isNotBlank()) Caption(location)
    val warning = DocumentEvidence.freshness(value)
    if (warning.isNotBlank())
        Text(warning, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.error)
}

@Composable
internal fun DocumentResultCard(w: Workspace, hits: List<Obj>) {
    val first = hits.first()
    var expanded by remember(hits) { mutableStateOf(false) }
    OutlinedCard(modifier = Modifier.fillMaxWidth()) {
        for (hit in if (expanded) hits else listOf(first)) {
            val evidence = hit.str("chunk_id").isNotEmpty()
            if (hit != first) HorizontalDivider()
            Column(
                Modifier.fillMaxWidth().clickable {
                    w.documents.open(hit, hit.takeIf { evidence })
                }.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (hit == first) Text(hit.str("title"), fontWeight = FontWeight.SemiBold)
                val why = DocumentEvidence.reasons(hit)
                if (why.isNotBlank())
                    Text(why, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelMedium)
                if (evidence) {
                    Text(hit.str("text"), style = MaterialTheme.typography.bodyMedium, maxLines = 4)
                    EvidenceDetails(hit)
                } else {
                    Caption(tr("仅标题匹配，未显示正文证据"))
                    if (hit.str("updated_at").isNotBlank()) Caption(timestamp(hit.str("updated_at"), w.timezone))
                }
            }
        }
        if (hits.size > 1)
            TextButton(onClick = { expanded = !expanded }, modifier = Modifier.padding(horizontal = 8.dp)) {
                Text(if (expanded) tr("收起其他片段") else tr("另有 {0} 个匹配片段", hits.size - 1))
            }
    }
}

@Composable
internal fun PinnedExcerpt(w: Workspace, evidence: DocumentEvidence, current: () -> Unit) {
    var expanded by remember(evidence) { mutableStateOf(false) }
    val clipboard = LocalClipboard.current
    val scope = rememberCoroutineScope()
    Panel {
        Text(tr("固定证据"), fontWeight = FontWeight.Bold, modifier = Modifier.testTag("documents.pinned"))
        val date = evidence.selected.str("indexed_at")
        if (date.isNotBlank()) Caption(tr("解析于 {0}", timestamp(date, w.timezone)))
        for (item in if (expanded) evidence.items else listOf(evidence.selected)) {
            val selected = item == evidence.selected
            Surface(
                color = if (selected) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surface,
                shape = MaterialTheme.shapes.medium,
                modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
            ) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(if (selected) tr("命中片段") else tr("相邻片段"), style = MaterialTheme.typography.labelMedium)
                    EvidenceDetails(item)
                    SelectionContainer { Text(item.str("text"), style = MaterialTheme.typography.bodyMedium) }
                }
            }
        }
        if (evidence.items.size > 1)
            TextButton(onClick = { expanded = !expanded }) {
                Text(if (expanded) tr("收起上下文") else tr("查看上下文"))
            }
        TextButton(onClick = {
            scope.launch {
                val link = evidence.link(w.api.server)
                clipboard.setClipEntry(ClipEntry(ClipData.newPlainText(tr("固定证据"), link)))
                w.notice = tr("证据链接已复制。")
            }
        }) { Text(tr("复制证据链接")) }
        OutlinedButton(onClick = current) { Text(tr("打开当前文档")) }
    }
}
