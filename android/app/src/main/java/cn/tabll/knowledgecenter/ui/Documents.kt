package cn.tabll.knowledgecenter.ui

import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.Article
import androidx.compose.material.icons.automirrored.outlined.ManageSearch
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.TextFieldValue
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
    var tool by remember(w.accountScope) { mutableStateOf<PageTool?>(null) }
    tool?.let { DocumentToolDialog(w, it) { tool = null } }
    val listState = rememberLazyListState()
    var titleOffset by remember(w.accountScope, d.search) { mutableIntStateOf(0) }
    val results = rememberDocumentResults(w, titleOffset)
    val searching = !d.trash && d.search.active
    LaunchedEffect(d.search, d.trash, titleOffset) {
        if (d.article == null) listState.scrollToItem(0)
    }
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
                    require(library.isNotEmpty()) { tr("请先选择资料库") }
                    val data =
                        withContext(Dispatchers.IO) {
                            context.contentResolver.openInputStream(uri)!!.use {
                                readBounded(it, 20 * 1024 * 1024)
                            }
                        }
                    require(data.size <= 20 * 1024 * 1024) { tr("手机上传文件最大 20 MiB") }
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
                    w.notice = tr("资料已上传")
                }
        }
    if (d.article != null) {
        val value = d.article!!
        val evidence = d.evidence
        val reader = rememberLazyListState()
        LaunchedEffect(value.id, d.anchor) { reader.scrollToItem(0) }
        LazyColumn(
            Modifier.fillMaxSize(),
            state = reader,
            contentPadding = PaddingValues(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            item {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { d.back() }) {
                        Icon(Icons.AutoMirrored.Outlined.ArrowBack, null, Modifier.size(18.dp))
                        Text(tr("文档"))
                    }
                    Spacer(Modifier.weight(1f))
                    if (evidence == null) {
                        if (value.bool("search_enabled")) IconButton(onClick = {
                            d.searchWithin(value)
                            w.task { listState.scrollToItem(0) }
                        }) {
                            Icon(Icons.AutoMirrored.Outlined.ManageSearch, tr("搜索本页及子页"))
                        }
                        IconButton(onClick = {
                            d.loadVersions()
                            history = true
                        }) {
                            Icon(Icons.Outlined.History, tr("版本历史"))
                        }
                        IconButton(onClick = { pending = value to "kb_trash_document" }) {
                            Icon(Icons.Outlined.DeleteOutline, tr("移入回收站"))
                        }
                    }
                }
            }
            item {
                Text(value.str("title"), fontSize = 25.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(8.dp))
                if (evidence == null) {
                    Caption(
                        timestamp(value.str("updated_at"), w.timezone) +
                            " · " +
                            if (value.bool("search_enabled")) tr("参与检索") else tr("仅阅读")
                    )
                    if (value.bool("parsed_preview"))
                        value.items().firstOrNull()?.let {
                            val warning = DocumentEvidence.freshness(it)
                            if (warning.isNotEmpty()) Caption(warning)
                        }
                }
            }
            if (evidence != null)
                item { PinnedExcerpt(w, evidence) { d.open(value) } }
            if (
                evidence == null && value["editable"] != JsonPrimitive(false) &&
                    value.str("format") in listOf("html", "markdown", "text")
            )
                item {
                    d.anchor?.let { PageExcerpt(w, value, it) }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { d.edit(value) }, modifier = Modifier.weight(1f)) {
                            Text(tr("编辑文章"))
                        }
                        Button(
                            onClick = { tool = PageTool.Blocks(value, d.anchor) },
                            modifier = Modifier.weight(1f).testTag("article.blocks"),
                        ) { Text(if (value.bool("search_enabled")) tr("段落与 AI") else tr("段落链接")) }
                    }
                    TextButton(onClick = { tool = PageTool.Templates(value.str("library_id"), value) }) {
                        Icon(Icons.Outlined.ContentCopy, null, Modifier.size(18.dp))
                        Text(tr("保存为模板"))
                    }
                }
            item {
                Panel {
                    if (value.bool("original_unavailable"))
                        Caption(tr("原件暂不可读，以下是同一修订的解析文字。"))
                    if (value.bool("parsed_preview") && value.str("body").isBlank())
                        Caption(tr("暂时没有解析文字，请等待后台处理完成后刷新。原件仍由服务器保存。"))
                    ContentView(
                        w,
                        value.str("body"),
                        value.str("format").ifBlank { "text" },
                        onLink = { href, _ ->
                            val reference = PageReference.parse(href)
                            if (reference != null) d.follow(reference)
                            else if (href.startsWith("https://") || href.startsWith("http://"))
                                openBrowser(context, href)
                        },
                    )
                }
            }
            if (evidence == null) item { PageRelations(w, value.id) }
            if (
                value["preview_cursor"] != null &&
                    value["preview_cursor"] != kotlinx.serialization.json.JsonNull
            )
                item {
                    TextButton(onClick = { d.moreArticle() }, enabled = w.busy == 0) {
                        Text(tr("继续读取同一版本的内容"))
                    }
                }
        }
    } else {
        LazyColumn(
            Modifier.fillMaxSize().testTag("documents.list"),
            state = listState,
            contentPadding = PaddingValues(20.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            item {
                WorkspaceHeading(
                    if (d.trash) tr("回收站") else tr("我的资料"),
                    when {
                        d.trash -> tr("可恢复到原资料库，彻底删除后无法找回。")
                        searching -> tr("显示 {0} 份文档", results.groups.size)
                        else -> tr("已加载 {0} 份资料", d.items.size)
                    },
                )
            }
            item {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { w.task { d.edit() } }, modifier = Modifier.weight(1f)) {
                        Icon(Icons.Outlined.Add, null, Modifier.size(18.dp))
                        Text(tr("新建文章"))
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
                        Text(tr("草稿箱"))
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
                        Icon(Icons.Outlined.UploadFile, tr("上传资料"))
                    }
                }
            }
            if (!d.trash) item {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                    TextButton(onClick = { tool = PageTool.Templates(d.library) }) {
                        Icon(Icons.Outlined.Dashboard, null, Modifier.size(18.dp))
                        Text(tr("空间模板"))
                    }
                    TextButton(onClick = { tool = PageTool.Inbox() }) {
                        Icon(Icons.Outlined.RateReview, null, Modifier.size(18.dp))
                        Text(tr("修改建议"))
                    }
                }
            }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Choice(
                        tr("全部资料库"),
                        d.library,
                        listOf("" to tr("全部资料库")) + w.libraries.map { it.id to it.str("name") },
                        {
                            d.library = it
                            w.task { d.reload() }
                        },
                        Modifier.weight(1f),
                    )
                    IconButton(onClick = { d.toggleTrash() }) {
                        Icon(
                            if (d.trash) Icons.Outlined.FolderOpen
                            else Icons.Outlined.DeleteOutline,
                            if (d.trash) tr("返回文档列表") else tr("查看回收站"),
                        )
                    }
                }
            }
            item {
                if (d.trash) WorkspaceSearch(d.trashQuery, tr("筛选已加载的文档标题")) { d.trashQuery = it }
                else DocumentSearchControls(d)
            }
            if (searching) {
                if (results.loading) item { Caption(tr("正在检索…")) }
                else if (results.error.isNotEmpty()) item {
                    Text(results.error, color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { results.retry++ }) { Text(tr("重试")) }
                }
                else {
                    items(results.notices) { Caption(it) }
                    if (results.groups.isEmpty()) item {
                        EmptyState(tr("没有找到相关资料"), tr("试试其他关键词。"), Icons.Outlined.Search)
                    }
                    items(results.groups, key = { "hit:" + it.first().id }) { hits ->
                        DocumentResultCard(w, hits)
                    }
                    if (d.search.mode == "title" && (titleOffset > 0 || results.total > 20)) item {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween) {
                            TextButton(onClick = { titleOffset -= 20 }, enabled = titleOffset > 0) { Text(tr("上一页")) }
                            Caption((titleOffset / 20 + 1).toString() + " / " + maxOf(1, (results.total + 19) / 20))
                            TextButton(onClick = { titleOffset += 20 },
                                enabled = titleOffset < 100000 && titleOffset + 20 < results.total) { Text(tr("下一页")) }
                        }
                    }
                }
                return@LazyColumn
            }
            items(
                d.items.filter { !d.trash || d.trashQuery.isBlank() || it.str("title").contains(d.trashQuery, true) },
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
                        RecordSymbol(
                            if (value.str("format") == "html") Icons.AutoMirrored.Outlined.Article
                            else Icons.Outlined.Description
                        )
                        Spacer(Modifier.width(13.dp))
                        Column(Modifier.weight(1f)) {
                            Text(
                                value.str("title"),
                                fontWeight = FontWeight.Medium,
                                lineHeight = 23.sp,
                            )
                            Spacer(Modifier.height(5.dp))
                            Caption(
                                timestamp(value.str("updated_at"), w.timezone).take(16) +
                                    if (value.bool("search_enabled")) tr(" · 参与检索")
                                    else tr(" · 仅阅读")
                            )
                        }
                        if (d.trash) {
                            IconButton(
                                onClick = { d.lifecycleAction(value, "kb_restore_document") }
                            ) {
                                Icon(Icons.Outlined.Restore, tr("恢复文档"))
                            }
                            IconButton(onClick = { pending = value to "kb_purge_document" }) {
                                Icon(Icons.Outlined.DeleteForever, tr("彻底删除"))
                            }
                        } else
                            IconButton(
                                onClick = { d.lifecycleAction(value, "kb_trash_document") }
                            ) {
                                Icon(Icons.Outlined.Archive, tr("移入回收站"))
                            }
                    }
                }
            }
            if (d.items.isEmpty())
                item {
                    EmptyState(
                        if (d.trash) tr("回收站是空的") else tr("从第一篇文档开始"),
                        tr("你可以写一篇文章，也可以上传已有资料。"),
                        Icons.Outlined.Description,
                    )
                }
            if (d.items.size < d.total)
                item {
                    TextButton(
                        onClick = { w.task { d.reload(true) } },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(tr("加载更多（{0} / {1}）", d.items.size, d.total))
                    }
                }
        }
    }
    pending?.let { (value, action) ->
        ConfirmDialog(
            if (action == "kb_purge_document") tr("彻底删除文档？") else tr("移入回收站？"),
            if (action == "kb_purge_document") tr("{0} 的原件和索引将永久删除，无法从回收站恢复。", value.str("title"))
            else tr("{0} 会停止参与检索，可在回收站恢复。", value.str("title")),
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
                    Text(tr("私人草稿"), fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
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
                                        tr("恢复本机草稿 · ") +
                                            local.child("editor").str("title").ifBlank { tr("未命名") }
                                    )
                                }
                                IconButton(onClick = { discard = local.child("editor") to true }) {
                                    Icon(Icons.Outlined.DeleteOutline, tr("清理本机草稿"))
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
                                        Text(item.str("title").ifBlank { tr("未命名草稿") })
                                        Caption(timestamp(item.str("updated_at"), w.timezone))
                                    }
                                }
                                IconButton(onClick = { discard = item to false }) {
                                    Icon(Icons.Outlined.DeleteOutline, tr("丢弃服务器草稿"))
                                }
                            }
                        }
                        if (d.drafts.isEmpty() && d.localBuffers.isEmpty())
                            item { EmptyState(tr("还没有草稿"), tr("写作过程会自动保存到这里。")) }
                    }
                    TextButton(
                        onClick = { draftDialog = false },
                        modifier = Modifier.align(Alignment.End),
                    ) {
                        Text(tr("关闭"))
                    }
                }
            }
        }
    if (history) VersionDialog(w) { history = false }
    discard?.let { (value, local) ->
        ConfirmDialog(
            if (local) tr("清理本机草稿副本？") else tr("丢弃私人草稿？"),
            if (local) tr("本机尚未同步的编辑将丢失。服务器已经保存的草稿仍保留。") else tr("此私人草稿及本机副本将被丢弃，已发布的原文不会变化。"),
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
    var links by remember(d.editorKey) { mutableStateOf(false) }
    var insertion by remember(d.editorKey) { mutableStateOf<PageLinkInsertion?>(null) }
    var plain by remember(d.editorKey) {
        val body = if (value.str("format") == "html") "" else value.str("body")
        mutableStateOf(TextFieldValue(body, TextRange(body.length)))
    }
    if (links) {
        PageLinkPicker(w, value.str("library_id"), { links = false }) { choice ->
            if (value.str("format") == "html") insertion = choice
            else {
                val (body, caret) = choice.insert(
                    plain.text, value.str("format"), plain.selection.min, plain.selection.max,
                )
                plain = TextFieldValue(body, TextRange(caret))
                d.change("body" to body)
            }
            links = false
        }
    }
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
            title = { Text(tr("编辑文章"), fontSize = 19.sp) },
            navigationIcon = {
                IconButton(onClick = { d.closeEditor() }) {
                    Icon(Icons.AutoMirrored.Outlined.ArrowBack, tr("保存草稿并返回"))
                }
            },
            actions = {
                IconButton(onClick = { links = true }, enabled = !d.saving, modifier = Modifier.testTag("article.link")) {
                    Icon(Icons.Outlined.Link, tr("插入站内链接"))
                }
                TextButton(
                    onClick = { confirm = true },
                    enabled =
                        !d.saving &&
                            pendingImages == 0 &&
                            value.str("title").isNotBlank() &&
                            value.str("body").isNotBlank(),
                ) {
                    Text(tr("发布"))
                }
            },
        )
        Column(Modifier.padding(horizontal = 20.dp)) {
            OutlinedTextField(
                value.str("title"),
                { d.change("title" to it) },
                label = { Text(tr("文章标题")) },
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
                    Text(tr("保存"), fontSize = 12.sp)
                }
            }
            if (value.str("document_id").isEmpty())
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Choice(
                        tr("资料库"),
                        value.str("library_id"),
                        w.libraries.map { it.id to it.str("name") },
                        { d.change("library_id" to it) },
                        Modifier.weight(1f),
                    )
                    Checkbox(value.bool("search_enabled"), { d.change("search_enabled" to it) })
                    Text(tr("参与检索"), fontSize = 12.sp)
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
                    insertion = insertion,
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
                plain,
                {
                    if (it.text != plain.text) d.change("body" to it.text)
                    plain = it
                },
                label = {
                    Text(if (value.str("format") == "markdown") tr("Markdown 正文") else tr("正文"))
                },
                modifier = Modifier.weight(1f).fillMaxWidth().padding(20.dp),
                enabled = !d.saving,
            )
        if (pendingImages > 0)
            Text(
                tr("有 {0} 张图片待归档，请处理后发布。", pendingImages),
                fontSize = 12.sp,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(12.dp),
            )
    }
    if (confirm)
        ConfirmDialog(
            tr("发布文章？"),
            tr("将把当前私人草稿保存为可阅读的文档。已有文章会保留历史版本。"),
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
                        tr("版本历史"),
                        fontSize = 20.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.weight(1f),
                    )
                    IconButton(onClick = dismiss) { Icon(Icons.Outlined.Close, tr("关闭版本历史")) }
                }
                LazyColumn(Modifier.weight(1f, false)) {
                    items(d.versions, key = { it.id }) { v ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f).padding(vertical = 12.dp)) {
                                Text(v.str("title").ifBlank { tr("原件版本") }, fontSize = 14.sp)
                                Caption(timestamp(v.str("created_at"), w.timezone))
                                if (v.bool("current")) Caption(tr("当前版本"))
                            }
                            TextButton(onClick = { d.compare(v.id) }) { Text(tr("对比")) }
                        }
                    }
                    d.comparison?.let { diff ->
                        item {
                            HorizontalDivider()
                            SectionLabel(tr("与当前版本的差异"))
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
                            if (!diff.bool("content_changed")) Caption(tr("正文没有变化"))
                            if (diff.bool("images_changed")) Caption(tr("图片也有变化，请核对原文。"))
                            Button(onClick = { restore = diff.child("before").id }) {
                                Text(tr("恢复所选历史版本"))
                            }
                        }
                    }
                    if (d.versions.isEmpty()) item { EmptyState(tr("暂无历史版本"), tr("后续发布会保留原件版本。")) }
                }
            }
        }
    }
    restore?.let { id ->
        ConfirmDialog(
            tr("确认恢复历史版本？"),
            tr("将以所选版本创建新的当前版本，已有历史继续保留。"),
            { restore = null },
            {
                restore = null
                d.restoreVersion(id)
            },
        )
    }
}
