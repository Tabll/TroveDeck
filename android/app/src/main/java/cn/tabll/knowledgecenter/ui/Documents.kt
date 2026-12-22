package cn.tabll.knowledgecenter.ui

import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import cn.tabll.knowledgecenter.core.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonPrimitive

@Composable
fun DocumentsScreen(w: Workspace) {
    val d = w.documents
    var draftDialog by remember { mutableStateOf(false) }
    var history by remember { mutableStateOf(false) }
    var pending by remember { mutableStateOf<Pair<Obj, String>?>(null) }
    var discard by remember { mutableStateOf<Pair<Obj, Boolean>?>(null) }
    val context = LocalContext.current
    val upload =
        rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
            if (uri != null)
                w.task {
                    val library = d.library.ifBlank { w.libraries.firstOrNull()?.id.orEmpty() }
                    require(library.isNotEmpty()) { "请先选择资料库" }
                    val data =
                        withContext(Dispatchers.IO) {
                            context.contentResolver.openInputStream(uri)!!.use {
                                readBounded(it, 20 * 1024 * 1024)
                            }
                        }
                    require(data.size <= 20 * 1024 * 1024) { "手机上传文件最大 20 MiB" }
                    val name =
                        context.contentResolver
                            .query(
                                uri,
                                arrayOf(android.provider.OpenableColumns.DISPLAY_NAME),
                                null,
                                null,
                                null,
                            )
                            ?.use { if (it.moveToFirst()) it.getString(0) else "document" }
                            ?: "document"
                    w.api.upload(
                        "libraries/$library/upload",
                        data,
                        context.contentResolver.getType(uri) ?: "application/octet-stream",
                        filename = name,
                    )
                    d.reload()
                    w.notice = "资料已上传"
                }
        }
    if (d.article != null) {
        val value = d.article!!
        LazyColumn(
            Modifier.fillMaxSize(),
            contentPadding = PaddingValues(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            item {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { d.article = null }) {
                        Icon(Icons.Outlined.ArrowBack, null, Modifier.size(18.dp))
                        Text("文档")
                    }
                    Spacer(Modifier.weight(1f))
                    IconButton(
                        onClick = {
                            d.loadVersions()
                            history = true
                        }
                    ) {
                        Icon(Icons.Outlined.History, "版本历史")
                    }
                    IconButton(onClick = { pending = value to "kb_trash_document" }) {
                        Icon(Icons.Outlined.DeleteOutline, "移入回收站")
                    }
                }
            }
            item {
                Text(value.str("title"), fontSize = 25.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(8.dp))
                Caption(
                    timestamp(value.str("updated_at"), w.timezone) +
                        " · " +
                        if (value.bool("search_enabled")) "参与检索" else "仅阅读"
                )
            }
            if (
                value["editable"] != JsonPrimitive(false) &&
                    value.str("format") in listOf("html", "markdown", "text")
            )
                item {
                    OutlinedButton(onClick = { d.edit(value) }) {
                        Icon(Icons.Outlined.EditNote, null)
                        Text("编辑文章")
                    }
                }
            item {
                Panel {
                    if (value.bool("parsed_preview") && value.str("body").isBlank())
                        Caption("暂时没有解析文字，请等待后台处理完成后刷新。原件仍由服务器保存。")
                    ContentView(
                        w,
                        value.str("body"),
                        value.str("format").ifBlank { "text" },
                        onLink = { href, _ ->
                            if (href.startsWith("https://") || href.startsWith("http://"))
                                openBrowser(context, href)
                        },
                    )
                }
            }
            if (
                value["preview_cursor"] != null &&
                    value["preview_cursor"] != kotlinx.serialization.json.JsonNull
            )
                item {
                    TextButton(onClick = { d.moreArticle() }, enabled = w.busy == 0) {
                        Text("继续读取同一版本的内容")
                    }
                }
        }
    } else {
        LazyColumn(
            Modifier.fillMaxSize(),
            contentPadding = PaddingValues(20.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            item {
                Text(
                    if (d.trash) "回收站" else "你的知识空间",
                    fontSize = 25.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Spacer(Modifier.height(6.dp))
                Caption(if (d.trash) "恢复仍然需要的内容，谨慎清理其他资料。" else "让想法有处安放，让知识不断生长。")
            }
            item {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { w.task { d.edit() } }, modifier = Modifier.weight(1f)) {
                        Icon(Icons.Outlined.Add, null, Modifier.size(18.dp))
                        Text("新建文章")
                    }
                    OutlinedButton(
                        onClick = {
                            w.task {
                                d.loadDrafts()
                                draftDialog = true
                            }
                        },
                        modifier = Modifier.weight(1f),
                    ) {
                        Icon(Icons.Outlined.Drafts, null, Modifier.size(18.dp))
                        Text("草稿箱")
                    }
                    IconButton(
                        onClick = {
                            upload.launch(
                                arrayOf(
                                    "text/*",
                                    "application/pdf",
                                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                )
                            )
                        }
                    ) {
                        Icon(Icons.Outlined.UploadFile, "上传资料")
                    }
                }
            }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Choice(
                        "全部资料库",
                        d.library,
                        listOf("" to "全部资料库") + w.libraries.map { it.id to it.str("name") },
                        {
                            d.library = it
                            w.task { d.reload() }
                        },
                        Modifier.weight(1f),
                    )
                    IconButton(
                        onClick = {
                            d.trash = !d.trash
                            w.task { d.reload() }
                        }
                    ) {
                        Icon(
                            if (d.trash) Icons.Outlined.FolderOpen
                            else Icons.Outlined.DeleteOutline,
                            if (d.trash) "返回文档列表" else "查看回收站",
                        )
                    }
                }
            }
            item {
                OutlinedTextField(
                    d.query,
                    { d.query = it },
                    label = { Text("筛选已加载的文档标题") },
                    leadingIcon = { Icon(Icons.Outlined.Search, null) },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                )
            }
            items(
                d.items.filter { d.query.isBlank() || it.str("title").contains(d.query, true) },
                key = { it.id },
            ) { value ->
                OutlinedCard(
                    onClick = { if (!d.trash) d.open(value) },
                    colors =
                        CardDefaults.outlinedCardColors(
                            containerColor = MaterialTheme.colorScheme.surface
                        ),
                ) {
                    Row(
                        Modifier.fillMaxWidth().padding(16.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            Icons.Outlined.Description,
                            null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(25.dp),
                        )
                        Spacer(Modifier.width(13.dp))
                        Column(Modifier.weight(1f)) {
                            Text(
                                value.str("title"),
                                fontWeight = FontWeight.Medium,
                                lineHeight = 23.sp,
                            )
                            Spacer(Modifier.height(5.dp))
                            Caption(timestamp(value.str("updated_at"), w.timezone))
                            Caption(if (value.bool("search_enabled")) "参与检索" else "仅阅读")
                        }
                        if (d.trash) {
                            IconButton(
                                onClick = { d.lifecycleAction(value, "kb_restore_document") }
                            ) {
                                Icon(Icons.Outlined.Restore, "恢复文档")
                            }
                            IconButton(onClick = { pending = value to "kb_purge_document" }) {
                                Icon(Icons.Outlined.DeleteForever, "彻底删除")
                            }
                        } else
                            IconButton(
                                onClick = { d.lifecycleAction(value, "kb_trash_document") }
                            ) {
                                Icon(Icons.Outlined.Archive, "移入回收站")
                            }
                    }
                }
            }
            if (d.items.isEmpty())
                item {
                    EmptyState(
                        if (d.trash) "回收站是空的" else "从第一篇文档开始",
                        "你可以写一篇文章，也可以上传已有资料。",
                        Icons.Outlined.Description,
                    )
                }
            if (d.items.size < d.total)
                item {
                    TextButton(
                        onClick = { w.task { d.reload(true) } },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text("加载更多（${d.items.size} / ${d.total}）")
                    }
                }
        }
    }
    pending?.let { (value, action) ->
        ConfirmDialog(
            if (action == "kb_purge_document") "彻底删除文档？" else "移入回收站？",
            if (action == "kb_purge_document") "${value.str("title")} 的原件和索引将永久删除，无法从回收站恢复。"
            else "${value.str("title")} 会停止参与检索，可在回收站恢复。",
            { pending = null },
            {
                pending = null
                d.lifecycleAction(value, action)
            },
        )
    }
    if (draftDialog)
        Dialog(onDismissRequest = { draftDialog = false }) {
            Surface(shape = MaterialTheme.shapes.large) {
                Column(Modifier.padding(20.dp)) {
                    Text("私人草稿", fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.height(12.dp))
                    LazyColumn(Modifier.heightIn(max = 480.dp)) {
                        items(
                            d.localBuffers,
                            key = { "local:" + it.child("editor").str("draft_id") },
                        ) { local ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                OutlinedButton(
                                    onClick = {
                                        d.recoverLocal(local)
                                        draftDialog = false
                                    },
                                    modifier = Modifier.weight(1f),
                                ) {
                                    Text(
                                        "恢复本机草稿 · " +
                                            local.child("editor").str("title").ifBlank { "未命名" }
                                    )
                                }
                                IconButton(onClick = { discard = local.child("editor") to true }) {
                                    Icon(Icons.Outlined.DeleteOutline, "清理本机草稿")
                                }
                            }
                        }
                        items(d.drafts, key = { it.id }) { item ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                TextButton(
                                    onClick = {
                                        d.openDraft(item.id)
                                        draftDialog = false
                                    },
                                    modifier = Modifier.weight(1f),
                                ) {
                                    Column(Modifier.fillMaxWidth()) {
                                        Text(item.str("title").ifBlank { "未命名草稿" })
                                        Caption(timestamp(item.str("updated_at"), w.timezone))
                                    }
                                }
                                IconButton(onClick = { discard = item to false }) {
                                    Icon(Icons.Outlined.DeleteOutline, "丢弃服务器草稿")
                                }
                            }
                        }
                        if (d.drafts.isEmpty() && d.localBuffers.isEmpty())
                            item { EmptyState("还没有草稿", "写作过程会自动保存到这里。") }
                    }
                    TextButton(
                        onClick = { draftDialog = false },
                        modifier = Modifier.align(Alignment.End),
                    ) {
                        Text("关闭")
                    }
                }
            }
        }
    if (history) VersionDialog(w) { history = false }
    discard?.let { (value, local) ->
        ConfirmDialog(
            if (local) "清理本机草稿副本？" else "丢弃私人草稿？",
            if (local) "本机尚未同步的编辑将丢失。服务器已经保存的草稿仍保留。" else "此私人草稿及本机副本将被丢弃，已发布的原文不会变化。",
            { discard = null },
            {
                discard = null
                if (local) w.task { d.removeLocal(value.str("draft_id")) }
                else d.discardDraft(value)
            },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DocumentEditor(w: Workspace) {
    val d = w.documents
    val value = d.editor ?: return
    val context = LocalContext.current
    var confirm by remember { mutableStateOf(false) }
    var pendingImages by remember { mutableIntStateOf(0) }
    var image by remember { mutableStateOf<String?>(null) }
    var ticket by remember { mutableStateOf("") }
    val picker =
        rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
            if (uri != null && ticket == d.editorKey)
                w.task {
                    val token = d.editorKey
                    val data = withContext(Dispatchers.IO) { boundedImage(context, uri) }
                    if (token == d.editorKey)
                        image =
                            "data:image/jpeg;base64," + Base64.encodeToString(data, Base64.NO_WRAP)
                }
        }
    Column(Modifier.fillMaxSize().imePadding()) {
        TopAppBar(
            title = { Text("编辑文章", fontSize = 19.sp) },
            navigationIcon = {
                IconButton(onClick = { d.closeEditor() }) {
                    Icon(Icons.Outlined.ArrowBack, "保存草稿并返回")
                }
            },
            actions = {
                TextButton(
                    onClick = { confirm = true },
                    enabled =
                        !d.saving &&
                            pendingImages == 0 &&
                            value.str("title").isNotBlank() &&
                            value.str("body").isNotBlank(),
                ) {
                    Text("发布")
                }
            },
        )
        Column(Modifier.padding(horizontal = 20.dp)) {
            OutlinedTextField(
                value.str("title"),
                { d.change("title" to it) },
                label = { Text("文章标题") },
                singleLine = true,
                enabled = !d.saving,
                modifier = Modifier.fillMaxWidth(),
            )
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    d.saveStatus,
                    fontSize = 11.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f),
                )
                TextButton(onClick = { d.saveNow() }, enabled = !d.saving) {
                    Text("保存", fontSize = 12.sp)
                }
            }
            if (value.str("document_id").isEmpty())
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Choice(
                        "资料库",
                        value.str("library_id"),
                        w.libraries.map { it.id to it.str("name") },
                        { d.change("library_id" to it) },
                        Modifier.weight(1f),
                    )
                    Checkbox(value.bool("search_enabled"), { d.change("search_enabled" to it) })
                    Text("参与检索", fontSize = 12.sp)
                }
        }
        if (value.str("format") == "html")
            key(d.editorKey) {
                ContentView(
                    w,
                    value.str("body"),
                    "edit",
                    Modifier.weight(1f).padding(horizontal = 20.dp),
                    disabled = d.saving,
                    imageData = image,
                    onChanged = { html, count ->
                        pendingImages = count
                        if (html != d.editor?.str("body")) d.change("body" to html)
                    },
                    onImage = {
                        ticket = d.editorKey
                        image = null
                        picker.launch(
                            PickVisualMediaRequest(
                                ActivityResultContracts.PickVisualMedia.ImageOnly
                            )
                        )
                    },
                )
            }
        else
            OutlinedTextField(
                value.str("body"),
                { d.change("body" to it) },
                label = { Text(if (value.str("format") == "markdown") "Markdown 正文" else "正文") },
                modifier = Modifier.weight(1f).fillMaxWidth().padding(20.dp),
                enabled = !d.saving,
            )
        if (pendingImages > 0)
            Text(
                "有 $pendingImages 张图片待归档，请处理后发布。",
                fontSize = 12.sp,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(12.dp),
            )
    }
    if (confirm)
        ConfirmDialog(
            "发布文章？",
            "将把当前私人草稿保存为可阅读的文档。已有文章会保留历史版本。",
            { confirm = false },
            {
                confirm = false
                d.publish()
            },
        )
}

@Composable
private fun VersionDialog(w: Workspace, dismiss: () -> Unit) {
    val d = w.documents
    var restore by remember { mutableStateOf<String?>(null) }
    Dialog(
        onDismissRequest = dismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Surface(
            Modifier.fillMaxWidth().padding(16.dp).heightIn(max = 680.dp),
            shape = MaterialTheme.shapes.large,
        ) {
            Column(Modifier.padding(20.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "版本历史",
                        fontSize = 20.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.weight(1f),
                    )
                    IconButton(onClick = dismiss) { Icon(Icons.Outlined.Close, "关闭版本历史") }
                }
                LazyColumn(Modifier.weight(1f, false)) {
                    items(d.versions, key = { it.id }) { v ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f).padding(vertical = 12.dp)) {
                                Text(v.str("title").ifBlank { "原件版本" }, fontSize = 14.sp)
                                Caption(timestamp(v.str("created_at"), w.timezone))
                                if (v.bool("current")) Caption("当前版本")
                            }
                            TextButton(onClick = { d.compare(v.id) }) { Text("对比") }
                        }
                    }
                    d.comparison?.let { diff ->
                        item {
                            HorizontalDivider()
                            SectionLabel("与当前版本的差异")
                            diff.items("metadata").forEach {
                                Caption(
                                    "${it.str("field")}：${it.str("before")} → ${it.str("after")}"
                                )
                            }
                            diff
                                .items("blocks")
                                .filter { it.str("kind") != "equal" }
                                .forEach { block ->
                                    Surface(
                                        color = MaterialTheme.colorScheme.surfaceVariant,
                                        shape = MaterialTheme.shapes.small,
                                        modifier = Modifier.padding(vertical = 5.dp),
                                    ) {
                                        Column(Modifier.padding(10.dp)) {
                                            block.strings("before").forEach {
                                                Text(
                                                    "− $it",
                                                    color = MaterialTheme.colorScheme.error,
                                                    fontSize = 13.sp,
                                                )
                                            }
                                            block.strings("after").forEach {
                                                Text(
                                                    "+ $it",
                                                    color = MaterialTheme.colorScheme.primary,
                                                    fontSize = 13.sp,
                                                )
                                            }
                                        }
                                    }
                                }
                            if (!diff.bool("content_changed")) Caption("正文没有变化")
                            if (diff.bool("images_changed")) Caption("图片也有变化，请核对原文。")
                            Button(onClick = { restore = diff.child("before").id }) {
                                Text("恢复所选历史版本")
                            }
                        }
                    }
                    if (d.versions.isEmpty()) item { EmptyState("暂无历史版本", "后续发布会保留原件版本。") }
                }
            }
        }
    }
    restore?.let { id ->
        ConfirmDialog(
            "确认恢复历史版本？",
            "将以所选版本创建新的当前版本，已有历史继续保留。",
            { restore = null },
            {
                restore = null
                d.restoreVersion(id)
            },
        )
    }
}
