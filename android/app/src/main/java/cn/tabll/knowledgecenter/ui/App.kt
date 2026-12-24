package cn.tabll.knowledgecenter.ui

import android.content.Intent
import android.content.res.Configuration
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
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
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.testTag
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
import androidx.core.graphics.toColorInt
import androidx.core.net.toUri
import cn.tabll.knowledgecenter.BuildConfig
import cn.tabll.knowledgecenter.R
import cn.tabll.knowledgecenter.core.*
import java.util.Locale

@Composable
fun KnowledgeTheme(w: Workspace, content: @Composable () -> Unit) {
    val dark =
        when (w.user?.str("theme_mode")) {
            "dark" -> true
            "light" -> false
            else -> isSystemInDarkTheme()
        }
    val settings = rememberLook(w.accountScope)
    val preferences = settings.value
    val reduce = preferences.reduced || systemReducedMotion()
    val selected = w.user?.str("theme_color").orEmpty().lowercase()
    val defaults = selected in listOf("", "#2d624c", "#2e6454", "#166953")
    val layout = if (w.tab == 2 && w.page.isEmpty()) preferences.layout else ChatLayout.Flow
    val base =
        when {
            !defaults ->
                runCatching { Color(selected.toColorInt()) }.getOrDefault(Color(0xFF166953))
            layout == ChatLayout.Desk -> Color(0xFF4056AD)
            layout == ChatLayout.Quiet -> Color(0xFF995235)
            else -> Color(0xFF166953)
        }
    val target =
        remember(base, dark) {
            if (dark) lerp(base, Color.White, .55f)
            else
                (0..100)
                    .asSequence()
                    .map { lerp(base, Color.Black, it / 100f) }
                    .first { it.luminance() <= .15f }
        }
    val accent by animateColorAsState(target, tween(if (reduce) 0 else 190), label = "theme")
    val colors =
        if (dark)
            darkColorScheme(
                tertiary = Color(0xFFFFC683),
                primary = accent,
                onPrimary = Color(0xFF101C18),
                secondaryContainer = accent.copy(alpha = .16f),
                onSecondaryContainer = accent,
                surfaceContainer = Color(0xFF202724),
                surfaceContainerHigh = Color(0xFF262D2A),
                outlineVariant = Color(0xFF39443F),
                primaryContainer = accent.copy(alpha = .13f),
                onPrimaryContainer = accent,
                background = Color(0xFF111514),
                surface = Color(0xFF191E1C),
                onSurface = Color(0xFFE9F0EC),
                onSurfaceVariant = Color(0xFFAFBDB7),
                surfaceVariant = Color(0xFF232B28),
                outline = Color(0xFF819089),
            )
        else
            lightColorScheme(
                tertiary = Color(0xFF935311),
                primary = accent,
                onPrimary = Color.White,
                secondaryContainer = lerp(accent, Color.White, .89f),
                onSecondaryContainer = accent,
                surfaceContainer = Color.White,
                surfaceContainerHigh = Color(0xFFF8FAF9),
                outlineVariant = Color(0xFFDFE5E1),
                primaryContainer = lerp(accent, Color.White, .9f),
                onPrimaryContainer = accent,
                background = Color(0xFFF8FAF9),
                surface = Color.White,
                onSurface = Color(0xFF1E2325),
                onSurfaceVariant = Color(0xFF626A6B),
                surfaceVariant = Color(0xFFF4F6F5),
                outline = Color(0xFF7F8C86),
            )
    val context = LocalContext.current
    val system = LocalConfiguration.current
    val language = LanguagePreference.current
    val configuration =
        remember(system, language) {
            Configuration(system).apply { setLocale(Locale.forLanguageTag(language.tag)) }
        }
    val resources =
        remember(context, configuration) {
            context.createConfigurationContext(configuration).resources
        }
    // Keep the activity context for biometric prompts and activity results.
    CompositionLocalProvider(
        LocalConfiguration provides configuration,
        LocalResources provides resources,
        LocalLookSettings provides settings,
        LocalLook provides preferences.copy(reduced = reduce),
    ) {
        MaterialTheme(
            colorScheme = colors,
            shapes =
                Shapes(
                    small = RoundedCornerShape(10.dp),
                    medium = RoundedCornerShape(16.dp),
                    large = RoundedCornerShape(20.dp),
                ),
            content = content,
        )
    }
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
        val feedback = LocalHapticFeedback.current
        var options by remember(w.accountScope) { mutableStateOf(false) }
        val tabs = listOf(tr("工作台"), tr("知识库"), tr("助手"), tr("待办"), tr("账本"))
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
            val compactRail = maxHeight < 520.dp
            val landscapeInput = keyboard && compactRail && w.tab == 2 && w.page.isEmpty()
            val rail = maxWidth >= 720.dp && !editor && w.user != null && !landscapeInput
            val surface =
                if (w.page.isEmpty() && w.tab in listOf(0, 2) && w.user != null)
                    MaterialTheme.colorScheme.surface
                else MaterialTheme.colorScheme.background
            Scaffold(
                containerColor = surface,
                snackbarHost = { SnackbarHost(snackbar) },
                topBar = {
                    if (w.user != null && !editor)
                        TopAppBar(
                            expandedHeight =
                                if (landscapeInput) 48.dp
                                else TopAppBarDefaults.TopAppBarExpandedHeight,
                            title = {
                                if (w.page.isEmpty() && w.tab == 2) {
                                    Column(
                                        Modifier.heightIn(min = 48.dp)
                                            .clickable {
                                                focus.clearFocus()
                                                options = true
                                            }
                                            .padding(vertical = 3.dp)
                                            .testTag("assistant.options"),
                                        verticalArrangement = Arrangement.Center,
                                    ) {
                                        Row(verticalAlignment = Alignment.CenterVertically) {
                                            Text(
                                                w.assistant.model.str("name").ifEmpty {
                                                    tr("选择模型")
                                                },
                                                Modifier.weight(1f, fill = false),
                                                fontSize = 16.sp,
                                                fontWeight = FontWeight.SemiBold,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis,
                                            )
                                            Icon(
                                                Icons.Outlined.ExpandMore,
                                                null,
                                                Modifier.size(18.dp),
                                            )
                                        }
                                        if (!landscapeInput)
                                            Text(
                                                LocalLook.current.layout.title +
                                                    " · " +
                                                    effortLabel(w.assistant.reasoning),
                                                fontSize = 12.sp,
                                                lineHeight = 17.sp,
                                                maxLines = 1,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            )
                                    }
                                } else if (w.page.isEmpty() && w.tab == 0) {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        BrandTile()
                                        Spacer(Modifier.width(9.dp))
                                        Text(
                                            "TroveDeck",
                                            fontSize = 18.sp,
                                            fontWeight = FontWeight.SemiBold,
                                        )
                                    }
                                } else {
                                    Text(
                                        when (w.page) {
                                            "settings" -> tr("设置")
                                            "vault" -> tr("凭据保险库")
                                            "calendar" -> tr("日历")
                                            "membership" -> tr("会员与用量")
                                            else -> tabs[w.tab]
                                        },
                                        fontSize = 20.sp,
                                        fontWeight = FontWeight.SemiBold,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            },
                            navigationIcon = {
                                if (w.page.isNotEmpty())
                                    IconButton(onClick = back) {
                                        Icon(Icons.AutoMirrored.Outlined.ArrowBack, tr("返回"))
                                    }
                            },
                            actions = {
                                if (keyboard)
                                    IconButton(onClick = { focus.clearFocus() }) {
                                        Icon(Icons.Outlined.KeyboardHide, tr("收起键盘"))
                                    }
                                if (w.page.isEmpty() && w.tab == 2) {
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            history = true
                                            w.task { w.assistant.history() }
                                        },
                                        enabled =
                                            !w.assistant.sending &&
                                                !w.assistant.changingAttachments,
                                    ) {
                                        Icon(Icons.Outlined.History, tr("对话记录"))
                                    }
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            w.assistant.newConversation()
                                        },
                                        enabled =
                                            !w.assistant.sending &&
                                                !w.assistant.changingAttachments,
                                    ) {
                                        Icon(Icons.Outlined.Add, tr("新对话"))
                                    }
                                } else if (w.page.isEmpty()) {
                                    IconButton(
                                        onClick = { w.task { w.refresh() } },
                                        enabled = w.busy == 0,
                                    ) {
                                        Icon(Icons.Outlined.Refresh, tr("刷新"))
                                    }
                                    IconButton(
                                        onClick = {
                                            focus.clearFocus()
                                            w.page = "settings"
                                        }
                                    ) {
                                        Icon(Icons.Outlined.Settings, tr("设置"))
                                    }
                                }
                            },
                            colors = TopAppBarDefaults.topAppBarColors(containerColor = surface),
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
                                    colors =
                                        NavigationBarItemDefaults.colors(
                                            selectedTextColor = MaterialTheme.colorScheme.primary,
                                            selectedIconColor = MaterialTheme.colorScheme.primary,
                                        ),
                                    selected = w.tab == i,
                                    onClick = {
                                        focus.clearFocus()
                                        if (w.tab != i)
                                            feedback.performHapticFeedback(
                                                HapticFeedbackType.SegmentTick
                                            )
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
                                    colors =
                                        NavigationRailItemDefaults.colors(
                                            selectedTextColor = MaterialTheme.colorScheme.primary,
                                            selectedIconColor = MaterialTheme.colorScheme.primary,
                                        ),
                                    selected = w.tab == i && w.page.isEmpty(),
                                    onClick = {
                                        focus.clearFocus()
                                        w.page = ""
                                        if (w.tab != i)
                                            feedback.performHapticFeedback(
                                                HapticFeedbackType.SegmentTick
                                            )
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
                                        Modifier.widthIn(
                                                max =
                                                    if (editor) 1040.dp
                                                    else if (w.tab == 2 && w.page.isEmpty()) 1180.dp
                                                    else 840.dp
                                            )
                                            .fillMaxSize(),
                                ) {
                                    when {
                                        w.restoring ->
                                            CircularProgressIndicator(
                                                Modifier.align(Alignment.Center)
                                            )
                                        w.user == null -> LoginScreen(w)
                                        editor -> DocumentEditor(w)
                                        w.page == "settings" -> SettingsScreen(w)
                                        w.page == "vault" -> VaultScreen(w)
                                        w.page == "calendar" -> CalendarScreen(w)
                                        w.page == "membership" -> MembershipScreen(w)
                                        w.tab == 0 -> HomeScreen(w)
                                        w.tab == 1 -> DocumentsScreen(w)
                                        w.tab == 2 -> AssistantScreen(w, options) { options = it }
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
        Row(verticalAlignment = Alignment.CenterVertically) {
            BrandTile()
            Spacer(Modifier.width(10.dp))
            Text(
                stringResource(R.string.app_name),
                fontSize = 20.sp,
                fontWeight = FontWeight.SemiBold,
            )
            Spacer(Modifier.weight(1f))
            val context = LocalContext.current
            val next = LanguagePreference.current.other
            TextButton(
                onClick = { LanguagePreference.select(context, next) },
                modifier = Modifier.testTag("login.language"),
                contentPadding = PaddingValues(horizontal = 6.dp),
            ) {
                Icon(Icons.Outlined.Language, null, Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text(next.nativeName)
            }
        }
        Spacer(Modifier.height(24.dp))
        Text(
            if (register) tr("创建你的工作台") else tr("登录工作台"),
            fontSize = 28.sp,
            fontWeight = FontWeight.SemiBold,
        )
        Spacer(Modifier.height(10.dp))
        Caption(tr("管理资料、待办和账本，随时与助手对话。"))
        Spacer(Modifier.height(24.dp))
        OutlinedTextField(
            username,
            { username = it },
            label = { Text(tr("用户名")) },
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
            label = { Text(if (register) tr("密码（至少 12 位）") else tr("密码")) },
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
                        if (revealPassword) tr("隐藏密码") else tr("显示密码"),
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
            Text(if (w.busy > 0) tr("正在连接…") else if (register) tr("创建免费账户") else tr("登录"))
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(onClick = { register = !register }) {
                Text(if (register) tr("已有账户，去登录") else tr("创建账户"))
            }
            TextButton(onClick = { advanced = !advanced }) { Text(tr("服务器设置")) }
        }
        AnimatedVisibility(advanced) {
            OutlinedTextField(
                server,
                { server = it },
                label = { Text(tr("HTTPS 服务器地址")) },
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
                Text(tr("进入本机合成预览"))
            }
            Text(
                tr("仅连接独立测试数据，不调用真实模型"),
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
        shape = RoundedCornerShape(17.dp),
        color = MaterialTheme.colorScheme.surface,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = .55f)),
    ) {
        Column(Modifier.padding(16.dp), content = content)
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
        confirmButton = { TextButton(onClick = onConfirm) { Text(tr("确认")) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(tr("取消")) } },
    )
}

@Composable
internal fun BrandTile() {
    Surface(
        color = MaterialTheme.colorScheme.primary,
        shape = RoundedCornerShape(9.dp),
        modifier = Modifier.size(31.dp),
    ) {
        Box(contentAlignment = Alignment.Center) {
            MotionMark(
                mark = AgentMark.Bloom,
                color = MaterialTheme.colorScheme.onPrimary,
                size = 21.dp,
            )
        }
    }
}

fun openBrowser(context: android.content.Context, url: String) {
    val uri = url.toUri()
    require(uri.scheme in listOf("https", "http") && uri.userInfo == null)
    context.startActivity(Intent(Intent.ACTION_VIEW, uri))
}
