package cn.tabll.knowledgecenter.ui

import android.graphics.BitmapFactory
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.nestedscroll.*
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import cn.tabll.knowledgecenter.core.*
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.*

@Composable
fun AssistantScreen(w: Workspace) {
    val a = w.assistant
    val list = rememberLazyListState()
    var options by remember { mutableStateOf(false) }
    var source by remember { mutableStateOf<Obj?>(null) }
    val context = LocalContext.current
    val focus = LocalFocusManager.current
    val uiScope = rememberCoroutineScope()
    var followLatest by remember(a.conversation) { mutableStateOf(true) }
    val scrollControl =
        remember(a.conversation) {
            object : NestedScrollConnection {
                override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
                    if (source == NestedScrollSource.UserInput && available.y > 0)
                        followLatest = false
                    return Offset.Zero
                }

                override fun onPostScroll(
                    consumed: Offset,
                    available: Offset,
                    source: NestedScrollSource,
                ): Offset {
                    if (source == NestedScrollSource.UserInput && !list.canScrollForward)
                        followLatest = true
                    return Offset.Zero
                }
            }
        }
    val characters = a.draft.codePointCount(0, a.draft.length)
    var photoTicket by remember { mutableStateOf("") }
    val picker =
        rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
            if (uri != null && photoTicket == a.ticket)
                w.task {
                    val ticket = a.ticket
                    val data = withContext(Dispatchers.IO) { boundedImage(context, uri) }
                    if (ticket != a.ticket) return@task
                    val image =
                        w.api.upload("assistant/images/${UUID.randomUUID()}", data, "image/jpeg")
                    if (ticket == a.ticket) a.images = a.images + image
                }
        }
    val last = a.runs.lastOrNull()
    LaunchedEffect(last?.id, a.conversation) {
        if (a.runs.isNotEmpty()) {
            followLatest = true
            list.scrollToItem((list.layoutInfo.totalItemsCount - 1).coerceAtLeast(0))
        }
    }
    // Observe measured height too: Markdown/WebView grows after the SSE event has been applied.
    LaunchedEffect(a.conversation) {
        snapshotFlow {
                Triple(
                    list.layoutInfo.totalItemsCount,
                    list.layoutInfo.visibleItemsInfo.lastOrNull()?.let { it.offset + it.size } ?: 0,
                    list.canScrollForward,
                )
            }
            .collect { (count, _, forward) ->
                if (followLatest && forward && count > 0 && !list.isScrollInProgress)
                    list.scrollToItem(count - 1)
            }
    }
    LaunchedEffect(last?.long("event_seq")) {
        if (followLatest && list.layoutInfo.totalItemsCount > 0 && !list.isScrollInProgress)
            list.scrollToItem(list.layoutInfo.totalItemsCount - 1)
    }
    Column(Modifier.fillMaxSize().imePadding()) {
        if (a.runs.isEmpty())
            Column(
                Modifier.weight(1f)
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .padding(28.dp),
                verticalArrangement = Arrangement.Center,
            ) {
                Icon(
                    Icons.Outlined.AutoAwesome,
                    null,
                    Modifier.size(38.dp),
                    tint = MaterialTheme.colorScheme.primary,
                )
                Spacer(Modifier.height(20.dp))
                Text("今天，想梳理些什么？", fontSize = 25.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(12.dp))
                Caption("从你的资料出发，把想法整理成清晰的答案与行动。")
                Spacer(Modifier.height(30.dp))
                listOf("帮我梳理资料中的重点", "根据资料整理一份成果文档", "创建一个新的待办清单").forEach { prompt ->
                    OutlinedCard(
                        onClick = { a.draft = prompt },
                        modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp),
                        colors =
                            CardDefaults.outlinedCardColors(
                                containerColor = MaterialTheme.colorScheme.surface
                            ),
                    ) {
                        Row(
                            Modifier.padding(16.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(prompt, Modifier.weight(1f), fontSize = 14.sp)
                            Icon(Icons.Outlined.NorthWest, null, Modifier.size(17.dp))
                        }
                    }
                }
                if (w.synthetic) {
                    Spacer(Modifier.height(20.dp))
                    Caption("合成预览 · 回答、识别与工具演示均使用测试数据")
                }
            }
        else
            LazyColumn(
                Modifier.weight(1f)
                    .fillMaxWidth()
                    .nestedScroll(scrollControl)
                    .testTag("assistant.messages"),
                state = list,
                contentPadding = PaddingValues(horizontal = 20.dp, vertical = 16.dp),
                verticalArrangement = Arrangement.spacedBy(28.dp),
            ) {
                if (a.runsMore)
                    item {
                        TextButton(
                            onClick = {
                                followLatest = false
                                a.older()
                            },
                            enabled = w.busy == 0,
                        ) {
                            Text("查看更早的消息")
                        }
                    }
                items(a.runs, key = { it.id }) { run ->
                    RunView(w, run) { id ->
                        w.task { source = w.api.call("assistant/sources/$id") }
                    }
                }
                if (a.artifacts.isNotEmpty()) item { ArtifactsPanel(w) }
                item(key = "latest") { Spacer(Modifier.height(1.dp)) }
            }
        if (!followLatest && a.runs.isNotEmpty()) {
            FilledTonalButton(
                onClick = {
                    followLatest = true
                    uiScope.launch {
                        list.animateScrollToItem(
                            (list.layoutInfo.totalItemsCount - 1).coerceAtLeast(0)
                        )
                    }
                },
                modifier = Modifier.align(Alignment.CenterHorizontally).testTag("assistant.latest"),
            ) {
                Icon(Icons.Outlined.ArrowDownward, null, Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text("回到最新")
            }
        }
        a.streamNotice?.let {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(it, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = { a.active?.let { a.resume(it.id) } }) { Text("继续接收") }
            }
        }
        Surface(
            Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 10.dp),
            shape = RoundedCornerShape(24.dp),
            color = MaterialTheme.colorScheme.surface,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
        ) {
            Column(Modifier.padding(12.dp)) {
                if (a.images.isNotEmpty())
                    Row(
                        Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        a.images.forEach { image ->
                            Box {
                                PrivateImage(w, image.id, Modifier.size(64.dp))
                                IconButton(
                                    onClick = {
                                        a.removeImage(image.id)
                                    },
                                    modifier = Modifier.align(Alignment.TopEnd).size(48.dp),
                                ) {
                                    Icon(Icons.Outlined.Close, "移除图片", Modifier.size(16.dp))
                                }
                            }
                        }
                    }
                TextField(
                    value = a.draft,
                    enabled = !a.sending,
                    onValueChange = { a.draft = it },
                    placeholder = {
                        Text(
                            if (a.models.isEmpty()) "等待管理员配置模型" else "向助手提问，或分享一个想法…",
                            fontSize = 15.sp,
                        )
                    },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 64.dp, max = 160.dp),
                    maxLines = 6,
                    colors =
                        TextFieldDefaults.colors(
                            focusedContainerColor = MaterialTheme.colorScheme.surface,
                            unfocusedContainerColor = MaterialTheme.colorScheme.surface,
                            focusedIndicatorColor = androidx.compose.ui.graphics.Color.Transparent,
                            unfocusedIndicatorColor =
                                androidx.compose.ui.graphics.Color.Transparent,
                        ),
                )
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(
                        onClick = {
                            photoTicket = a.ticket
                            picker.launch(
                                PickVisualMediaRequest(
                                    ActivityResultContracts.PickVisualMedia.ImageOnly
                                )
                            )
                        },
                        enabled =
                            a.model.bool("supports_images") &&
                                a.images.size < 4 &&
                                !a.sending &&
                                a.active == null,
                    ) {
                        Icon(Icons.Outlined.AddPhotoAlternate, "添加图片")
                    }
                    IconButton(onClick = { options = true }) {
                        Icon(Icons.Outlined.Tune, "模型与工具设置")
                    }
                    Text(
                        a.model.str("name").ifBlank { "选择模型" }.removePrefix("Synthetic · "),
                        fontSize = 12.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier =
                            Modifier.weight(1f)
                                .heightIn(min = 48.dp)
                                .wrapContentHeight()
                                .clickable { options = true },
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    IconButton(
                        onClick = {
                            focus.clearFocus()
                            w.speech.open()
                        },
                        enabled = !a.sending && a.active == null,
                    ) {
                        Icon(Icons.Outlined.Mic, "语音输入")
                    }
                    FilledIconButton(
                        onClick = {
                            focus.clearFocus()
                            followLatest = true
                            if (a.active != null) a.stop() else a.send()
                        },
                        enabled =
                            a.active != null ||
                                (!a.sending &&
                                    characters <= 16000 &&
                                    (a.images.isEmpty() || a.model.bool("supports_images")) &&
                                    a.modelId.isNotEmpty() &&
                                    (a.draft.isNotBlank() || a.images.isNotEmpty())),
                    ) {
                        Icon(
                            if (a.active != null) Icons.Outlined.Stop
                            else Icons.Outlined.ArrowUpward,
                            if (a.active != null) "停止生成" else "发送消息",
                        )
                    }
                }
                if (characters >= 14000)
                    Text(
                        "$characters / 16000 字符",
                        style = MaterialTheme.typography.labelSmall,
                        color =
                            if (characters > 16000) MaterialTheme.colorScheme.error
                            else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
            }
        }
    }
    if (options) AssistantOptions(w) { options = false }
    source?.let { value ->
        AlertDialog(
            onDismissRequest = { source = null },
            title = { Text(value.str("title").ifBlank { "引用来源" }) },
            text = {
                Column(Modifier.heightIn(max = 450.dp).verticalScroll(rememberScrollState())) {
                    Caption("实际引用的资料版本")
                    Text(value.str("text").ifBlank { "来源内容暂不可用" }, fontSize = 14.sp)
                }
            },
            confirmButton = { TextButton(onClick = { source = null }) { Text("关闭") } },
        )
    }
}

@Composable
fun PrivateImage(w: Workspace, id: String, modifier: Modifier) {
    var bitmap by remember(id, w.api.scope) { mutableStateOf<android.graphics.Bitmap?>(null) }
    LaunchedEffect(id, w.api.scope) {
        runCatching {
            val data = w.api.bytes("assistant/images/$id")
            bitmap =
                withContext(Dispatchers.IO) { BitmapFactory.decodeByteArray(data, 0, data.size) }
        }
    }
    DisposableEffect(id) { onDispose { bitmap = null } }
    bitmap?.let { Image(it.asImageBitmap(), "附件图片", modifier) }
        ?: Box(
            modifier.background(
                MaterialTheme.colorScheme.surfaceVariant,
                RoundedCornerShape(10.dp),
            ),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Outlined.Image, null)
        }
}

@Composable
private fun RunView(w: Workspace, run: Obj, source: (String) -> Unit) {
    val clipboard = LocalClipboardManager.current
    var usage by remember { mutableStateOf(false) }
    var details by remember { mutableStateOf(false) }
    val context = LocalContext.current
    Column(Modifier.fillMaxWidth()) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            Surface(
                shape = RoundedCornerShape(20.dp),
                color = MaterialTheme.colorScheme.primaryContainer,
                modifier = Modifier.widthIn(max = 540.dp),
            ) {
                Column(Modifier.padding(horizontal = 18.dp, vertical = 14.dp)) {
                    if (run.items("images").isNotEmpty())
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            run.items("images").forEach {
                                PrivateImage(w, it.id, Modifier.size(58.dp))
                            }
                        }
                    if (run.str("prompt").isNotEmpty())
                        Text(run.str("prompt"), fontSize = 16.sp, lineHeight = 25.sp)
                }
            }
        }
        Spacer(Modifier.height(22.dp))
        val work = run.items("blocks").filter { it.str("kind") != "text" }
        if (work.isNotEmpty()) {
            TextButton(onClick = { details = !details }, contentPadding = PaddingValues(0.dp)) {
                Icon(Icons.Outlined.Troubleshoot, null, Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text(
                    if (run.str("state") in listOf("queued", "running")) "正在处理 · ${work.size} 项过程"
                    else "思考与工具过程 · ${work.size} 项",
                    fontSize = 13.sp,
                )
                Icon(if (details) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore, null)
            }
            work.forEach { block ->
                if (block.str("state") in setOf("pending", "unknown") || details) {
                    if (block.str("kind") == "tool") ToolCard(w, block)
                    else {
                        Caption(if (block.str("kind") == "reasoning") "思考摘要" else "工具参数")
                        Text(
                            block.str("text"),
                            fontSize = 13.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(vertical = 8.dp),
                        )
                    }
                }
            }
        }
        val text =
            run.items("blocks")
                .filter { it.str("kind") == "text" }
                .joinToString("\n\n") { it.str("text") }
        if (text.isNotEmpty())
            ContentView(
                w,
                text,
                sources = run.items("sources"),
                onLink = { href, id ->
                    if (id.isNotEmpty()) source(id)
                    else if (href.startsWith("https://") || href.startsWith("http://"))
                        openBrowser(context, href)
                },
            )
        else if (run.str("state") in listOf("queued", "running")) {
            Row(
                Modifier.padding(vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                CircularProgressIndicator(Modifier.size(15.dp), strokeWidth = 2.dp)
                Spacer(Modifier.width(10.dp))
                Caption("正在组织回答…")
            }
        }
        if (run.str("notice").isNotEmpty())
            Caption(run.str("notice"))
        if (run.str("error").isNotEmpty())
            Text(run.str("error"), color = MaterialTheme.colorScheme.error, fontSize = 13.sp)
        FlowRow(verticalArrangement = Arrangement.Center) {
            val model = run.child("model")
            val modelName = model.str("name").ifBlank { model.str("model") }.take(22)
            Caption(
                listOf(modelName, stateName(run.str("state")))
                    .filter { it.isNotBlank() }
                    .joinToString(" · ")
            )
            IconButton(
                onClick = { clipboard.setText(AnnotatedString(text)) },
                enabled = text.isNotEmpty(),
                modifier = Modifier.size(36.dp),
            ) {
                Icon(Icons.Outlined.ContentCopy, "复制回复", Modifier.size(16.dp))
            }
            Box {
                IconButton(onClick = { usage = true }, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Outlined.DataUsage, "Token 用量", Modifier.size(16.dp))
                }
                DropdownMenu(usage, { usage = false }) {
                    val all = w.assistant.runs.flatMap { it.items("usage") }
                    listOf(
                            "input_tokens" to "输入",
                            "output_tokens" to "输出",
                            "cache_read_tokens" to "缓存读取",
                            "cache_write_tokens" to "缓存写入",
                            "reasoning_tokens" to "思考",
                            "total_tokens" to "合计",
                        )
                        .forEach { (key, label) ->
                            val complete =
                                all.isNotEmpty() &&
                                    all.all { it[key] != null && it[key] != JsonNull }
                            DropdownMenuItem(
                                text = {
                                    Text(
                                        "$label    ${if(complete)all.sumOf{it.long(key)}.toString() else "未完整报告"}"
                                    )
                                },
                                onClick = {},
                            )
                        }
                    Text(
                        if (w.assistant.runsMore) "已加载消息合计；可加载更早消息继续汇总" else "本次对话合计；缓存与思考不重复相加",
                        fontSize = 11.sp,
                        modifier = Modifier.padding(12.dp),
                    )
                }
            }
        }
    }
}

private fun stateName(state: String) =
    mapOf(
        "queued" to "排队中",
        "running" to "生成中",
        "awaiting_approval" to "等待审批",
        "completed" to "已完成",
        "failed" to "未完成",
        "canceled" to "已停止",
        "interrupted" to "已中断",
        "proposed" to "准备调用",
        "pending" to "等待审批",
        "approved" to "已允许",
        "executing" to "正在调用",
        "denied" to "已拒绝",
        "expired" to "已过期",
        "unknown" to "结果待核对",
    )[state] ?: state

@Composable
private fun ToolCard(w: Workspace, value: Obj) {
    val preview = value.child("preview")
    val state = value.str("state")
    val label = preview.str("label").ifBlank { preview.str("summary").ifBlank { value.str("name") } }
    val risk = preview.str("risk")
    val targets = preview.items("targets")
    val diffBlocks = preview.child("diff").items("blocks").filter { it.str("kind") != "equal" }
    val expiresAt = value.str("approval_expires_at")
    OutlinedCard(
        Modifier.fillMaxWidth().padding(vertical = 6.dp),
        colors =
            CardDefaults.outlinedCardColors(containerColor = MaterialTheme.colorScheme.surface),
    ) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    Icons.Outlined.BuildCircle,
                    null,
                    Modifier.size(19.dp),
                    tint = MaterialTheme.colorScheme.primary,
                )
                Spacer(Modifier.width(8.dp))
                Text(
                    label,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Medium,
                    modifier = Modifier.weight(1f),
                )
                Caption(stateName(state))
            }
            if (risk.isNotEmpty() && state == "pending") {
                Spacer(Modifier.height(8.dp))
                Text(risk, fontSize = 13.sp)
            }
            if (targets.isNotEmpty()) {
                Spacer(Modifier.height(6.dp))
                targets.forEach { target ->
                    Caption("• ${target.str("title").ifBlank { target.id }}")
                }
            }
            if (diffBlocks.isNotEmpty()) {
                Spacer(Modifier.height(6.dp))
                diffBlocks.take(10).forEach { block ->
                    block.strings("before").forEach {
                        Text("− $it", color = MaterialTheme.colorScheme.error, fontSize = 12.sp)
                    }
                    block.strings("after").forEach {
                        Text("+ $it", color = MaterialTheme.colorScheme.primary, fontSize = 12.sp)
                    }
                }
            }
            if (expiresAt.isNotEmpty() && state == "pending") {
                Spacer(Modifier.height(6.dp))
                Caption("仅允许这一次操作 · 有效期至 ${timestamp(expiresAt, w.timezone)}")
            }
            Text(
                value["arguments"]?.toString().orEmpty(),
                fontSize = 12.sp,
                modifier = Modifier.padding(vertical = 8.dp),
            )
            if (state == "pending")
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedButton(
                        onClick = { w.assistant.approve(value, false) },
                        enabled = w.busy == 0,
                    ) {
                        Text("拒绝")
                    }
                    Button(onClick = { w.assistant.approve(value, true) }, enabled = w.busy == 0) {
                        Text(if (value.str("name").contains("purge")) "允许彻底删除" else "允许本次操作")
                    }
                }
            if (state == "unknown")
                Text(
                    "操作可能已经生效。请到对应服务核对结果，不要直接重复执行。",
                    color = MaterialTheme.colorScheme.error,
                    fontSize = 12.sp,
                )
        }
    }
}

@Composable
private fun AssistantOptions(w: Workspace, dismiss: () -> Unit) {
    val a = w.assistant
    AlertDialog(
        onDismissRequest = dismiss,
        title = { Text("对话设置") },
        text = {
            Column(Modifier.heightIn(max = 520.dp).verticalScroll(rememberScrollState())) {
                Caption("模型由管理员统一配置")
                Choice(
                    "选择模型",
                    a.modelId,
                    a.models.map { it.id to it.str("name") },
                    {
                        a.modelId = it
                        a.reasoning = "default"
                    },
                )
                SectionLabel("思考级别")
                Choice(
                    "模型默认",
                    a.reasoning,
                    a.model
                        .strings("reasoning_options")
                        .ifEmpty { listOf("default") }
                        .map {
                            it to
                                (mapOf(
                                    "default" to "模型默认",
                                    "none" to "关闭",
                                    "low" to "低",
                                    "medium" to "中",
                                    "high" to "高",
                                    "max" to "最高",
                                )[it] ?: it)
                        },
                    { a.reasoning = it },
                )
                SectionLabel("工具范围")
                val restrictedScope = a.sourceScope.str("mode") != "all"
                listOf(
                        "knowledge" to "文档知识库",
                        "todos" to "待办",
                        "finance" to "账本",
                        "calendar" to "日历",
                        "secret_metadata" to "凭据目录（无明文）",
                    )
                    .forEach { (id, label) ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(
                                id in a.modules,
                                { a.modules = if (it) a.modules + id else a.modules - id },
                                enabled = !restrictedScope || id in setOf("knowledge", "todos"),
                            )
                            Text(label)
                        }
                    }
                if (a.webAvailable) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(
                            "web" in a.modules && !restrictedScope,
                            { a.modules = if (it) a.modules + "web" else a.modules - "web" },
                            enabled = !restrictedScope,
                        )
                        Text(if (restrictedScope) "联网搜索与网页读取（指定资料时不联网）" else "联网搜索与网页读取")
                    }
                }
                w.connections
                    .filter { it.str("kind") == "mcp" && it.bool("enabled") }
                    .forEach { tool ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(
                                tool.id in a.external,
                                {
                                    a.external =
                                        if (it) a.external + tool.id else a.external - tool.id
                                },
                            )
                            Text(tool.str("name"))
                        }
                    }
                SectionLabel("资料范围")
                Choice(
                    "全部授权资料",
                    a.sourceScope.strings("library_ids").firstOrNull().orEmpty(),
                    listOf("" to "全部授权资料") + w.libraries.map { it.id to it.str("name") },
                    {
                        a.sourceScope =
                            if (it.isEmpty()) obj("mode" to "all")
                            else obj("mode" to "libraries", "library_ids" to listOf(it))
                    },
                )
                Caption("写入和外发操作仍需逐次审批。仅阅读文档不会提供给助手。")
            }
        },
        confirmButton = { TextButton(onClick = dismiss) { Text("完成") } },
    )
}

@Composable
fun HistoryDialog(w: Workspace, dismiss: () -> Unit) {
    val a = w.assistant
    var selected by remember { mutableStateOf(setOf<String>()) }
    var deleting by remember { mutableStateOf(false) }
    fun batch(operation: String) {
        w.task {
            w.api.call(
                "assistant/conversations/batch",
                "POST",
                obj(
                    "operation" to operation,
                    "items" to
                        a.conversations
                            .filter { it.id in selected }
                            .map { obj("id" to it.id, "expected_version" to it.int("version")) },
                    "confirm_delete" to (operation == "delete"),
                ),
                idempotent = true,
            )
            if (a.conversation in selected) a.newConversation()
            selected = emptySet()
            a.history()
        }
    }
    Dialog(
        onDismissRequest = dismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Surface(
            Modifier.fillMaxWidth().padding(16.dp).heightIn(max = 650.dp),
            shape = RoundedCornerShape(24.dp),
        ) {
            Column(Modifier.padding(20.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "对话记录",
                        fontSize = 21.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.weight(1f),
                    )
                    IconButton(onClick = dismiss) { Icon(Icons.Outlined.Close, "关闭") }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(
                        a.archived,
                        {
                            a.archived = it
                            selected = emptySet()
                            w.task { a.history() }
                        },
                    )
                    Text("已归档")
                    Spacer(Modifier.weight(1f))
                    TextButton(
                        onClick = {
                            a.newConversation()
                            dismiss()
                        }
                    ) {
                        Text("新对话")
                    }
                }
                LazyColumn(
                    Modifier.weight(1f, false),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    items(a.conversations, key = { it.id }) { item ->
                        OutlinedCard {
                            Row(
                                Modifier.fillMaxWidth().padding(8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Checkbox(
                                    item.id in selected,
                                    {
                                        selected =
                                            if (it) selected + item.id else selected - item.id
                                    },
                                )
                                Column(
                                    Modifier.weight(1f)
                                        .clickable {
                                            a.open(item.id)
                                            dismiss()
                                        }
                                        .padding(vertical = 8.dp)
                                ) {
                                    Text(item.str("title"), fontSize = 14.sp, maxLines = 2)
                                    Caption(timestamp(item.str("updated_at"), w.timezone))
                                }
                                IconButton(onClick = { a.archive(item) }) {
                                    Icon(
                                        if (a.archived) Icons.Outlined.Unarchive
                                        else Icons.Outlined.Archive,
                                        if (a.archived) "恢复对话" else "归档对话",
                                        Modifier.size(20.dp),
                                    )
                                }
                            }
                        }
                    }
                    if (a.conversations.isEmpty()) item { EmptyState("还没有对话", "新的想法，会从这里开始。") }
                    if (a.historyMore)
                        item {
                            TextButton(
                                onClick = { w.task { a.history(true) } },
                                enabled = w.busy == 0,
                            ) {
                                Text("加载更多对话")
                            }
                        }
                }
                if (selected.isNotEmpty())
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        TextButton(
                            onClick = { batch(if (a.archived) "restore" else "archive") },
                            enabled = w.busy == 0,
                        ) {
                            Text("${if(a.archived)"恢复" else "归档"} ${selected.size} 项")
                        }
                        TextButton(onClick = { deleting = true }, enabled = w.busy == 0) {
                            Text("删除", color = MaterialTheme.colorScheme.error)
                        }
                    }
            }
        }
    }
    if (deleting)
        ConfirmDialog(
            "删除所选对话？",
            "将永久删除 ${selected.size} 个对话及其附件，相关记忆会按服务端规则处理。",
            { deleting = false },
            {
                deleting = false
                batch("delete")
            },
        )
}

@Composable
private fun ArtifactsPanel(w: Workspace) {
    var detail by remember { mutableStateOf<Obj?>(null) }
    var confirmation by remember { mutableStateOf(false) }
    var destination by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf(setOf<Int>()) }
    Panel {
        SectionLabel("本次成果")
        w.assistant.artifacts.forEach { value ->
            TextButton(
                onClick = {
                    w.task {
                        detail = w.api.call("assistant/artifacts/${value.id}")
                        val document = detail!!.str("kind") == "document"
                        val lockedLibrary = detail!!.child("payload").str("library_id")
                        destination =
                            if (document && lockedLibrary.isNotEmpty()) lockedLibrary
                            else (if (document) w.libraries else w.lists).firstOrNull()?.id.orEmpty()
                        selected = detail!!.child("payload").items().indices.toSet()
                    }
                }
            ) {
                Icon(Icons.Outlined.Assignment, null, Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text(value.str("title"))
            }
        }
    }
    detail?.let { value ->
        val payload = value.child("payload")
        val document = value.str("kind") == "document"
        val proposed = value.str("state") == "proposed"
        val conflict = value.str("conflict")
        val sourceUnavailable = value.bool("source_unavailable")
        val diffTruncated = value.child("diff").bool("truncated")
        val expired =
            runCatching {
                    java.time.Instant.parse(value.str("expires_at")) <= java.time.Instant.now()
                }
                .getOrDefault(false)
        val canAdopt =
            proposed && conflict.isEmpty() && !sourceUnavailable && !diffTruncated && !expired
        val editingDocument = document && payload.str("document_id").isNotEmpty()
        AlertDialog(
            onDismissRequest = { detail = null },
            title = { Text(value.str("title")) },
            text = {
                Column(Modifier.heightIn(max = 450.dp).verticalScroll(rememberScrollState())) {
                    Caption(if (proposed) "请审阅内容并选择保存位置。" else "这份成果已经处理。")
                    if (proposed && (conflict.isNotEmpty() || sourceUnavailable || expired)) {
                        Text(
                            conflict.ifEmpty {
                                if (expired) "此提案已超过 7 天有效期，请重新生成。"
                                else "部分来源已不可访问，请重新生成提案。"
                            },
                            color = MaterialTheme.colorScheme.error,
                            fontSize = 13.sp,
                        )
                    }
                    if (document) {
                        ContentView(
                            w,
                            payload.str("body"),
                            if (payload.str("format") == "html") "html" else "markdown",
                        )
                        if (value.child("diff").items("blocks").isNotEmpty()) {
                            SectionLabel("与当前文档的差异")
                            value
                                .child("diff")
                                .items("blocks")
                                .filter { it.str("kind") != "equal" }
                                .forEach { block ->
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
                    } else
                        payload.items().forEachIndexed { index, item ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(
                                    index in selected,
                                    { checked ->
                                        selected =
                                            if (checked) selected + index else selected - index
                                    },
                                    enabled = proposed,
                                )
                                Column(Modifier.weight(1f).padding(vertical = 8.dp)) {
                                    Text(item.str("title"))
                                    Caption(item.str("description"))
                                    if (item.str("due_date").isNotEmpty())
                                        Caption(item.str("due_date"))
                                }
                            }
                        }
                    if (proposed && !editingDocument)
                        Choice(
                            if (document) "保存资料库" else "待办清单",
                            destination,
                            (if (document) w.libraries else w.lists).map {
                                it.id to it.str("name")
                            },
                            { destination = it },
                        )
                }
            },
            confirmButton = {
                if (proposed)
                    TextButton(
                        onClick = { confirmation = true },
                        enabled =
                            canAdopt &&
                                destination.isNotEmpty() &&
                                (document || selected.isNotEmpty()) &&
                                w.busy == 0,
                    ) {
                        Text(if (document) "保存为草稿" else "创建待办")
                    }
            },
            dismissButton = {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (proposed)
                        TextButton(
                            onClick = {
                                w.task {
                                    w.api.call(
                                        "assistant/artifacts/${value.id}/decision",
                                        "POST",
                                        obj(
                                            "expected_version" to value.int("version"),
                                            "fingerprint" to value.str("fingerprint"),
                                            "confirmed" to false,
                                            "operation" to "reject",
                                        ),
                                        idempotent = true,
                                    )
                                    w.assistant.loadArtifacts()
                                    detail = null
                                    w.notice = "已拒绝提案"
                                }
                            },
                            enabled = w.busy == 0,
                        ) {
                            Text("拒绝提案")
                        }
                    TextButton(onClick = { detail = null }) { Text("关闭") }
                }
            },
        )
        if (confirmation)
            ConfirmDialog(
                "确认采纳成果？",
                if (document) "将保存为所选资料库的私人草稿。发布后其他有权限的人才能看到。"
                else "将在所选清单创建 ${selected.size} 条待办。",
                { confirmation = false },
                {
                    confirmation = false
                    w.task {
                        val input =
                            obj(
                                    "expected_version" to value.int("version"),
                                    "fingerprint" to value.str("fingerprint"),
                                    "confirmed" to true,
                                    "operation" to if (document) "draft" else "todos",
                                )
                                .let {
                                    if (document) it.with("library_id" to destination)
                                    else
                                        it.with(
                                            "list_id" to destination,
                                            "selected" to selected.sorted(),
                                        )
                                }
                        w.api.call(
                            "assistant/artifacts/${value.id}/decision",
                            "POST",
                            input,
                            idempotent = true,
                        )
                        w.assistant.loadArtifacts()
                        detail = null
                        w.notice = "成果已保存"
                    }
                },
            )
    }
}
