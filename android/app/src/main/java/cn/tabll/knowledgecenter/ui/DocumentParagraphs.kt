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
import android.content.ClipData
import android.content.ClipboardManager
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import java.time.Instant

@Composable
internal fun Paragraphs(
    w: Workspace, action: PageOperation, screen: PageTool.Blocks, show: (PageTool) -> Unit,
) {
    val doc = screen.doc
    val canAsk = doc.bool("search_enabled")
    val context = LocalContext.current
    val selected = screen.selected
    var query by remember { mutableStateOf("") }
    var submitted by remember { mutableStateOf("") }
    var focus by remember { mutableStateOf(screen.focus) }
    var items by remember { mutableStateOf(emptyList<Obj>()) }
    var next by remember { mutableIntStateOf(0) }
    var copied by remember { mutableStateOf("") }
    fun load(append: Boolean = false) = action.run {
        if (!append) {
            items = emptyList()
            next = 0
            submitted = query
        }
        val response = w.api.query("kb_read_blocks", lifecycle(doc).with(
            "offset" to next, "query" to submitted, "block_id" to focus,
        ))
        items = items + response.items()
        next = response.int("next_offset")
    }
    LaunchedEffect(Unit) { load() }
    Column(Modifier.fillMaxSize()) {
        PageSearch(query, { query = it }, tr("查找段落"), action.busy) { focus = null; load() }
        LazyColumn(Modifier.weight(1f)) {
            item {
                TextButton(onClick = { show(PageTool.Inbox(doc.id)) }, enabled = !action.busy) {
                    Text(tr("修改建议"))
                }
                if (focus != null) TextButton(onClick = { focus = null; load() }, enabled = !action.busy) {
                    Text(tr("显示全部段落"))
                }
                Caption(if (canAsk) tr("可选 1 至 20 段提问或润色。段落链接会跟随已发布的修改。")
                    else tr("仅阅读文档可以复制段落链接，不能交给 AI。"))
                if (items.isEmpty() && !action.busy && action.error.isEmpty()) Text(tr("没有匹配内容"))
            }
            itemsIndexed(items, key = { _, value -> value.str("block_id") }) { _, row ->
                val block = row.str("block_id")
                val position = row.int("position") + 1
                val chosen = selected.any { it.str("block_id") == block }
                val choose = tr("选择第 {0} 段", position)
                Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    if (canAsk && row.str("text").isNotBlank()) {
                        Checkbox(
                            checked = chosen, enabled = chosen || selected.size < 20,
                            onCheckedChange = {
                                if (it) selected.add(row) else selected.removeAll { old -> old.str("block_id") == block }
                            },
                            modifier = Modifier.semantics { contentDescription = choose },
                        )
                    }
                    Column(Modifier.weight(1f)) {
                        Caption(position.toString())
                        SelectionContainer { Text(row.str("text").ifBlank { row.str("kind") }) }
                    }
                    IconButton(onClick = {
                        val reference = PageReference(doc.id, block)
                        context.getSystemService(ClipboardManager::class.java)?.setPrimaryClip(
                            ClipData.newPlainText(tr("段落链接"), w.api.server.trimEnd('/') + reference.path)
                        )
                        copied = block
                    }) {
                        Icon(if (copied == block) Icons.Outlined.Check else Icons.Outlined.Link, tr("复制第 {0} 段链接", position))
                    }
                }
                HorizontalDivider()
            }
            if (next > 0) item { TextButton(onClick = { load(true) }, enabled = !action.busy) { Text(tr("加载更多")) } }
        }
        if (selected.isNotEmpty()) {
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = { selected.clear() }) { Text(tr("清空选择")) }
                Spacer(Modifier.weight(1f))
                Button(onClick = { show(PageTool.Assistant(doc, selected.toList())) }, enabled = !action.busy) {
                    Text(tr("交给助手 · {0} 段", selected.size))
                }
            }
        }
    }
}

@Composable
internal fun ParagraphAssistant(
    w: Workspace, action: PageOperation, screen: PageTool.Assistant, show: (PageTool) -> Unit,
) {
    val modelList = w.assistant.models
    val canEdit = screen.selected.all { it.bool("editable") }
    var ask by remember { mutableStateOf(!canEdit) }
    var model by remember { mutableStateOf(w.assistant.modelId.ifEmpty { modelList.firstOrNull()?.id.orEmpty() }) }
    var instruction by remember { mutableStateOf("") }
    var run by screen.response
    var source by remember { mutableStateOf<Obj?>(null) }
    var polling by remember { mutableStateOf(true) }
    val active = run.str("state") in listOf("queued", "running", "awaiting_approval")
    fun openSource(id: String) {
        if (run.items("sources").none { it.id == id }) return
        action.run {
            val result = w.api.call("assistant/sources/$id")
            require(result.id == id && result.bool("available")) { tr("来源内容暂不可用") }
            source = result
        }
    }
    LaunchedEffect(run.id, active, polling, w.accountScope) {
        if (!active || !polling || run.id.isEmpty()) return@LaunchedEffect
        val id = run.id
        while (isActive) {
            delay(1200)
            if (!w.foreground) continue
            try {
                val result = w.api.call("assistant/runs/$id")
                ensureActive()
                if (result.id != id) break
                run = result
                if (run.str("state") !in listOf("queued", "running", "awaiting_approval")) break
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (e is ApiFailure && e.status == 401) w.fail(e)
                else action.error = e.message ?: tr("操作未完成，请重试")
                polling = false
                break
            }
        }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (run.id.isEmpty()) {
            if (canEdit) Choice(
                tr("段落助手"), if (ask) "ask" else "edit",
                listOf("edit" to tr("逐段修改"), "ask" to tr("只问选段")), { ask = it == "ask" },
            ) else Caption(tr("链接、表格、代码和长段落可用于问答。修改时请只选择普通文字段落。"))
            if (modelList.isEmpty()) Caption(tr("管理员尚未启用模型。配置完成后即可在这里使用。"))
            else {
                Choice(tr("模型"), model, modelList.map { it.id to it.str("name") }, { model = it })
                OutlinedTextField(
                    instruction, { instruction = it }, Modifier.fillMaxWidth().testTag("paragraph.instruction"),
                    label = { Text(if (ask) tr("你的问题") else tr("修改要求")) },
                    minLines = 3, maxLines = 8, enabled = !action.busy,
                )
                Caption(tr("发送后将在新对话中向所选模型提供这些段落。草稿、长期记忆和外部工具均不参与。"))
                Button(
                    enabled = !action.busy && model.isNotBlank() && instruction.isNotBlank(),
                    onClick = {
                        action.run {
                            val body = DocumentBlocks.request(screen.doc, screen.selected, model, instruction, ask)
                            run = w.api.call("assistant/paragraph-runs", "POST", body, idempotent = true)
                        }
                    },
                ) { Text(if (ask) tr("发送问题") else tr("生成修改建议")) }
            }
            screen.selected.forEach { Text(it.str("text"), maxLines = 4) }
        } else {
            if (active) {
                Caption(tr("助手正在处理，可在对话中继续查看。"))
                if (!polling) TextButton(onClick = { polling = true; action.error = "" }) { Text(tr("重试")) }
                TextButton(onClick = {
                    action.run {
                        w.api.call("assistant/runs/${run.id}/stop", "POST", obj(), idempotent = true)
                        polling = true
                    }
                }, enabled = !action.busy) { Text(tr("停止")) }
            }
            if (run.str("error").isNotEmpty()) Text(run.str("error"), color = MaterialTheme.colorScheme.error)
            val answer = describeActivity(run, false).answer
            if (answer.isNotBlank()) ContentView(w, answer, sources = run.items("sources"), onLink = { _, id -> openSource(id) })
            run.items("artifacts").filter { it.str("kind") == "paragraphs" }.forEach { row ->
                Button(onClick = { show(PageTool.Review(row.id)) }, enabled = !action.busy) { Text(tr("修改建议")) }
            }
            run.items("sources").forEachIndexed { index, row ->
                TextButton(onClick = { openSource(row.id) }, enabled = row.bool("available") && !action.busy) {
                    Text("${index + 1} · " + row.str("title"))
                }
            }
        }
    }
    source?.let { value ->
        AlertDialog(
            onDismissRequest = { source = null }, title = { Text(value.str("title")) },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    Caption(tr("实际引用的资料版本"))
                    EvidenceDetails(value)
                    SelectionContainer { Text(value.str("text").ifBlank { tr("来源内容暂不可用") }) }
                }
            },
            confirmButton = { TextButton(onClick = { source = null }) { Text(tr("关闭")) } },
        )
    }
}

@Composable
internal fun ParagraphInbox(w: Workspace, action: PageOperation, screen: PageTool.Inbox, show: (PageTool) -> Unit) {
    var rows by remember { mutableStateOf(emptyList<Obj>()) }
    var more by remember { mutableStateOf(false) }
    fun load(append: Boolean = false) = action.run {
        val result = w.api.query("kb_paragraph_inbox", obj(
            "document_id" to screen.document, "offset" to if (append) rows.size else 0, "limit" to 20,
        ))
        rows = if (append) rows + result.items() else result.items()
        more = result.bool("has_more")
    }
    LaunchedEffect(Unit) { load() }
    LazyColumn(Modifier.fillMaxSize()) {
        item {
            TextButton(onClick = { load() }, enabled = !action.busy) { Text(tr("刷新")) }
            if (rows.isEmpty() && !action.busy && action.error.isBlank()) Text(tr("暂无待审阅的段落修改。"))
        }
        itemsIndexed(rows) { _, row ->
            Column(Modifier.fillMaxWidth().clickable(enabled = !action.busy) {
                show(PageTool.Review(row.id))
            }.padding(vertical = 12.dp)) {
                Text(row.str("title"), fontWeight = FontWeight.SemiBold)
                Caption(listOf(
                    if (row.str("origin") == "mcp") "MCP" else tr("内置助手"),
                    tr("{0} 处修改", row.int("count")),
                    timestamp(row.str("created_at"), w.timezone),
                ).joinToString(" · "))
            }
            HorizontalDivider()
        }
        if (more) item { TextButton(onClick = { load(true) }, enabled = !action.busy) { Text(tr("加载更多")) } }
    }
}

@Composable
internal fun ParagraphReview(w: Workspace, action: PageOperation, id: String, close: () -> Unit) {
    var artifact by remember { mutableStateOf<Obj?>(null) }
    var selected by remember { mutableStateOf(emptySet<Int>()) }
    var rejecting by remember { mutableStateOf(false) }
    var handled by remember { mutableStateOf(false) }
    var created by remember { mutableStateOf("") }
    fun load() = action.run {
        val result = w.api.call("assistant/artifacts/$id")
        require(result.id == id && result.str("kind") == "paragraphs") { tr("此提案已处理，请刷新。") }
        artifact = result
        selected = emptySet()
    }
    suspend fun openDraft() {
        w.documents.loadDraft(created)
        close()
    }
    fun decide(reject: Boolean) = action.run {
        val data = DocumentBlocks.decision(artifact ?: return@run, selected, reject)
        val result = w.api.call("assistant/artifacts/$id/decision", "POST", data, idempotent = true)
        handled = true
        created = result.child("receipt").str("draft_id")
        if (created.isNotEmpty()) openDraft()
    }
    LaunchedEffect(Unit) { load() }
    val value = artifact
    if (value == null) {
        if (!action.busy) TextButton(onClick = { load() }) { Text(tr("重试")) }
        return
    }
    if (handled || value.str("state") != "proposed") {
        Text(tr("此提案已处理，请刷新。"))
        if (created.isNotEmpty()) Button(onClick = { action.run { openDraft() } }, enabled = !action.busy) {
            Text(tr("打开草稿"))
        }
        return
    }
    val payload = value.child("payload")
    val expired = runCatching { !Instant.parse(value.str("expires_at")).isAfter(Instant.now()) }.getOrDefault(true)
    val blocked = value.str("conflict").isNotBlank() || value.bool("source_unavailable") || expired
    LazyColumn(Modifier.fillMaxSize().testTag("paragraph.review"), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        item {
            SectionLabel(value.str("title"))
            Caption(if (payload.str("origin") == "mcp") tr("来自获准的 MCP 客户端") else tr("来自内置助手"))
            Caption(tr("只将勾选的修改另存为私人草稿，其他段落保持原样。"))
            if (blocked) Text(
                value.str("conflict").ifEmpty { tr("提案已过期或来源不可用，请重新生成。") },
                color = MaterialTheme.colorScheme.error,
            )
        }
        itemsIndexed(payload.items("changes")) { index, row ->
            Panel {
                Row(
                    Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("paragraph.accept.$index").toggleable(
                        value = index in selected, enabled = !blocked && !action.busy, role = Role.Checkbox,
                    ) { selected = if (it) selected + index else selected - index },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Checkbox(index in selected, onCheckedChange = null, enabled = !blocked && !action.busy)
                    Spacer(Modifier.width(10.dp))
                    Text(tr("采纳第 {0} 段修改", row.int("position") + 1))
                }
                Caption(tr("原文"))
                SelectionContainer { Text(row.str("before")) }
                HorizontalDivider()
                Caption(tr("建议"))
                SelectionContainer { Text(row.str("replacement"), color = MaterialTheme.colorScheme.primary) }
                if (row.str("reason").isNotBlank()) Caption(row.str("reason"))
            }
        }
        item {
            Button(
                onClick = { decide(false) }, modifier = Modifier.fillMaxWidth().testTag("paragraph.saveDraft"),
                enabled = !action.busy && selected.isNotEmpty() && !blocked,
            ) { Text(tr("采纳 {0} 项并另存草稿", selected.size)) }
            TextButton(onClick = { rejecting = true }, enabled = !action.busy) { Text(tr("拒绝提案")) }
        }
    }
    if (rejecting) ConfirmDialog(tr("拒绝提案"), tr("确认拒绝整份提案"), { rejecting = false }) {
        rejecting = false
        decide(true)
    }
}
