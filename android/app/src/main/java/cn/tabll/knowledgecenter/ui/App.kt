package cn.tabll.knowledgecenter.ui

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.autofill.ContentType
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentType
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import cn.tabll.knowledgecenter.BuildConfig
import cn.tabll.knowledgecenter.R
import cn.tabll.knowledgecenter.core.*

@Composable
fun KnowledgeTheme(w: Workspace, content: @Composable () -> Unit) {
    val dark =
        when (w.user?.str("theme_mode")) {
            "dark" -> true
            "light" -> false
            else -> isSystemInDarkTheme()
        }
    val color = runCatching {
        Color(
            android.graphics.Color.parseColor(
                w.user?.str("theme_color")?.ifBlank { "#2E6454" } ?: "#2E6454"
            )
        )
    }
        .getOrDefault(Color(0xFF2E6454))
    val accent by animateColorAsState(color, label = "theme")
    val colors =
        if (dark)
            darkColorScheme(
                primary = lerp(accent, Color.White, .55f),
                secondaryContainer = accent.copy(alpha = .22f),
                onSecondaryContainer = Color(0xFFE1EBE5),
                surfaceContainer = Color(0xFF17231C),
                outlineVariant = Color(0xFF34473D),
                primaryContainer = accent.copy(alpha = .25f),
                onPrimaryContainer = lerp(accent, Color.White, .75f),
                background = Color(0xFF121C17),
                surface = Color(0xFF17231C),
                onSurface = Color(0xFFE1EBE5),
                surfaceVariant = Color(0xFF26362D),
                outline = Color(0xFF7D9386),
            )
        else
            lightColorScheme(
                primary = accent,
                secondaryContainer = lerp(accent, Color.White, .9f),
                onSecondaryContainer = accent,
                surfaceContainer = Color.White,
                outlineVariant = Color(0xFFD8E1DA),
                primaryContainer = accent.copy(alpha = .10f),
                onPrimaryContainer = lerp(accent, Color.Black, .25f),
                background = Color(0xFFF5F7F5),
                surface = Color.White,
                onSurface = Color(0xFF233C31),
                surfaceVariant = Color(0xFFECF1ED),
                outline = Color(0xFF7B9083),
            )
    MaterialTheme(
        colorScheme = colors,
        shapes =
            Shapes(
                small = RoundedCornerShape(10.dp),
                medium = RoundedCornerShape(16.dp),
                large = RoundedCornerShape(24.dp),
            ),
        content = content,
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun KnowledgeApp(w: Workspace) =
    KnowledgeTheme(w) {
        val snackbar = remember { SnackbarHostState() }
        val focus = LocalFocusManager.current
        LaunchedEffect(w.error, w.notice) {
            val message = w.error ?: w.notice
            if (message != null) {
                val wasError = w.error == message
                snackbar.showSnackbar(
                    message,
                    withDismissAction = true,
                    duration = if (wasError) SnackbarDuration.Long else SnackbarDuration.Short,
                )
                if (w.error == message) w.error = null
                if (w.notice == message) w.notice = null
            }
        }
        val tabs = listOf("工作台", "文档", "助手", "待办", "账本")
        val icons =
            listOf(
                Icons.Outlined.Dashboard,
                Icons.Outlined.Description,
                Icons.Outlined.AutoAwesome,
                Icons.Outlined.CheckCircleOutline,
                Icons.Outlined.AccountBalanceWallet,
            )
        val keyboard = WindowInsets.ime.getBottom(LocalDensity.current) > 0
        var history by remember(w.accountScope) { mutableStateOf(false) }
        var refreshing by remember { mutableStateOf(false) }
        val editor = w.documents.editor != null
        val back: () -> Unit = {
            focus.clearFocus()
            when {
                editor -> w.documents.closeEditor()
                w.documents.article != null -> w.documents.article = null
                else -> w.page = ""
            }
        }
        BackHandler(
            enabled =
                w.user != null &&
                    !keyboard &&
                    (w.page.isNotEmpty() || w.documents.article != null || editor),
            onBack = back,
        )
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val rail = maxWidth >= 720.dp && !editor && w.user != null
            val compactRail = maxHeight < 520.dp
            Scaffold(
                containerColor = MaterialTheme.colorScheme.background,
                snackbarHost = { SnackbarHost(snackbar) },
                topBar = {
                    if (w.user != null && !editor)
                        TopAppBar(
                            title = {
                                Text(
                                    if (w.page.isEmpty()) tabs[w.tab] else w.page,
                                    fontSize = 20.sp,
                                    fontWeight = FontWeight.SemiBold,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            },
                            navigationIcon = {
                                if (w.page.isNotEmpty())
                                    IconButton(onClick = back) {
                                        Icon(Icons.Outlined.ArrowBack, "返回")
                                    }
                            },
                            actions = {
                                if (keyboard)
                                    IconButton(onClick = { focus.clearFocus() }) {
                                        Icon(Icons.Outlined.KeyboardHide, "收起键盘")
                                    }
                                if (w.page.isEmpty() && w.tab == 2) {
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            history = true
                                            w.task { w.assistant.history() }
                                        }
                                    ) {
                                        Icon(Icons.Outlined.History, "对话记录")
                                    }
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            w.assistant.newConversation()
                                        },
                                        enabled = !w.assistant.sending,
                                    ) {
                                        Icon(Icons.Outlined.Add, "新对话")
                                    }
                                } else if (w.page.isEmpty()) {
                                    IconButton(
                                        onClick = { w.task { w.refresh() } },
                                        enabled = w.busy == 0,
                                    ) {
                                        Icon(Icons.Outlined.Refresh, "刷新")
                                    }
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            w.page = "设置"
                                        }
                                    ) {
                                        Icon(Icons.Outlined.Settings, "设置")
                                    }
                                }
                            },
                            colors =
                                TopAppBarDefaults.topAppBarColors(
                                    containerColor = MaterialTheme.colorScheme.background
                                ),
                        )
                },
                bottomBar = {
                    if (w.user != null && !rail && !editor && !keyboard && w.page.isEmpty())
                        NavigationBar(
                            containerColor = MaterialTheme.colorScheme.surface,
                            tonalElevation = 0.dp,
                        ) {
                            tabs.forEachIndexed { i, title ->
                                NavigationBarItem(
                                    selected = w.tab == i,
                                    onClick = {
                                        focus.clearFocus()
                                        w.tab = i
                                    },
                                    icon = { Icon(icons[i], null) },
                                    label = { Text(title, maxLines = 1) },
                                )
                            }
                        }
                },
            ) { padding ->
                Row(Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding)) {
                    if (rail)
                        NavigationRail(
                            modifier =
                                Modifier.fillMaxHeight().verticalScroll(rememberScrollState()),
                            containerColor = MaterialTheme.colorScheme.surface,
                        ) {
                            Spacer(Modifier.height(if (compactRail) 0.dp else 12.dp))
                            tabs.forEachIndexed { i, title ->
                                NavigationRailItem(
                                    selected = w.tab == i && w.page.isEmpty(),
                                    onClick = {
                                        focus.clearFocus()
                                        w.page = ""
                                        w.tab = i
                                    },
                                    icon = { Icon(icons[i], title) },
                                    label =
                                        if (compactRail) null
                                        else {
                                            { Text(title) }
                                        },
                                    modifier =
                                        Modifier.padding(
                                            vertical = if (compactRail) 0.dp else 4.dp
                                        ),
                                )
                            }
                        }
                    Box(
                        Modifier.weight(1f).fillMaxHeight(),
                        contentAlignment = Alignment.TopCenter,
                    ) {
                        // Only save scroll/selection positions; secrets and editor bodies never
                        // enter Bundle state.
                        key(w.accountScope) {
                            val positions = rememberSaveableStateHolder()
                            positions.SaveableStateProvider(
                                if (editor) "editor" else "${w.tab}:${w.page}"
                            ) {
                                RefreshSurface(
                                    enabled =
                                        w.user != null && !editor && w.tab != 2 && w.page.isEmpty(),
                                    isRefreshing = refreshing,
                                    onRefresh = {
                                        if (
                                            w.busy == 0 &&
                                                w.user != null &&
                                                !editor &&
                                                w.tab != 2 &&
                                                w.page.isEmpty()
                                        ) {
                                            refreshing = true
                                            w.task {
                                                try {
                                                    w.refresh()
                                                } finally {
                                                    refreshing = false
                                                }
                                            }
                                        }
                                    },
                                    modifier =
                                        Modifier.widthIn(max = if (editor) 1040.dp else 840.dp)
                                            .fillMaxSize(),
                                ) {
                                    when {
                                        w.restoring ->
                                            CircularProgressIndicator(
                                                Modifier.align(Alignment.Center)
                                            )
                                        w.user == null -> LoginScreen(w)
                                        editor -> DocumentEditor(w)
                                        w.page == "设置" -> SettingsScreen(w)
                                        w.page == "凭据保险库" -> VaultScreen(w)
                                        w.page == "日历" -> CalendarScreen(w)
                                        w.page == "会员与用量" -> MembershipScreen(w)
                                        w.tab == 0 -> HomeScreen(w)
                                        w.tab == 1 -> DocumentsScreen(w)
                                        w.tab == 2 -> AssistantScreen(w)
                                        w.tab == 3 -> TodosScreen(w)
                                        else -> FinanceScreen(w)
                                    }
                                }
                            }
                        }
                        if (w.busy > 0 && w.user != null && !refreshing)
                            LinearProgressIndicator(
                                Modifier.fillMaxWidth().align(Alignment.TopCenter)
                            )
                    }
                }
            }
        }
        if (history) HistoryDialog(w) { history = false }
        if (w.speech.visible) SpeechDialog(w)
    }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun RefreshSurface(
    enabled: Boolean,
    isRefreshing: Boolean,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable BoxScope.() -> Unit,
) {
    if (enabled)
        PullToRefreshBox(
            isRefreshing = isRefreshing,
            onRefresh = onRefresh,
            modifier = modifier,
            content = content,
        )
    else Box(modifier, content = content)
}

@Composable
fun LoginScreen(w: Workspace) {
    var server by remember { mutableStateOf("https://kb.example.com") }
    var username by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var advanced by remember { mutableStateOf(false) }
    var register by remember { mutableStateOf(false) }
    var revealPassword by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    val submit: () -> Unit = {
        if (w.busy == 0 && username.isNotBlank() && password.isNotEmpty()) {
            focus.clearFocus()
            if (register) w.register(server, username.trim(), password)
            else w.login(server, username.trim(), password)
        }
    }
    Column(
        Modifier.widthIn(max = 520.dp)
            .fillMaxSize()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 28.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Surface(
            color = MaterialTheme.colorScheme.primary,
            shape = RoundedCornerShape(20.dp),
            modifier = Modifier.size(58.dp),
        ) {
            Box(contentAlignment = Alignment.Center) {
                Text("K", color = Color.White, fontSize = 30.sp, fontWeight = FontWeight.Medium)
            }
        }
        Spacer(Modifier.height(28.dp))
        Text(stringResource(R.string.app_name), fontSize = 25.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(10.dp))
        Text("知识有序，行动从容。", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 16.sp)
        Spacer(Modifier.height(32.dp))
        OutlinedTextField(
            username,
            { username = it },
            label = { Text("用户名") },
            keyboardOptions =
                KeyboardOptions(imeAction = ImeAction.Next, autoCorrectEnabled = false),
            keyboardActions = KeyboardActions(onNext = { focus.moveFocus(FocusDirection.Down) }),
            singleLine = true,
            modifier = Modifier.fillMaxWidth().semantics { contentType = ContentType.Username },
        )
        Spacer(Modifier.height(12.dp))
        OutlinedTextField(
            password,
            { password = it },
            label = { Text(if (register) "密码（至少 12 位）" else "密码") },
            singleLine = true,
            visualTransformation =
                if (revealPassword) VisualTransformation.None else PasswordVisualTransformation(),
            keyboardOptions =
                KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { submit() }),
            trailingIcon = {
                IconButton(onClick = { revealPassword = !revealPassword }) {
                    Icon(
                        if (revealPassword) Icons.Outlined.VisibilityOff
                        else Icons.Outlined.Visibility,
                        if (revealPassword) "隐藏密码" else "显示密码",
                    )
                }
            },
            modifier =
                Modifier.fillMaxWidth().semantics {
                    contentType = if (register) ContentType.NewPassword else ContentType.Password
                },
        )
        Spacer(Modifier.height(24.dp))
        Button(
            onClick = submit,
            enabled = w.busy == 0 && username.isNotBlank() && password.isNotBlank(),
            modifier = Modifier.fillMaxWidth().height(52.dp),
        ) {
            Text(if (w.busy > 0) "正在连接…" else if (register) "创建免费账户" else "登录")
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = { register = !register }) {
                Text(if (register) "已有账户，去登录" else "创建账户")
            }
            TextButton(onClick = { advanced = !advanced }) { Text("服务器设置") }
        }
        AnimatedVisibility(advanced) {
            OutlinedTextField(
                server,
                { server = it },
                label = { Text("HTTPS 服务器地址") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
        }
        if (BuildConfig.DEBUG) {
            Spacer(Modifier.height(28.dp))
            OutlinedButton(
                onClick = {
                    server = "http://127.0.0.1:18066"
                    w.login(server, "assistant-preview", "synthetic-assistant-password")
                },
                enabled = w.busy == 0,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Icon(Icons.Outlined.Science, null, Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text("进入本机合成预览")
            }
            Text(
                "仅连接独立测试数据，不调用真实模型",
                fontSize = 12.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 8.dp),
            )
        }
        Spacer(Modifier.height(24.dp))
    }
}

@Composable
fun Panel(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Surface(
        modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = .55f)),
    ) {
        Column(Modifier.padding(20.dp), content = content)
    }
}

@Composable
fun Caption(text: String) {
    Text(
        text,
        fontSize = 13.sp,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        lineHeight = 21.sp,
    )
}

@Composable
fun EmptyState(title: String, description: String, icon: ImageVector = Icons.Outlined.Inbox) {
    Column(
        Modifier.fillMaxWidth().padding(32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Icon(icon, null, Modifier.size(34.dp), tint = MaterialTheme.colorScheme.primary)
        Spacer(Modifier.height(14.dp))
        Text(title, fontWeight = FontWeight.Medium)
        Spacer(Modifier.height(8.dp))
        Caption(description)
    }
}

@Composable
fun SectionLabel(text: String) {
    Text(
        text,
        fontSize = 14.sp,
        fontWeight = FontWeight.SemiBold,
        modifier = Modifier.padding(vertical = 12.dp),
    )
}

@Composable
fun Choice(
    label: String,
    value: String,
    options: List<Pair<String, String>>,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    var expanded by remember { mutableStateOf(false) }
    Box(modifier) {
        OutlinedButton(onClick = { expanded = true }) {
            Text(
                options.firstOrNull { it.first == value }?.second ?: label,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false),
            )
            Icon(Icons.Outlined.ExpandMore, null, Modifier.size(18.dp))
        }
        DropdownMenu(expanded, { expanded = false }) {
            options.forEach { (id, title) ->
                DropdownMenuItem(
                    text = { Text(title) },
                    onClick = {
                        onSelect(id)
                        expanded = false
                    },
                    trailingIcon = { if (id == value) Icon(Icons.Outlined.Check, null) },
                )
            }
        }
    }
}

@Composable
fun ConfirmDialog(title: String, text: String, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = { Text(text) },
        confirmButton = { TextButton(onClick = onConfirm) { Text("确认") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } },
    )
}

@Composable
fun HomeScreen(w: Workspace) {
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item {
            Text("你好，${w.name}", fontSize = 26.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(8.dp))
            Caption(if (w.synthetic) "独立合成预览 · 你的知识工作台" else "从一个想法，到一份清晰的成果。")
        }
        item {
            Panel {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Outlined.AutoAwesome, null, tint = MaterialTheme.colorScheme.primary)
                    Spacer(Modifier.width(10.dp))
                    Text("把下一步，交给灵感", fontWeight = FontWeight.SemiBold)
                }
                Spacer(Modifier.height(10.dp))
                Caption("和助手一起阅读、整理与行动。每一次重要写入，都由你确认。")
                Spacer(Modifier.height(14.dp))
                Button(onClick = { w.tab = 2 }) {
                    Text("开始对话")
                    Spacer(Modifier.width(8.dp))
                    Icon(Icons.Outlined.ArrowForward, null, Modifier.size(18.dp))
                }
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Panel(Modifier.weight(1f)) {
                    Caption("待处理")
                    Text(
                        w.todos
                            .count { it.str("status") !in listOf("done", "canceled") }
                            .toString(),
                        fontSize = 28.sp,
                        fontWeight = FontWeight.Medium,
                    )
                    Caption("最近 100 条待办")
                }
                Panel(Modifier.weight(1f)) {
                    Caption("资料空间")
                    Text(
                        w.libraries.size.toString(),
                        fontSize = 28.sp,
                        fontWeight = FontWeight.Medium,
                    )
                    Caption("可访问的资料库")
                }
            }
        }
        item {
            SectionLabel("你的工作空间")
            Panel {
                HomeLink("文档知识库", "阅读、写作与版本管理", Icons.Outlined.Description) { w.tab = 1 }
                HorizontalDivider(Modifier.padding(vertical = 12.dp))
                HomeLink("日历", "查看待办与账本日程", Icons.Outlined.CalendarMonth) { w.page = "日历" }
                HorizontalDivider(Modifier.padding(vertical = 12.dp))
                HomeLink("凭据保险库", "设备认证后按需查看", Icons.Outlined.Shield) { w.page = "凭据保险库" }
                HorizontalDivider(Modifier.padding(vertical = 12.dp))
                HomeLink("会员与用量", "查看套餐与使用额度", Icons.Outlined.DataUsage) { w.page = "会员与用量" }
            }
        }
        item {
            Caption("知识、数据与行动，保存在同一个可信空间。")
            Spacer(Modifier.height(10.dp))
        }
    }
}

@Composable
private fun HomeLink(title: String, subtitle: String, icon: ImageVector, click: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(onClick = click).padding(vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, tint = MaterialTheme.colorScheme.primary)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.Medium)
            Caption(subtitle)
        }
        Icon(Icons.Outlined.ChevronRight, null, tint = MaterialTheme.colorScheme.outline)
    }
}

fun openBrowser(context: android.content.Context, url: String) {
    val uri = Uri.parse(url)
    require(uri.scheme in listOf("https", "http") && uri.userInfo == null)
    context.startActivity(Intent(Intent.ACTION_VIEW, uri))
}
