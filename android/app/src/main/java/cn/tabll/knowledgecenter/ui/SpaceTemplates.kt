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

@Composable
private fun TemplateSummary(row: Obj) {
    Text(row.str("name"), fontWeight = FontWeight.SemiBold)
    Caption("v${row.int("version")} · " + row.strings("variables").joinToString(" / ").ifBlank { tr("无变量") })
}

@Composable
internal fun SpaceTemplates(
    w: Workspace, action: PageOperation, screen: PageTool.Templates, show: (PageTool) -> Unit,
) {
    val source = screen.source
    var library by remember {
        mutableStateOf(w.libraries.firstOrNull { it.id == screen.library }?.id ?: w.libraries.firstOrNull()?.id.orEmpty())
    }
    var rows by remember { mutableStateOf(emptyList<Obj>()) }
    var more by remember { mutableStateOf(false) }
    var archived by remember { mutableStateOf(false) }
    var target by remember { mutableStateOf("") }
    var name by remember { mutableStateOf(source?.str("title")?.take(100).orEmpty()) }
    var saved by remember { mutableStateOf("") }
    val saving = source != null && saved.isEmpty()
    suspend fun list(append: Boolean = false) {
        if (!append) {
            rows = emptyList()
            more = false
        }
        val result = w.api.query("kb_list_templates", obj(
            "library_id" to library, "archived" to archived, "offset" to rows.size, "limit" to 30,
        ))
        rows = rows + result.items()
        more = result.bool("has_more")
    }
    LaunchedEffect(Unit) { if (library.isNotEmpty()) action.run { list() } }
    if (library.isEmpty()) {
        Text(tr("请先新建资料库"))
        return
    }
    LazyColumn(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        if (saved.isNotEmpty()) item { Text(saved, color = MaterialTheme.colorScheme.primary) }
        if (saving) {
            item {
                Caption(tr("保存当前已发布正文和图片的独立副本。可在正文中使用双花括号标记必填变量，例如 {{负责人}}。"))
                Choice(
                    tr("保存方式"), target,
                    listOf("" to tr("新建模板")) + rows.map { it.id to "${it.str("name")} · v${it.int("version")}" },
                    {
                        target = it
                        name = rows.firstOrNull { row -> row.id == it }?.str("name") ?: source.str("title").take(100)
                    },
                )
                OutlinedTextField(name, { name = it }, Modifier.fillMaxWidth(), enabled = !action.busy,
                    label = { Text(tr("模板名称")) }, singleLine = true)
                if (target.isNotEmpty()) Caption(tr("会增加一个版本。已有页面和草稿不会变更。"))
                Button(
                    enabled = !action.busy && name.isNotBlank() && name.codePointCount(0, name.length) <= 100,
                    onClick = {
                        action.run {
                            var data = lifecycle(source).with("name" to name.trim())
                            if (target.isNotEmpty()) {
                                val row = rows.firstOrNull { it.id == target }
                                require(row != null) { tr("请重新选择模板。") }
                                data = data.with("template_id" to row.id, "template_version" to row["version"])
                            }
                            val result = w.api.command("kb_save_template", data)
                            saved = tr("已保存模板 {0} · v{1}", result.str("name"), result.int("version"))
                            list()
                        }
                    },
                ) { Text(if (target.isEmpty()) tr("保存为模板") else tr("保存新版本")) }
            }
        } else {
            item {
                Choice(tr("资料库"), library, w.libraries.map { it.id to it.str("name") }, {
                    if (!action.busy) {
                        library = it
                        saved = ""
                        action.run { list() }
                    }
                })
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    listOf(false, true).forEach { flag ->
                        FilterChip(selected = archived == flag, enabled = !action.busy, onClick = {
                            archived = flag
                            action.run { list() }
                        }, label = { Text(if (flag) tr("已归档") else tr("可用模板")) })
                    }
                }
                if (rows.isEmpty() && !action.busy && action.error.isEmpty()) Caption(
                    if (archived) tr("暂无归档模板。") else tr("打开一篇已发布的文章，选择“保存为模板”，即可在这里复用。")
                )
            }
            itemsIndexed(rows) { _, row ->
                Panel {
                    TemplateSummary(row)
                    if (!archived) Button(
                        onClick = { show(PageTool.Use(row)) }, enabled = !action.busy,
                        modifier = Modifier.fillMaxWidth().testTag("template.use"),
                    ) { Text(tr("使用模板")) }
                    Row(Modifier.fillMaxWidth()) {
                        TextButton(onClick = { show(PageTool.Report(row, false)) }, enabled = !action.busy,
                            modifier = Modifier.weight(1.3f)) { Text(tr("页面汇总")) }
                        TextButton(onClick = { show(PageTool.Report(row, true)) }, enabled = !action.busy,
                            modifier = Modifier.weight(1f)) { Text(tr("版本")) }
                        TextButton(onClick = {
                            action.run {
                                val data = DocumentBlocks.template(row).with(
                                    "expected_archived" to row.bool("archived"), "archived" to !row.bool("archived"),
                                )
                                w.api.command("kb_archive_template", data)
                                list()
                            }
                        }, enabled = !action.busy, modifier = Modifier.weight(1f)) {
                            Text(if (archived) tr("恢复") else tr("归档"))
                        }
                    }
                }
            }
        }
        if (more) item {
            TextButton(onClick = { action.run { list(true) } }, enabled = !action.busy) { Text(tr("加载更多")) }
        }
    }
}

@Composable
internal fun FillTemplate(w: Workspace, action: PageOperation, row: Obj, close: () -> Unit) {
    val fields = row.strings("variables")
    val values = remember { mutableStateMapOf<String, String>() }
    var title by remember { mutableStateOf("") }
    var preview by remember { mutableStateOf("") }
    var search by remember { mutableStateOf(false) }
    var created by remember { mutableStateOf("") }
    val valid = fields.all { !values[it].isNullOrBlank() }
    fun apply(create: Boolean) = action.run {
        val input = DocumentBlocks.template(row, values)
        if (create) {
            if (created.isEmpty()) {
                created = w.api.command("kb_use_template", input.with(
                    "title" to title.trim(), "search_enabled" to search,
                )).id
            }
            w.documents.loadDraft(created)
            close()
        } else {
            val result = w.api.query("kb_preview_template", input)
            preview = result.str("text") + if (result.bool("truncated")) "…" else ""
        }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        TemplateSummary(row)
        if (created.isNotEmpty()) {
            Button(onClick = { apply(true) }, enabled = !action.busy) { Text(tr("打开草稿")) }
        } else {
            OutlinedTextField(title, { title = it }, Modifier.fillMaxWidth().testTag("template.title"),
                label = { Text(tr("新文档标题")) }, singleLine = true, enabled = !action.busy)
            fields.forEach { field ->
                OutlinedTextField(
                    values[field].orEmpty(), { values[field] = it; preview = "" }, Modifier.fillMaxWidth(),
                    label = { Text(field) }, singleLine = true, enabled = !action.busy,
                )
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(search, { search = it }, enabled = !action.busy)
                Text(tr("发布后参与检索与 AI 读取"))
            }
            OutlinedButton(onClick = { apply(false) }, enabled = !action.busy && valid) { Text(tr("预览文字")) }
            if (preview.isNotEmpty()) SelectionContainer { Text(preview) }
            Button(onClick = { apply(true) }, enabled = !action.busy && valid && title.isNotBlank()) {
                Text(tr("创建私人草稿"))
            }
        }
    }
}

@Composable
internal fun TemplateReport(w: Workspace, action: PageOperation, screen: PageTool.Report, close: () -> Unit) {
    val history = screen.history
    var rows by remember { mutableStateOf(emptyList<Obj>()) }
    var field by remember { mutableStateOf("") }
    var value by remember { mutableStateOf("") }
    var filters by remember { mutableStateOf(obj()) }
    var more by remember { mutableStateOf(false) }
    var total by remember { mutableIntStateOf(0) }
    fun load(append: Boolean = false) = action.run {
        if (!append) {
            rows = emptyList()
            total = 0
            more = false
            filters = if (history) obj("library_id" to screen.row.str("library_id"))
            else obj("field" to field, "value" to value)
        }
        val result = w.api.query(
            if (history) "kb_list_templates" else "kb_template_pages",
            filters.with("template_id" to screen.row.id, "offset" to rows.size, "limit" to 30),
        )
        rows = rows + result.items()
        total = result.int("total")
        more = if (history) result.bool("has_more") else rows.size < total
    }
    LaunchedEffect(Unit) { load() }
    LazyColumn(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (!history) item {
            Caption(tr("按创建草稿时填写的变量汇总，仅列已发布的页面。"))
            OutlinedTextField(field, { field = it }, Modifier.fillMaxWidth(), singleLine = true, label = { Text(tr("模板变量")) })
            OutlinedTextField(value, { value = it }, Modifier.fillMaxWidth(), singleLine = true, label = { Text(tr("精确值")) })
            TextButton(onClick = { load() }, enabled = !action.busy) { Text(tr("查找")) }
            Caption(tr("共 {0} 页", total))
        }
        itemsIndexed(rows) { _, row ->
            if (history) Panel { TemplateSummary(row) }
            else Panel(Modifier.clickable {
                w.documents.follow(PageReference(row.str("document_id")))
                close()
            }) {
                Text("${row.str("title")} · v${row.int("version")}", fontWeight = FontWeight.Medium)
                val properties = row.child("properties")
                properties.keys.sorted().forEach { key -> Caption("$key · ${properties.str(key)}") }
            }
        }
        if (more) item { TextButton(onClick = { load(true) }, enabled = !action.busy) { Text(tr("加载更多")) } }
    }
}
