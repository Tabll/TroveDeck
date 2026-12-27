package cn.tabll.knowledgecenter.ui

import android.content.ClipData
import android.graphics.BitmapFactory
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Assignment
import androidx.compose.material.icons.automirrored.outlined.MenuBook
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.nestedscroll.*
import androidx.compose.ui.platform.ClipEntry
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import cn.tabll.knowledgecenter.core.*
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AssistantScreen(w: Workspace, options: Boolean, changeOptions: (Boolean) -> Unit) {
    val a = w.assistant
    val list = rememberLazyListState()
    var source by remember(a.conversation) { mutableStateOf<Obj?>(null) }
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
                a.addImage(photoTicket) {
                    withContext(Dispatchers.IO) { boundedImage(context, uri) }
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
    val look = LocalLook.current
    val settings = LocalLookSettings.current
    var showMotion by remember { mutableStateOf(false) }
    var showInspector by remember(a.conversation) { mutableStateOf(false) }
    var inspectedId by remember(a.conversation, last?.id) { mutableStateOf<String?>(null) }
    val inspected = a.runs.firstOrNull { it.id == inspectedId } ?: last
    val promptFocus = remember { FocusRequester() }
    var fieldFocused by remember { mutableStateOf(false) }
    val openSource: (String) -> Unit = { id ->
        val ticket = a.ticket
        if (runCatching { UUID.fromString(id) }.isSuccess) {
            followLatest = false
            w.task {
                val excerpt = w.api.call("assistant/sources/$id")
                if (ticket == a.ticket && excerpt.id == id && excerpt.bool("available")) {
                    source = excerpt
                }
            }
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize().imePadding()) {
        val short = maxHeight < 255.dp
        val compactInput = maxHeight < 156.dp || (short && a.images.isNotEmpty())
        val wide = !short && look.layout.showsColumn(maxWidth.value, LocalDensity.current.fontScale)
        // Use the full workspace width before capping the column, not 41% of the cap.
        val inspectorWidth = minOf(maxWidth * 0.41f, 420.dp)
        LaunchedEffect(wide) { if (wide) showInspector = false }
        Row(Modifier.fillMaxSize()) {
            Box(Modifier.weight(1f).fillMaxHeight(), contentAlignment = Alignment.TopCenter) {
                Column(
                    Modifier.widthIn(max = if (look.layout == ChatLayout.Quiet) 620.dp else 740.dp)
                        .fillMaxSize()
                ) {
                    if (a.runs.isEmpty())
                        Welcome(w, Modifier.weight(1f)) { prompt ->
                            val next = if (a.draft.isEmpty()) prompt else a.draft + "\n" + prompt
                            if (!a.sending && next.codePointCount(0, next.length) <= 16000) {
                                a.draft = next
                                promptFocus.requestFocus()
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
                                        Text(tr("查看更早的消息"))
                                    }
                                }
                            items(a.runs, key = { it.id }) { run ->
                                RunView(
                                    w,
                                    run,
                                    source = openSource,
                                    onRead = { followLatest = false },
                                    inspect = {
                                        inspectedId = run.id
                                        if (!wide) {
                                            focus.clearFocus()
                                            showInspector = true
                                        }
                                    },
                                )
                            }
                            if (a.artifacts.isNotEmpty()) item { ArtifactsPanel(w) }
                            item(key = "latest") { Spacer(Modifier.height(1.dp)) }
                        }
                    if (!followLatest && list.canScrollForward && a.runs.isNotEmpty() && !short) {
                        FilledTonalButton(
                            onClick = {
                                followLatest = true
                                uiScope.launch {
                                    val bottom =
                                        (list.layoutInfo.totalItemsCount - 1).coerceAtLeast(0)
                                    if (look.reduced) list.scrollToItem(bottom)
                                    else list.animateScrollToItem(bottom)
                                }
                            },
                            modifier =
                                Modifier.align(Alignment.CenterHorizontally)
                                    .testTag("assistant.latest"),
                        ) {
                            Icon(Icons.Outlined.ArrowDownward, null, Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text(tr("回到最新"))
                        }
                    }
                    if (!compactInput)
                        a.streamNotice?.let {
                            Row(
                                Modifier.fillMaxWidth().padding(horizontal = 16.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    it,
                                    Modifier.weight(1f),
                                    style = MaterialTheme.typography.bodySmall,
                                )
                                TextButton(onClick = { a.active?.let { a.resume(it.id) } }) {
                                    Text(tr("继续接收"))
                                }
                            }
                        }
                    val submit: @Composable () -> Unit = {
                        FilledIconButton(
                            modifier = Modifier.size(48.dp),
                            onClick = {
                                focus.clearFocus()
                                followLatest = true
                                if (a.active != null) a.stop() else a.send()
                            },
                            enabled =
                                a.active != null ||
                                    (!a.sending &&
                                        !a.changingAttachments &&
                                        characters <= 16000 &&
                                        (a.images.isEmpty() || a.model.bool("supports_images")) &&
                                        a.modelId.isNotEmpty() &&
                                        (a.draft.isNotBlank() || a.images.isNotEmpty())),
                        ) {
                            Icon(
                                if (a.active != null) Icons.Outlined.Stop
                                else Icons.Outlined.ArrowUpward,
                                if (a.active != null) tr("停止生成") else tr("发送消息"),
                            )
                        }
                    }
                    val outline by
                        animateColorAsState(
                            if (fieldFocused) MaterialTheme.colorScheme.primary
                            else MaterialTheme.colorScheme.outlineVariant,
                            tween(if (look.reduced) 0 else 170),
                            label = "composerFocus",
                        )
                    Surface(
                        Modifier.fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = if (short) 2.dp else 8.dp),
                        shape = RoundedCornerShape(22.dp),
                        shadowElevation = 1.dp,
                        color = MaterialTheme.colorScheme.surface,
                        border = BorderStroke(1.dp, outline),
                    ) {
                        Column(
                            Modifier.padding(
                                horizontal = 6.dp,
                                vertical = if (short) 0.dp else 5.dp,
                            )
                        ) {
                            if (a.images.isNotEmpty() && !compactInput)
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
                                                enabled = !a.sending && !a.changingAttachments,
                                                modifier =
                                                    Modifier.align(Alignment.TopEnd).size(48.dp),
                                            ) {
                                                Icon(
                                                    Icons.Outlined.Close,
                                                    tr("移除图片"),
                                                    Modifier.size(16.dp),
                                                )
                                            }
                                        }
                                    }
                                }
                            // Keep the input mounted through IME changes. Send moves beside it
                            // when there is no room for a second row.
                            Row(
                                Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                if (compactInput && a.images.isNotEmpty()) {
                                    TextButton(onClick = { focus.clearFocus() }) {
                                        Text(tr("{0} 张图片", a.images.size))
                                    }
                                }
                                TextField(
                                    value = a.draft,
                                    enabled = !a.sending,
                                    onValueChange = { a.draft = it },
                                    placeholder = {
                                        Text(
                                            if (a.models.isEmpty()) tr("等待管理员配置模型")
                                            else tr("发消息给 Trove…"),
                                            fontSize = 15.sp,
                                        )
                                    },
                                    modifier =
                                        Modifier.weight(1f)
                                            .focusRequester(promptFocus)
                                            .onFocusChanged { fieldFocused = it.isFocused }
                                            .testTag("assistant.prompt")
                                            .heightIn(max = if (short) 58.dp else 136.dp),
                                    maxLines = if (short) 1 else 4,
                                    colors =
                                        TextFieldDefaults.colors(
                                            focusedContainerColor =
                                                MaterialTheme.colorScheme.surface,
                                            unfocusedContainerColor =
                                                MaterialTheme.colorScheme.surface,
                                            focusedIndicatorColor =
                                                androidx.compose.ui.graphics.Color.Transparent,
                                            unfocusedIndicatorColor =
                                                androidx.compose.ui.graphics.Color.Transparent,
                                        ),
                                )
                                if (compactInput) {
                                    if (characters >= 14000) Caption("$characters / 16000")
                                    submit()
                                }
                            }
                            if (!compactInput)
                                Row(
                                    Modifier.fillMaxWidth(),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    IconButton(
                                        onClick = {
                                            photoTicket = a.ticket
                                            picker.launch(
                                                PickVisualMediaRequest(
                                                    ActivityResultContracts.PickVisualMedia
                                                        .ImageOnly
                                                )
                                            )
                                        },
                                        enabled =
                                            a.model.bool("supports_images") &&
                                                a.images.size < 4 &&
                                                !a.changingAttachments &&
                                                !a.sending &&
                                                a.active == null,
                                    ) {
                                        Icon(Icons.Outlined.AddPhotoAlternate, tr("添加图片"))
                                    }
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            changeOptions(true)
                                        }
                                    ) {
                                        Icon(Icons.Outlined.Tune, tr("模型与工具设置"))
                                    }
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            showMotion = true
                                        },
                                        modifier =
                                            Modifier.testTag("assistant.motion").semantics {
                                                contentDescription = tr("选择思考动效")
                                            },
                                    ) {
                                        MotionMark(size = 21.dp)
                                    }
                                    Spacer(Modifier.weight(1f))
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            w.speech.open()
                                        },
                                        enabled = !a.sending && a.active == null,
                                    ) {
                                        Icon(Icons.Outlined.Mic, tr("语音输入"))
                                    }
                                    submit()
                                }
                            if (characters >= 14000 && !compactInput)
                                Text(
                                    tr("{0} / 16000 字符", characters),
                                    style = MaterialTheme.typography.labelSmall,
                                    color =
                                        if (characters > 16000) MaterialTheme.colorScheme.error
                                        else MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                        }
                    }
                }
            }
            if (wide) {
                VerticalDivider()
                Surface(
                    Modifier.width(inspectorWidth).fillMaxHeight().testTag("inspector.column"),
                    color = MaterialTheme.colorScheme.background,
                ) {
                    key(inspected?.id) {
                        TurnInspector(inspected, a.streamNotice != null, openSource)
                    }
                }
            }
        }
    }
    if (showMotion) MotionSheet(settings) { showMotion = false }
    if (showInspector) {
        ModalBottomSheet(
            onDismissRequest = { showInspector = false },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
            containerColor = MaterialTheme.colorScheme.surface,
        ) {
            Box(Modifier.weight(1f, fill = false)) {
                TurnInspector(inspected, a.streamNotice != null) { id ->
                    showInspector = false
                    openSource(id)
                }
            }
            TextButton(
                onClick = { showInspector = false },
                modifier = Modifier.testTag("inspector.done").fillMaxWidth().heightIn(min = 48.dp),
            ) {
                Text(tr("完成"))
            }
        }
    }
    if (options) AssistantOptions(w) { changeOptions(false) }
    source?.let { value ->
        AlertDialog(
            onDismissRequest = { source = null },
            title = { Text(value.str("title").ifBlank { tr("引用来源") }) },
            text = {
                Column(Modifier.heightIn(max = 450.dp).verticalScroll(rememberScrollState())) {
                    Caption(tr("实际引用的资料版本"))
                    EvidenceDetails(value)
                    Text(value.str("text").ifBlank { tr("来源内容暂不可用") }, fontSize = 14.sp)
                }
            },
            confirmButton = { TextButton(onClick = { source = null }) { Text(tr("关闭")) } },
            dismissButton = {
                if (listOf("document_id", "chunk_id", "revision").all { value.str(it).isNotBlank() })
                    TextButton(onClick = {
                        source = null
                        w.tab = 1
                        w.documents.open(value.with("id" to value["document_id"]), value)
                    }) { Text(tr("查看上下文")) }
            },
        )
    }
}

@Composable
private fun Welcome(w: Workspace, modifier: Modifier, choose: (String) -> Unit) {
    val accent = MaterialTheme.colorScheme.primary
    Column(
        modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 22.dp, vertical = 24.dp)
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            MotionMark(size = 30.dp)
            Text("Trove", fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
            if (w.synthetic) Caption(tr("合成预览"))
        }
        Spacer(Modifier.height(20.dp))
        Text(tr("今天想处理什么？"), fontSize = 27.sp, lineHeight = 36.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(20.dp))
        listOf(
                Triple(Icons.Outlined.Description, tr("整理最近的设计笔记"), tr("帮我整理最近的设计笔记，提炼要点和下一步行动。")),
                Triple(Icons.Outlined.Checklist, tr("安排今天的待办"), tr("请查看我的待办，按优先级安排今天的计划。")),
                Triple(Icons.Outlined.BarChart, tr("回顾本月收支"), tr("按账本和币种分别总结本月收支，列出值得注意的变化。")),
            )
            .forEachIndexed { index, (icon, title, prompt) ->
                if (index > 0) HorizontalDivider()
                Row(
                    Modifier.fillMaxWidth()
                        .heightIn(min = 57.dp)
                        .clickable(enabled = !w.assistant.sending) { choose(prompt) }
                        .padding(vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Icon(icon, null, Modifier.size(21.dp), accent)
                    Text(
                        title,
                        Modifier.weight(1f),
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Medium,
                    )
                    Icon(
                        Icons.Outlined.NorthWest,
                        null,
                        Modifier.size(16.dp),
                        MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        if (w.assistant.models.isEmpty() && w.busy == 0) Caption(tr("管理员配置模型后即可开始对话。"))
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
    bitmap?.let { Image(it.asImageBitmap(), tr("附件图片"), modifier) }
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
private fun RunView(
    w: Workspace,
    run: Obj,
    source: (String) -> Unit,
    onRead: () -> Unit,
    inspect: () -> Unit,
) {
    val clipboard = LocalClipboard.current
    val clipboardScope = rememberCoroutineScope()
    var usage by remember { mutableStateOf(false) }
    var copied by remember { mutableStateOf(false) }
    LaunchedEffect(copied) {
        if (copied) {
            delay(1800)
            copied = false
        }
    }
    val paused = w.assistant.streamNotice != null
    val activity =
        remember(run, paused, LanguagePreference.current) { describeActivity(run, paused) }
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
                        Row(
                            Modifier.horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            run.items("images").forEach {
                                PrivateImage(w, it.id, Modifier.size(58.dp))
                            }
                        }
                    if (run.str("prompt").isNotEmpty())
                        Text(run.str("prompt"), fontSize = 16.sp, lineHeight = 25.sp)
                }
            }
        }
        if (run.str("created_at").isNotBlank()) {
            Text(
                timestamp(run.str("created_at"), w.timezone).take(16),
                Modifier.align(Alignment.End).padding(top = 7.dp),
                fontSize = 12.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Spacer(Modifier.height(13.dp))
        ActivityTrace(activity, onRead = onRead, inspect = inspect)
        activity.attention.forEach { block ->
            key(block.id.ifBlank { block.str("key") }) {
                ToolCard(w, block, onRead)
            }
        }
        val text = activity.answer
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
        val sources = run.items("sources")
        val artifacts = run.items("artifacts")
        if (sources.isNotEmpty() || artifacts.isNotEmpty()) {
            TextButton(
                onClick = {
                    onRead()
                    inspect()
                }
            ) {
                Icon(Icons.AutoMirrored.Outlined.MenuBook, null, Modifier.size(17.dp))
                Spacer(Modifier.width(8.dp))
                Text(
                    buildList {
                            if (sources.isNotEmpty()) add(tr("{0} 个来源", sources.size))
                            if (artifacts.isNotEmpty()) add(tr("{0} 份成果", artifacts.size))
                        }
                        .joinToString(" · ")
                )
            }
        }
        if (run.str("notice").isNotEmpty()) Caption(serviceText(run.str("notice")))
        if (run.str("error").isNotEmpty())
            Text(
                serviceText(run.str("error")),
                color = MaterialTheme.colorScheme.error,
                fontSize = 13.sp,
            )
        if (!activity.live && (text.isNotBlank() || run.items("usage").isNotEmpty()))
            FlowRow(itemVerticalAlignment = Alignment.CenterVertically) {
                val model = run.child("model")
                val modelName = model.str("name").ifBlank { model.str("model") }.take(22)
                Caption(
                    listOf(modelName, toolStateLabel(run.str("state")))
                        .filter { it.isNotBlank() }
                        .joinToString(" · ")
                )
                if (text.isNotBlank())
                    IconButton(
                        onClick = {
                            clipboardScope.launch {
                                clipboard.setClipEntry(
                                    ClipEntry(ClipData.newPlainText("TroveDeck", text))
                                )
                                copied = true
                            }
                        },
                        modifier = Modifier.size(48.dp),
                    ) {
                        Icon(
                            if (copied) Icons.Outlined.Check else Icons.Outlined.ContentCopy,
                            if (copied) tr("已复制") else tr("复制回复"),
                            Modifier.size(18.dp),
                            tint =
                                if (copied) MaterialTheme.colorScheme.primary
                                else MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                if (run.items("usage").isNotEmpty())
                    Box {
                        IconButton(onClick = { usage = true }, modifier = Modifier.size(48.dp)) {
                            Icon(Icons.Outlined.DataUsage, tr("Token 用量"), Modifier.size(16.dp))
                        }
                        DropdownMenu(usage, { usage = false }) {
                            val all = w.assistant.runs.flatMap { it.items("usage") }
                            listOf(
                                    "input_tokens" to tr("输入"),
                                    "output_tokens" to tr("输出"),
                                    "cache_read_tokens" to tr("缓存读取"),
                                    "cache_write_tokens" to tr("缓存写入"),
                                    "reasoning_tokens" to tr("思考"),
                                    "total_tokens" to tr("合计"),
                                )
                                .forEach { (key, label) ->
                                    Row(
                                        Modifier.width(248.dp)
                                            .padding(horizontal = 18.dp, vertical = 9.dp)
                                            .semantics(mergeDescendants = true) {},
                                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                                    ) {
                                        Text(
                                            label,
                                            Modifier.weight(1f),
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        )
                                        Text(usageTotal(all, key), fontWeight = FontWeight.Medium)
                                    }
                                }
                            Text(
                                when {
                                    all.any { !it.bool("complete") } -> tr("部分用量未完整返回，以供应商账单为准。")
                                    w.assistant.runsMore -> tr("仅统计已加载的消息，可继续加载更早的消息。")
                                    else -> tr("缓存与思考用量不重复计入合计。")
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier =
                                    Modifier.width(248.dp)
                                        .padding(horizontal = 18.dp, vertical = 10.dp),
                            )
                        }
                    }
            }
    }
}

@Composable
private fun ToolCard(w: Workspace, value: Obj, onRead: () -> Unit) {
    val preview = value.child("preview")
    val pending = value.str("state") == "pending"
    val destructive = value.str("name") in listOf("kb_purge_document", "kb_purge_documents")
    val diff = preview.child("diff")
    val changes = diff.items("blocks").filterNot { it.str("kind") == "equal" }
    val titles = diff.child("title")
    val renamed = titles.str("before") != titles.str("after")
    val colors = MaterialTheme.colorScheme
    var showArguments by remember(value.id) { mutableStateOf(false) }
    var showChanges by remember(value.id) { mutableStateOf(false) }
    Surface(
        Modifier.fillMaxWidth().padding(vertical = 6.dp),
        color = colors.primaryContainer.copy(alpha = .48f),
        shape = RoundedCornerShape(18.dp),
        border = BorderStroke(1.dp, colors.primary.copy(alpha = .16f)),
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(9.dp),
            ) {
                Icon(
                    if (pending) Icons.Outlined.PanTool else Icons.Outlined.WarningAmber,
                    null,
                    Modifier.size(20.dp),
                    tint = if (pending) colors.primary else colors.error,
                )
                Text(
                    if (pending) tr("需要你的审批") else tr("操作结果待核对"),
                    fontWeight = FontWeight.SemiBold,
                    color = if (pending) colors.onSurface else colors.error,
                )
            }
            Text(activityTitle(value), fontWeight = FontWeight.Medium, fontSize = 15.sp)
            val summary = preview.str("summary")
            if (summary.isNotBlank() && summary != activityTitle(value)) Caption(summary)
            preview.items("targets").forEach { target ->
                Text("• " + target.str("title").ifBlank { target.id }, fontSize = 14.sp)
            }
            val risk = serviceText(preview.str("risk"))
            if (!pending || risk.isNotBlank())
                Text(
                    if (pending) risk else tr("操作可能已生效。请先核对实际记录，避免重复执行。"),
                    color = if (destructive || !pending) colors.error else colors.tertiary,
                    fontSize = 14.sp,
                    lineHeight = 22.sp,
                )
            if (renamed || changes.isNotEmpty() || diff.bool("images_changed")) {
                TextButton(
                    onClick = {
                        onRead()
                        showChanges = !showChanges
                    }
                ) {
                    Text(if (showChanges) tr("收起修改差异") else tr("查看修改差异"))
                }
                if (showChanges) {
                    SelectionContainer {
                        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            if (renamed) Text(titles.str("before") + " → " + titles.str("after"))
                            if (diff.bool("images_changed")) Caption(tr("图片也有变化，请核对原文。"))
                            ChangeLines(changes)
                        }
                    }
                }
            }
            if (value["arguments"] != null && value["arguments"] != JsonNull) {
                TextButton(
                    onClick = {
                        onRead()
                        showArguments = !showArguments
                    }
                ) {
                    Text(if (showArguments) tr("收起具体操作") else tr("查看具体操作"))
                }
                if (showArguments)
                    SelectionContainer {
                        Text(
                            value["arguments"].toString(),
                            fontFamily = FontFamily.Monospace,
                            fontSize = 13.sp,
                            lineHeight = 20.sp,
                        )
                    }
            }
            if (pending) {
                val expires = value.str("approval_expires_at")
                if (expires.isNotBlank()) Caption(tr("本次授权有效至 ") + timestamp(expires, w.timezone))
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    OutlinedButton(
                        onClick = { w.assistant.approve(value, false) },
                        enabled = w.busy == 0,
                    ) {
                        Text(tr("拒绝"))
                    }
                    Button(
                        onClick = { w.assistant.approve(value, true) },
                        enabled = w.busy == 0,
                        colors =
                            if (destructive)
                                ButtonDefaults.buttonColors(containerColor = colors.error)
                            else ButtonDefaults.buttonColors(),
                    ) {
                        Text(if (destructive) tr("允许彻底删除") else tr("允许本次操作"))
                    }
                }
            }
        }
    }
}

@Composable
private fun ChangeLines(changes: List<Obj>) {
    changes.forEach { block ->
        block.strings("before").forEach {
            Text("− $it", color = MaterialTheme.colorScheme.error, fontSize = 13.sp)
        }
        block.strings("after").forEach {
            Text("+ $it", color = MaterialTheme.colorScheme.primary, fontSize = 13.sp)
        }
    }
}

internal fun effortLabel(value: String) =
    when (value) {
        "default" -> tr("模型默认")
        "none" -> tr("关闭思考")
        "minimal" -> tr("最少")
        "low" -> tr("低")
        "medium" -> tr("中")
        "high" -> tr("高")
        "xhigh" -> tr("更高")
        "max" -> tr("最高")
        else -> value
    }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AssistantOptions(w: Workspace, dismiss: () -> Unit) {
    val a = w.assistant
    val settings = LocalLookSettings.current
    val layout = LocalLook.current.layout
    ModalBottomSheet(
        onDismissRequest = dismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = MaterialTheme.colorScheme.surface,
    ) {
        Column(Modifier.padding(horizontal = 20.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    tr("对话设置"),
                    Modifier.weight(1f),
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 20.sp,
                )
                TextButton(onClick = dismiss, modifier = Modifier.testTag("options.done")) {
                    Text(tr("完成"))
                }
            }
            Column(
                Modifier.weight(1f, fill = false)
                    .verticalScroll(rememberScrollState())
                    .padding(bottom = 24.dp)
            ) {
                SectionLabel(tr("对话布局"))
                LookSegments(ChatLayout.entries.map { it.title }, layout.ordinal) { index ->
                    settings.change(settings.value.copy(layout = ChatLayout.entries[index]))
                }
                Spacer(Modifier.height(8.dp))
                Caption(
                    when (layout) {
                        ChatLayout.Flow -> tr("工具进度随回复展开，完成后自动收起。")
                        ChatLayout.Desk -> tr("点进度查看本轮详情，宽屏可在右侧核对。")
                        ChatLayout.Quiet -> tr("优先阅读正文，工具过程按需展开。")
                    }
                )
                SectionLabel(tr("模型"))
                Caption(tr("模型由管理员统一配置"))
                Choice(
                    tr("选择模型"),
                    a.modelId,
                    a.models.map { it.id to it.str("name") },
                    {
                        a.modelId = it
                        a.reasoning = "default"
                    },
                )
                SectionLabel(tr("思考级别"))
                Choice(
                    tr("模型默认"),
                    a.reasoning,
                    a.model
                        .strings("reasoning_options")
                        .ifEmpty { listOf("default") }
                        .map { it to effortLabel(it) },
                    { a.reasoning = it },
                )
                SectionLabel(tr("工具范围"))
                listOf(
                        "knowledge" to tr("文档知识库"),
                        "todos" to tr("待办"),
                        "finance" to tr("账本"),
                        "calendar" to tr("日历"),
                    )
                    .forEach { (id, label) ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(
                                id in a.modules,
                                { a.modules = if (it) a.modules + id else a.modules - id },
                            )
                            Text(label)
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
                SectionLabel(tr("资料范围"))
                Choice(
                    tr("全部授权资料"),
                    a.sourceScope.strings("library_ids").firstOrNull().orEmpty(),
                    listOf("" to tr("全部授权资料")) + w.libraries.map { it.id to it.str("name") },
                    {
                        a.sourceScope =
                            if (it.isEmpty()) obj("mode" to "all")
                            else obj("mode" to "libraries", "library_ids" to listOf(it))
                    },
                )
                Caption(tr("写入和外发操作仍需逐次审批。仅阅读文档不会提供给助手。"))
            }
        }
    }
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
                        tr("对话记录"),
                        fontSize = 21.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.weight(1f),
                    )
                    IconButton(onClick = dismiss) { Icon(Icons.Outlined.Close, tr("关闭")) }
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
                    Text(tr("已归档"))
                    Spacer(Modifier.weight(1f))
                    TextButton(
                        onClick = {
                            a.newConversation()
                            dismiss()
                        }
                    ) {
                        Text(tr("新对话"))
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
                                        if (a.archived) tr("恢复对话") else tr("归档对话"),
                                        Modifier.size(20.dp),
                                    )
                                }
                            }
                        }
                    }
                    if (a.conversations.isEmpty())
                        item { EmptyState(tr("还没有对话"), tr("新的想法，会从这里开始。")) }
                    if (a.historyMore)
                        item {
                            TextButton(
                                onClick = { w.task { a.history(true) } },
                                enabled = w.busy == 0,
                            ) {
                                Text(tr("加载更多对话"))
                            }
                        }
                }
                if (selected.isNotEmpty())
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        TextButton(
                            onClick = { batch(if (a.archived) "restore" else "archive") },
                            enabled = w.busy == 0,
                        ) {
                            Text(
                                if (a.archived) tr("恢复 {0} 项", selected.size)
                                else tr("归档 {0} 项", selected.size)
                            )
                        }
                        TextButton(onClick = { deleting = true }, enabled = w.busy == 0) {
                            Text(tr("删除"), color = MaterialTheme.colorScheme.error)
                        }
                    }
            }
        }
    }
    if (deleting)
        ConfirmDialog(
            tr("删除所选对话？"),
            tr("将永久删除 {0} 个对话及其附件，相关记忆会按服务端规则处理。", selected.size),
            { deleting = false },
            {
                deleting = false
                batch("delete")
            },
        )
}

@Composable
private fun ArtifactsPanel(w: Workspace) {
    var paragraph by remember(w.accountScope) { mutableStateOf<PageTool.Review?>(null) }
    paragraph?.let { item ->
        DocumentToolDialog(w, item) {
            paragraph = null
            w.task { w.assistant.loadArtifacts() }
        }
    }
    var detail by remember { mutableStateOf<Obj?>(null) }
    var confirmation by remember { mutableStateOf(false) }
    var destination by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf(setOf<Int>()) }
    Panel {
        SectionLabel(tr("本次成果"))
        w.assistant.artifacts.forEach { value ->
            TextButton(
                onClick = {
                    if (value.str("kind") == "paragraphs") paragraph = PageTool.Review(value.id)
                    else w.task {
                        detail = w.api.call("assistant/artifacts/${value.id}")
                        val document = detail!!.str("kind") == "document"
                        destination =
                            (if (document) w.libraries else w.lists).firstOrNull()?.id.orEmpty()
                        selected = detail!!.child("payload").items().indices.toSet()
                    }
                }
            ) {
                Icon(Icons.AutoMirrored.Outlined.Assignment, null, Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text(value.str("title"))
            }
        }
    }
    detail?.let { value ->
        val payload = value.child("payload")
        val document = value.str("kind") == "document"
        val proposed = value.str("state") == "proposed"
        AlertDialog(
            onDismissRequest = { detail = null },
            title = { Text(value.str("title")) },
            text = {
                Column(Modifier.heightIn(max = 450.dp).verticalScroll(rememberScrollState())) {
                    Caption(if (proposed) tr("请审阅内容并选择保存位置。") else tr("这份成果已经处理。"))
                    if (document) {
                        ContentView(
                            w,
                            payload.str("body"),
                            if (payload.str("format") == "html") "html" else "markdown",
                        )
                        if (value.child("diff").items("blocks").isNotEmpty()) {
                            SectionLabel(tr("与当前文档的差异"))
                            ChangeLines(
                                value.child("diff").items("blocks").filterNot {
                                    it.str("kind") == "equal"
                                }
                            )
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
                    if (proposed)
                        Choice(
                            if (document) tr("保存资料库") else tr("待办清单"),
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
                            destination.isNotEmpty() &&
                                (document || selected.isNotEmpty()) &&
                                w.busy == 0,
                    ) {
                        Text(if (document) tr("保存为草稿") else tr("创建待办"))
                    }
            },
            dismissButton = { TextButton(onClick = { detail = null }) { Text(tr("关闭")) } },
        )
        if (confirmation)
            ConfirmDialog(
                tr("确认采纳成果？"),
                if (document) tr("将保存为所选资料库的私人草稿。发布后其他有权限的人才能看到。")
                else tr("将在所选清单创建 {0} 条待办。", selected.size),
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
                        w.notice = tr("成果已保存")
                    }
                },
            )
    }
}
