package cn.tabll.knowledgecenter.ui

import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import cn.tabll.knowledgecenter.core.*
import kotlinx.coroutines.*

internal sealed interface PageTool {
    data class Blocks(val doc: Obj, val focus: String? = null) : PageTool {
        val selected = mutableStateListOf<Obj>()
    }
    data class Inbox(val document: String? = null) : PageTool
    data class Assistant(val doc: Obj, val selected: List<Obj>) : PageTool {
        // Kept only while this sheet belongs to the active account.
        val response = mutableStateOf(obj())
    }
    data class Review(val id: String) : PageTool
    data class Templates(val library: String, val source: Obj? = null) : PageTool
    data class Use(val row: Obj) : PageTool
    data class Report(val row: Obj, val history: Boolean) : PageTool
}

internal class PageOperation(private val w: Workspace, private val scope: CoroutineScope) {
    var busy by mutableStateOf(false)
        private set
    var error by mutableStateOf("")

    fun run(job: suspend () -> Unit) {
        if (busy) return
        val account = w.accountScope
        busy = true
        error = ""
        scope.launch {
            try {
                job()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (account == w.accountScope) {
                    if (e is ApiFailure && e.status == 401) w.fail(e)
                    else error = e.message ?: tr("操作未完成，请重试")
                }
            } finally {
                busy = false
            }
        }
    }
}

@Composable
internal fun rememberPageOperation(w: Workspace): PageOperation {
    val scope = rememberCoroutineScope()
    return remember(w.accountScope) { PageOperation(w, scope) }
}

@Composable
internal fun PageProgress(action: PageOperation) {
    if (action.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
    if (action.error.isNotEmpty()) Text(action.error, color = MaterialTheme.colorScheme.error)
}

@Composable
internal fun DocumentToolDialog(w: Workspace, initial: PageTool, close: () -> Unit) {
    val stack = remember(w.accountScope, initial) { mutableStateListOf(initial) }
    val current = stack.last()
    val show: (PageTool) -> Unit = { stack.add(it) }
    val back: () -> Unit = { if (stack.size > 1) stack.removeAt(stack.lastIndex) else close() }
    val action = rememberPageOperation(w)
    val title = when (current) {
        is PageTool.Blocks -> tr("文档段落")
        is PageTool.Assistant -> tr("段落助手")
        is PageTool.Inbox, is PageTool.Review -> tr("修改建议")
        is PageTool.Templates -> if (current.source == null) tr("空间模板") else tr("保存为模板")
        is PageTool.Report -> if (current.history) tr("版本") else tr("页面汇总")
        is PageTool.Use -> tr("使用模板")
    }
    PageDialog(title, action, { if (!action.busy) back() }, if (stack.size > 1) close else null) {
        key(current) {
            LaunchedEffect(Unit) { action.error = "" }
            when (current) {
                is PageTool.Blocks -> Paragraphs(w, action, current, show)
                is PageTool.Assistant -> ParagraphAssistant(w, action, current, show)
                is PageTool.Inbox -> ParagraphInbox(w, action, current, show)
                is PageTool.Review -> ParagraphReview(w, action, current.id, close)
                is PageTool.Templates -> SpaceTemplates(w, action, current, show)
                is PageTool.Use -> FillTemplate(w, action, current.row, close)
                is PageTool.Report -> TemplateReport(w, action, current, close)
            }
        }
    }
}

@Composable
private fun PageDialog(
    title: String, action: PageOperation, back: () -> Unit,
    close: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit,
) {
    Dialog(onDismissRequest = back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.widthIn(max = 660.dp).fillMaxSize()) {
            Column(Modifier.safeDrawingPadding().imePadding().padding(horizontal = 18.dp)) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    if (close != null) IconButton(onClick = back, enabled = !action.busy) {
                        Icon(Icons.AutoMirrored.Outlined.ArrowBack, tr("返回"))
                    }
                    Text(title, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, maxLines = 2)
                    IconButton(onClick = close ?: back, enabled = !action.busy) {
                        Icon(Icons.Outlined.Close, tr("关闭"))
                    }
                }
                PageProgress(action)
                content()
            }
        }
    }
}

@Composable
internal fun PageExcerpt(w: Workspace, doc: Obj, anchor: String) {
    key(doc.id, doc.str("content_hash"), anchor) {
        val action = rememberPageOperation(w)
        var row by remember { mutableStateOf<Obj?>(null) }
        LaunchedEffect(Unit) {
            action.run {
                row = w.api.query("kb_read_blocks", lifecycle(doc).with("block_id" to anchor)).items().firstOrNull()
            }
        }
        Panel {
            PageProgress(action)
            row?.let {
                Caption(tr("已定位到第 {0} 段 · 当前版本", it.int("position") + 1))
                if (it.str("merged_from").isNotBlank()) Caption(tr("原段落已合并，显示合并后的内容。"))
                SelectionContainer { Text(it.str("text").ifBlank { it.str("kind") }) }
            }
        }
    }
}

@Composable
internal fun PageRelations(w: Workspace, document: String) {
    var revision by remember(document) { mutableIntStateOf(0) }
    Panel {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            SectionLabel(tr("双向链接"))
            Spacer(Modifier.weight(1f))
            IconButton(onClick = { revision++ }) { Icon(Icons.Outlined.Refresh, tr("刷新双向链接")) }
        }
        listOf("outgoing", "incoming").forEach { direction ->
            key(document, direction, revision) {
                val action = rememberPageOperation(w)
                var rows by remember { mutableStateOf(emptyList<Obj>()) }
                var next by remember { mutableIntStateOf(0) }
                fun load() = action.run {
                    val page = w.api.query("kb_document_links", obj(
                        "document_id" to document, "direction" to direction, "offset" to next, "limit" to 12,
                    ))
                    rows = rows + page.items()
                    next = page.int("next_offset")
                }
                LaunchedEffect(Unit) { load() }
                Caption(if (direction == "incoming") tr("链接到这里") else tr("本页引用"))
                PageProgress(action)
                if (rows.isEmpty() && !action.busy) Text("—")
                rows.forEach { row ->
                    if (row.str("status") == "unavailable" || row.str("document_id").isEmpty()) {
                        Text(tr("链接已失效或无权访问"))
                    } else {
                        Column(Modifier.fillMaxWidth().clickable {
                            w.documents.follow(PageReference(row.str("document_id"), row.str("block_id").ifBlank { null }))
                        }.padding(vertical = 12.dp)) {
                            Text(row.str("title"), color = MaterialTheme.colorScheme.primary)
                            if (row.str("merged_from").isNotBlank()) Caption(tr("原段落已合并，显示合并后的内容。"))
                            if (row.bool("embedded")) Caption(tr("同步引用"))
                            when (row.str("status")) {
                                "missing_block" -> Caption(tr("原段落已移除"))
                                "offline" -> Caption(tr("原件暂不可用"))
                                else -> if (row.str("excerpt").isNotEmpty()) Text(
                                    row.str("excerpt"), style = MaterialTheme.typography.bodyMedium,
                                    maxLines = if (row.bool("embedded")) Int.MAX_VALUE else 3,
                                )
                            }
                        }
                    }
                }
                if (next > 0) TextButton(onClick = { load() }, enabled = !action.busy) { Text(tr("加载更多")) }
            }
        }
    }
}

@Composable
internal fun PageSearch(term: String, set: (String) -> Unit, label: String, busy: Boolean, search: () -> Unit) {
    OutlinedTextField(
        term, set, Modifier.fillMaxWidth(), label = { Text(label) }, singleLine = true, enabled = !busy,
        trailingIcon = { IconButton(onClick = search, enabled = !busy) { Icon(Icons.Outlined.Search, tr("查找")) } },
    )
}

@Composable
internal fun PageLinkPicker(w: Workspace, library: String, close: () -> Unit, pick: (PageLinkInsertion) -> Unit) {
    val action = rememberPageOperation(w)
    var term by remember { mutableStateOf("") }
    var submitted by remember { mutableStateOf("") }
    var all by remember { mutableStateOf(false) }
    var embedded by remember { mutableStateOf(false) }
    var page by remember { mutableStateOf<Obj?>(null) }
    var rows by remember { mutableStateOf(emptyList<Obj>()) }
    var total by remember { mutableIntStateOf(0) }
    fun load(more: Boolean = false) = action.run {
        if (!more) {
            rows = emptyList()
            total = 0
            submitted = term
        }
        val doc = page
        val data = doc?.let(::lifecycle) ?: obj("library_id" to library.takeIf { it.isNotEmpty() && !all })
        val result = w.api.query(if (doc != null) "kb_read_blocks" else "kb_list_documents",
            data.with("query" to submitted, "limit" to 30, "offset" to rows.size))
        rows = rows + result.items()
        total = result.int("total")
    }
    fun choose(value: Obj?) {
        page = value
        term = ""
        embedded = false
        load()
    }
    LaunchedEffect(Unit) { load() }
    PageDialog(page?.str("title") ?: tr("插入站内链接"), action,
        { if (page == null) close() else if (!action.busy) choose(null) }, if (page != null) close else null) {
        val target = page
        PageSearch(term, { term = it }, if (target == null) tr("按标题查找页面") else tr("查找段落"), action.busy) { load() }
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (target == null) {
                Checkbox(all, { all = it; load() }, enabled = !action.busy)
                Text(tr("跨空间查找"))
            } else {
                Checkbox(embedded, { embedded = it })
                Text(tr("在阅读页同步显示原段落"))
            }
        }
        if (target != null) Caption(tr("阅读时按当前权限获取，不复制原文。"))
        LazyColumn(Modifier.fillMaxSize()) {
            if (rows.isEmpty() && !action.busy) item { Text(tr("没有匹配内容")) }
            itemsIndexed(rows) { _, row ->
                if (target == null) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        TextButton(
                            onClick = { pick(PageLinkInsertion(row.str("title"), PageReference(row.id))) },
                            modifier = Modifier.weight(1f), enabled = !action.busy,
                        ) { Text(row.str("title"), Modifier.fillMaxWidth()) }
                        if (row.str("source_path").substringAfterLast('.').lowercase() in listOf("html","htm","md","txt"))
                            OutlinedButton(onClick = { choose(row) }, enabled = !action.busy) { Text(tr("选段落")) }
                    }
                } else {
                    val position = row.int("position") + 1
                    TextButton(onClick = {
                        val label = if (embedded) tr("引用段落") else tr("{0} · 段落 {1}", target.str("title"), position)
                        pick(PageLinkInsertion(label, PageReference(target.id, row.str("block_id"), embedded)))
                    }) {
                        Text("$position  " + row.str("text").ifBlank { row.str("kind") }, Modifier.fillMaxWidth(), maxLines = 4)
                    }
                }
                HorizontalDivider()
            }
            if (total > rows.size) item { TextButton(onClick = { load(true) }, enabled = !action.busy) { Text(tr("加载更多")) } }
        }
    }
}
