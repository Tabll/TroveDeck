package cn.tabll.knowledgecenter.ui

import android.app.Activity
import android.app.KeyguardManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.os.Build
import android.os.PersistableBundle
import android.provider.Settings
import android.view.WindowManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.viewModelScope
import cn.tabll.knowledgecenter.R
import cn.tabll.knowledgecenter.core.*
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*

@Composable
fun TodosScreen(w: Workspace) {
    var filter by remember { mutableStateOf("active") }
    var query by remember { mutableStateOf("") }
    val visible =
        w.todos.filter { item ->
            (filter == "all" ||
                if (filter == "done") item.str("status") == "done"
                else item.str("status") !in listOf("done", "canceled")) &&
                (query.isBlank() || item.str("title").contains(query, ignoreCase = true))
        }
    var creating by remember { mutableStateOf(false) }
    var detail by remember { mutableStateOf<Obj?>(null) }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            WorkspaceHeading(tr("我的清单"), tr("显示 {0} 项 · 最多载入最近 100 条", visible.size), tr("新建待办")) {
                creating = true
            }
        }
        item {
            val states = listOf("active", "done", "all")
            LookSegments(listOf(tr("待处理"), tr("已完成"), tr("全部")), states.indexOf(filter)) {
                filter = states[it]
            }
            Spacer(Modifier.height(10.dp))
            WorkspaceSearch(query, tr("筛选已加载的待办")) { query = it }
        }
        items(visible, key = { it.id }) { item ->
            val colors = MaterialTheme.colorScheme
            val haptics = LocalHapticFeedback.current
            val title = item.str("title")
            val done = item.str("status") == "done"
            val closed = done || item.str("status") == "canceled"
            val running = item.str("current_run_id").isNotEmpty()
            val overdue = item.bool("overdue") && !closed
            Row(
                Modifier.fillMaxWidth()
                    .then(if (LocalLook.current.reduced) Modifier else Modifier.animateItem()),
                verticalAlignment = Alignment.Top,
            ) {
                IconButton(
                    onClick = {
                        w.task {
                            w.api.command(
                                "todo_set_status",
                                obj(
                                    "item_id" to item.id,
                                    "expected_version" to item.int("version"),
                                    "status" to if (closed) "todo" else "done",
                                ),
                            )
                            haptics.performHapticFeedback(HapticFeedbackType.Confirm)
                            w.refresh()
                        }
                    },
                    enabled = w.busy == 0 && !running,
                ) {
                    Icon(
                        when {
                            running -> Icons.Outlined.AutoAwesome
                            done -> Icons.Outlined.CheckCircle
                            closed -> Icons.Outlined.Restore
                            else -> Icons.Outlined.RadioButtonUnchecked
                        },
                        when {
                            running -> tr("执行中：{0}", title)
                            closed -> tr("重新打开：{0}", title)
                            else -> tr("完成：{0}", title)
                        },
                        tint = if (done || running) colors.primary else colors.onSurfaceVariant,
                    )
                }
                Column(
                    Modifier.weight(1f)
                        .clickable {
                            w.task {
                                detail = w.api.query("todo_get_item", obj("item_id" to item.id))
                            }
                        }
                        .heightIn(min = 48.dp)
                        .padding(top = 11.dp, bottom = 6.dp),
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    Text(
                        title,
                        fontWeight = FontWeight.Medium,
                        lineHeight = 24.sp,
                        textDecoration = if (closed) TextDecoration.LineThrough else null,
                        color = if (closed) colors.onSurfaceVariant else colors.onSurface,
                    )
                    if (item.str("description").isNotBlank())
                        Text(
                            item.str("description"),
                            fontSize = 14.sp,
                            lineHeight = 21.sp,
                            maxLines = 2,
                            color = colors.onSurfaceVariant,
                            overflow = TextOverflow.Ellipsis,
                        )
                    val detailText =
                        listOf(
                                when {
                                    running -> tr("AI 执行中")
                                    done -> tr("已完成")
                                    closed -> tr("已取消")
                                    item.str("assignee_type") == "ai" -> tr("交给 AI")
                                    else -> tr("由我处理")
                                },
                                if (overdue) tr("已逾期 ") + item.str("due_date")
                                else item.str("due_date"),
                                when (item.int("priority")) {
                                    3 -> tr("高优先级")
                                    2 -> tr("重要")
                                    else -> ""
                                },
                            )
                            .filter { it.isNotBlank() }
                            .joinToString(" · ")
                    Text(
                        detailText,
                        fontSize = 13.sp,
                        lineHeight = 20.sp,
                        color = if (overdue) colors.error else colors.onSurfaceVariant,
                    )
                    Spacer(Modifier.height(4.dp))
                    HorizontalDivider()
                }
            }
        }
        if (visible.isEmpty() && w.busy == 0)
            item {
                EmptyState(
                    if (query.isEmpty()) tr("当前清单没有待办") else tr("没有匹配的待办"),
                    tr("可以切换筛选范围或添加新待办。"),
                    Icons.Outlined.Checklist,
                )
            }
    }
    if (creating) {
        var title by remember { mutableStateOf("") }
        var description by remember { mutableStateOf("") }
        var list by remember { mutableStateOf(w.lists.firstOrNull()?.id.orEmpty()) }
        var date by remember { mutableStateOf("") }
        var ai by remember { mutableStateOf(false) }
        var discard by remember { mutableStateOf(false) }
        val close: () -> Unit = {
            if (title.isNotEmpty() || description.isNotEmpty()) discard = true else creating = false
        }
        if (discard)
            ConfirmDialog(
                tr("放弃未提交的待办？"),
                tr("已输入的内容将丢失。"),
                { discard = false },
                { creating = false },
            )
        if (!discard)
            AlertDialog(
                onDismissRequest = close,
                title = { Text(tr("新建待办")) },
                text = {
                    Column(
                        Modifier.verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        OutlinedTextField(
                            title,
                            { title = it },
                            label = { Text(tr("待办标题")) },
                            singleLine = true,
                        )
                        OutlinedTextField(
                            description,
                            { description = it },
                            label = { Text(tr("说明")) },
                        )
                        Choice(
                            tr("清单"),
                            list,
                            w.lists.map { it.id to it.str("name") },
                            { list = it },
                        )
                        DayField(tr("截止日期（可选）"), date) { date = it }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(ai, { ai = it })
                            Text(tr("分配给 AI"))
                        }
                        if (ai) Caption(tr("由获准的运行中 MCP 客户端领取，不自动启动执行器。"))
                    }
                },
                confirmButton = {
                    TextButton(
                        onClick = {
                            w.task {
                                w.api.command(
                                    "todo_create_item",
                                    obj(
                                        "list_id" to list,
                                        "title" to title,
                                        "description" to description,
                                        "due_date" to date.ifBlank { null },
                                        "assignee_type" to if (ai) "ai" else "human",
                                        "timezone" to w.timezone,
                                    ),
                                )
                                w.refresh()
                                creating = false
                            }
                        },
                        enabled = title.isNotBlank() && list.isNotEmpty() && w.busy == 0,
                    ) {
                        Text(tr("创建"))
                    }
                },
                dismissButton = { TextButton(onClick = close) { Text(tr("取消")) } },
            )
    }
    detail?.let { value ->
        AlertDialog(
            onDismissRequest = { detail = null },
            title = { Text(value.str("title").ifBlank { value.child("item").str("title") }) },
            text = {
                Column(Modifier.heightIn(max = 450.dp).verticalScroll(rememberScrollState())) {
                    Caption(value.str("status"))
                    Text(value.str("description"))
                    value.items("events").forEach {
                        Text(
                            it.str("text").ifBlank { it.str("kind") },
                            Modifier.padding(vertical = 8.dp),
                            fontSize = 13.sp,
                        )
                    }
                }
            },
            confirmButton = { TextButton(onClick = { detail = null }) { Text(tr("关闭")) } },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DayField(label: String, value: String, onChange: (String) -> Unit) {
    var show by remember { mutableStateOf(false) }
    OutlinedButton(onClick = { show = true }) {
        Icon(Icons.Outlined.CalendarMonth, null, Modifier.size(18.dp))
        Spacer(Modifier.width(8.dp))
        Text(value.ifBlank { label })
    }
    if (show) {
        val state =
            rememberDatePickerState(
                initialSelectedDateMillis = runCatching {
                        LocalDate.parse(value)
                            .atStartOfDay(ZoneId.of("UTC"))
                            .toInstant()
                            .toEpochMilli()
                    }
                        .getOrNull()
            )
        DatePickerDialog(
            onDismissRequest = { show = false },
            confirmButton = {
                TextButton(
                    onClick = {
                        state.selectedDateMillis?.let {
                            onChange(
                                java.time.Instant.ofEpochMilli(it)
                                    .atZone(ZoneId.of("UTC"))
                                    .toLocalDate()
                                    .toString()
                            )
                        }
                        show = false
                    }
                ) {
                    Text(tr("确定"))
                }
            },
            dismissButton = { TextButton(onClick = { show = false }) { Text(tr("取消")) } },
        ) {
            DatePicker(state)
        }
    }
}

@Composable
fun FinanceScreen(w: Workspace) {
    var entry by remember { mutableStateOf(false) }
    var detail by remember { mutableStateOf<Obj?>(null) }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            WorkspaceHeading(tr("账户余额"), tr("{0} 个账户 · 按原币种显示", w.accounts.size), tr("记一笔")) {
                entry = true
            }
        }
        items(w.accounts, key = { "account:" + it.id }) { account ->
            Panel {
                FlowRow(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                    itemVerticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        RecordSymbol(Icons.Outlined.AccountBalanceWallet)
                        Column(Modifier.weight(1f, fill = false)) {
                            Text(account.str("name"), fontWeight = FontWeight.Medium)
                            val book = w.books.firstOrNull { it.id == account.str("book_id") }
                            if (book != null) Caption(book.str("name"))
                        }
                    }
                    Text(
                        account.str("currency") + " " + money(account.str("balance")),
                        fontSize = 20.sp,
                        lineHeight = 28.sp,
                        fontWeight = FontWeight.SemiBold,
                        style = LocalTextStyle.current.copy(fontFeatureSettings = "tnum"),
                    )
                }
            }
        }
        item {
            Spacer(Modifier.height(12.dp))
            SectionLabel(tr("最近交易 · 最多 100 条"))
            HorizontalDivider()
        }
        items(w.transactions, key = { "transaction:" + it.id }) { row ->
            val kind = row.str("kind")
            val income = kind == "income"
            val status =
                when (row.str("status")) {
                    "posted" -> tr("已入账")
                    "reversed" -> tr("已冲销")
                    "draft" -> tr("草稿")
                    else -> row.str("status")
                }
            val amount = money(row.str("amount"))
            val sign =
                when {
                    amount.startsWith("-") || amount == "—" -> ""
                    income -> "+"
                    kind == "expense" -> "−"
                    else -> ""
                }
            FlowRow(
                Modifier.fillMaxWidth()
                    .clip(RoundedCornerShape(12.dp))
                    .clickable {
                        w.task {
                            detail =
                                w.api.query(
                                    "finance_get_transaction",
                                    obj("transaction_id" to row.id),
                                )
                        }
                    }
                    .heightIn(min = 56.dp)
                    .padding(vertical = 7.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalArrangement = Arrangement.spacedBy(4.dp),
                itemVerticalAlignment = Alignment.CenterVertically,
            ) {
                Row(
                    Modifier.padding(end = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    RecordSymbol(
                        when (kind) {
                            "income" -> Icons.Outlined.SouthWest
                            "expense" -> Icons.Outlined.NorthEast
                            else -> Icons.Outlined.SwapHoriz
                        }
                    )
                    Column(Modifier.weight(1f, fill = false)) {
                        Text(
                            row.str("merchant")
                                .ifBlank { row.str("category") }
                                .ifBlank { tr("账本记录") },
                            fontWeight = FontWeight.Medium,
                        )
                        Caption(
                            listOf(row.str("business_date"), status)
                                .filter { it.isNotBlank() }
                                .joinToString(" · ")
                        )
                    }
                }
                Text(
                    listOf(row.str("currency"), sign + amount)
                        .filter { it.isNotBlank() }
                        .joinToString(" "),
                    fontWeight = FontWeight.SemiBold,
                    color =
                        if (income) MaterialTheme.colorScheme.primary
                        else MaterialTheme.colorScheme.onSurface,
                    style = LocalTextStyle.current.copy(fontFeatureSettings = "tnum"),
                )
            }
            HorizontalDivider(Modifier.padding(start = 48.dp))
        }
        if (w.transactions.isEmpty() && w.busy == 0)
            item {
                EmptyState(tr("还没有交易"), tr("记账只更新账本，不会实际划款。"), Icons.Outlined.AccountBalanceWallet)
            }
    }
    if (entry) EntryDialog(w) { entry = false }
    detail?.let { value ->
        val tx = value.child("transaction").ifEmpty { value }
        AlertDialog(
            onDismissRequest = { detail = null },
            title = { Text(tr("交易详情")) },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    Text("${tx.str("currency")} ${money(tx.str("amount"))}", fontSize = 26.sp)
                    Caption(tx.str("business_date"))
                    Text(tx.str("note"))
                    SectionLabel(tr("复式分录"))
                    value.items("postings").forEach { row ->
                        Text("${row.str("account_name")}   ${row.str("amount")}", fontSize = 14.sp)
                    }
                }
            },
            confirmButton = { TextButton(onClick = { detail = null }) { Text(tr("关闭")) } },
        )
    }
}

@Composable
private fun EntryDialog(w: Workspace, dismiss: () -> Unit) {
    var book by remember { mutableStateOf(w.books.firstOrNull()?.id.orEmpty()) }
    var account by remember { mutableStateOf(w.accounts.firstOrNull()?.id.orEmpty()) }
    var kind by remember { mutableStateOf("expense") }
    var amount by remember { mutableStateOf("") }
    var category by remember { mutableStateOf(tr("日常")) }
    var merchant by remember { mutableStateOf("") }
    var date by remember { mutableStateOf(LocalDate.now(ZoneId.of(w.timezone)).toString()) }
    var confirm by remember { mutableStateOf(false) }
    var discard by remember { mutableStateOf(false) }
    val close: () -> Unit = {
        if (amount.isNotEmpty() || merchant.isNotEmpty()) discard = true else dismiss()
    }
    if (discard)
        ConfirmDialog(tr("放弃未提交的账目？"), tr("已输入的内容将丢失，尚未记入账本。"), { discard = false }, dismiss)
    if (!discard && !confirm)
        AlertDialog(
            onDismissRequest = close,
            title = { Text(tr("记一笔")) },
            text = {
                Column(
                    Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Choice(
                        tr("类型"),
                        kind,
                        listOf("expense" to tr("支出"), "income" to tr("收入")),
                        { kind = it },
                    )
                    OutlinedTextField(
                        amount,
                        { amount = it },
                        label = { Text(tr("金额")) },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                        singleLine = true,
                    )
                    Choice(
                        tr("账本"),
                        book,
                        w.books.map { it.id to it.str("name") },
                        {
                            book = it
                            account =
                                w.accounts.firstOrNull { it.str("book_id") == book }?.id.orEmpty()
                        },
                    )
                    Choice(
                        tr("资金账户"),
                        account,
                        w.accounts
                            .filter { it.str("book_id") == book }
                            .map { it.id to it.str("name") },
                        { account = it },
                    )
                    OutlinedTextField(category, { category = it }, label = { Text(tr("类别")) })
                    OutlinedTextField(merchant, { merchant = it }, label = { Text(tr("商家 / 来源")) })
                    DayField(tr("业务日期"), date) { date = it }
                }
            },
            confirmButton = {
                TextButton(
                    onClick = { confirm = true },
                    enabled =
                        validAmount(amount) &&
                            account.isNotEmpty() &&
                            category.isNotBlank() &&
                            w.busy == 0,
                ) {
                    Text(tr("记账"))
                }
            },
            dismissButton = { TextButton(onClick = close) { Text(tr("取消")) } },
        )
    if (confirm)
        ConfirmDialog(
            tr("确认记入账本？"),
            tr("{0} {1}，仅记录账本，不实际转账。", if (kind == "expense") tr("支出") else tr("收入"), amount),
            { confirm = false },
            {
                confirm = false
                w.task {
                    val currency = w.accounts.first { it.id == account }.str("currency")
                    w.api.command(
                        "finance_create_entry",
                        obj(
                            "book_id" to book,
                            "account_id" to account,
                            "kind" to kind,
                            "amount" to amount,
                            "currency" to currency,
                            "category" to category,
                            "merchant" to merchant,
                            "business_date" to date,
                        ),
                    )
                    w.refresh()
                    dismiss()
                }
            },
        )
}

@Composable
fun CalendarScreen(w: Workspace) {
    val today = LocalDate.now(ZoneId.of(w.timezone))
    var selected by remember(w.timezone) { mutableStateOf(today) }
    var retry by remember(selected) { mutableIntStateOf(0) }
    var events by remember(selected, retry) { mutableStateOf<List<Obj>?>(null) }
    var failed by remember(selected, retry) { mutableStateOf(false) }
    val day = selected
    LaunchedEffect(day, retry) {
        try {
            val response =
                w.api.query(
                    "calendar_events",
                    obj(
                        "start_date" to day.toString(),
                        "end_date" to day.plusDays(1).toString(),
                        "timezone" to w.timezone,
                    ),
                )
            if (selected == day) events = response.items()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (selected == day) {
                failed = true
                w.fail(e)
            }
        }
    }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item {
            WeekStrip(day, today) { selected = it }
            Spacer(Modifier.height(24.dp))
            SectionLabel(
                when {
                    day == today -> tr("今日日程")
                    LanguagePreference.current == InterfaceLanguage.English ->
                        day.format(
                            java.time.format.DateTimeFormatter.ofPattern(
                                "MMM d",
                                java.util.Locale.ENGLISH,
                            )
                        )
                    else -> "${day.monthValue} 月 ${day.dayOfMonth} 日"
                }
            )
            HorizontalDivider()
        }
        when {
            failed ->
                item {
                    TextButton(onClick = { retry++ }) {
                        Icon(Icons.Outlined.Refresh, null)
                        Text(tr("重新加载这一天"))
                    }
                }
            events == null ->
                item {
                    LinearProgressIndicator(Modifier.fillMaxWidth().testTag("calendar.loading"))
                }
            events.isNullOrEmpty() ->
                item {
                    EmptyState(
                        tr("当天没有日程"),
                        tr("有日期的待办、交易和日程会显示在这里。"),
                        Icons.Outlined.CalendarMonth,
                    )
                }
            else ->
                items(events.orEmpty()) { value ->
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        RecordSymbol(
                            when {
                                value.str("amount").isNotBlank() ->
                                    Icons.Outlined.AccountBalanceWallet
                                value.str("kind").startsWith("todo") ->
                                    Icons.Outlined.CheckCircleOutline
                                else -> Icons.Outlined.CalendarMonth
                            }
                        )
                        Column(
                            Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(5.dp),
                        ) {
                            Text(value.str("title"), fontWeight = FontWeight.SemiBold)
                            Caption(
                                value.str("start_at").let {
                                    if (it.isEmpty()) tr("全天") else timestamp(it, w.timezone)
                                }
                            )
                            if (value.str("amount").isNotBlank())
                                Text(
                                    listOf(value.str("currency"), money(value.str("amount")))
                                        .joinToString(" ")
                                        .trim()
                                )
                            HorizontalDivider(Modifier.padding(top = 9.dp))
                        }
                    }
                }
        }
    }
}

@Composable
fun VaultScreen(w: Workspace) {
    val context = LocalContext.current
    val activity = context as FragmentActivity
    var target by remember { mutableStateOf("") }
    var ticket by remember { mutableStateOf("") }
    var authError by remember { mutableStateOf<String?>(null) }
    var newSecret by remember { mutableStateOf(false) }
    val credential =
        rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result
            ->
            if (result.resultCode == Activity.RESULT_OK) w.reveal(target, ticket)
            else authError = tr("设备验证已取消，未读取凭据正文。")
        }
    var prompt by remember { mutableStateOf<BiometricPrompt?>(null) }
    DisposableEffect(Unit) {
        activity.window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose {
            prompt?.cancelAuthentication()
            w.revealed = null
            activity.window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
    }
    LaunchedEffect(Unit) { w.loadVault() }
    fun authenticate(item: Obj) {
        prompt?.cancelAuthentication()
        val authScope = w.api.scope
        target = item.id
        ticket = authScope
        authError = null
        val keyguard = context.getSystemService(KeyguardManager::class.java)
        if (!keyguard.isDeviceSecure) {
            authError = tr("请先为设备设置锁屏密码，再查看凭据。")
            return
        }
        if (Build.VERSION.SDK_INT < 30) {
            credential.launch(
                keyguard.createConfirmDeviceCredentialIntent(tr("验证设备身份"), tr("验证后读取所选凭据"))
            )
            return
        }
        val allowed =
            BiometricManager.Authenticators.BIOMETRIC_STRONG or
                BiometricManager.Authenticators.DEVICE_CREDENTIAL
        prompt =
            BiometricPrompt(
                    activity,
                    ContextCompat.getMainExecutor(context),
                    object : BiometricPrompt.AuthenticationCallback() {
                        override fun onAuthenticationSucceeded(
                            result: BiometricPrompt.AuthenticationResult
                        ) {
                            w.reveal(item.id, authScope)
                        }

                        override fun onAuthenticationError(code: Int, message: CharSequence) {
                            authError = tr("设备验证未完成，未读取凭据正文。")
                        }
                    },
                )
                .also {
                    it.authenticate(
                        BiometricPrompt.PromptInfo.Builder()
                            .setTitle(tr("验证设备身份"))
                            .setSubtitle(tr("查看 {0}", item.str("name")))
                            .setAllowedAuthenticators(allowed)
                            .build()
                    )
                }
    }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Panel {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    RecordSymbol(Icons.Outlined.Shield)
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        Text(tr("设备验证保护"), fontWeight = FontWeight.SemiBold)
                        Caption(tr("验证后才读取凭据。切到后台或查看 45 秒后自动隐藏。"))
                    }
                }
            }
        }
        item {
            OutlinedButton(onClick = { newSecret = true }) {
                Icon(Icons.Outlined.Add, null)
                Text(tr("添加凭据"))
            }
            authError?.let {
                Text(it, color = MaterialTheme.colorScheme.error, fontSize = 13.sp)
                TextButton(
                    onClick = { context.startActivity(Intent(Settings.ACTION_SECURITY_SETTINGS)) }
                ) {
                    Text(tr("打开设备安全设置"))
                }
            }
        }
        items(w.secrets, key = { it.id }) { value ->
            OutlinedCard(
                onClick = { authenticate(value) },
                colors =
                    CardDefaults.outlinedCardColors(
                        containerColor = MaterialTheme.colorScheme.surface
                    ),
            ) {
                Row(
                    Modifier.fillMaxWidth().padding(18.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.Key, null, tint = MaterialTheme.colorScheme.primary)
                    Spacer(Modifier.width(14.dp))
                    Column(Modifier.weight(1f)) {
                        Text(value.str("name"), fontWeight = FontWeight.Medium)
                        Caption(value.str("category"))
                    }
                    Icon(Icons.Outlined.Fingerprint, tr("验证后查看"))
                }
            }
        }
        item { RecoveryPanel(w) }
    }
    w.revealed?.let { value ->
        var show by remember { mutableStateOf(false) }
        AlertDialog(
            onDismissRequest = { w.revealed = null },
            title = { Text(value.str("name")) },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    Caption(tr("用户名"))
                    Text(value.str("username"))
                    SectionLabel(tr("密码"))
                    Text(if (show) value.str("password") else "••••••••••••", fontSize = 17.sp)
                    Row {
                        TextButton(onClick = { show = !show }) {
                            Text(if (show) tr("隐藏") else tr("显示"))
                        }
                        TextButton(
                            onClick = {
                                val manager = context.getSystemService(ClipboardManager::class.java)
                                val clip =
                                    ClipData.newPlainText(
                                        context.getString(R.string.app_name),
                                        value.str("password"),
                                    )
                                clip.description.extras =
                                    PersistableBundle().apply {
                                        putBoolean("android.content.extra.IS_SENSITIVE", true)
                                    }
                                manager.setPrimaryClip(clip)
                                w.viewModelScope.launch {
                                    delay(30_000)
                                    runCatching {
                                        if (
                                            manager.primaryClip?.getItemAt(0)?.text?.toString() ==
                                                value.str("password")
                                        )
                                            manager.clearPrimaryClip()
                                    }
                                }
                            }
                        ) {
                            Text(tr("复制 30 秒"))
                        }
                    }
                    if (value.str("url").isNotEmpty()) {
                        Caption(tr("地址"))
                        Text(value.str("url"))
                    }
                    if (value.str("notes").isNotEmpty()) {
                        SectionLabel(tr("备注"))
                        Text(value.str("notes"))
                    }
                }
            },
            confirmButton = { TextButton(onClick = { w.revealed = null }) { Text(tr("完成")) } },
        )
    }
    if (newSecret) SecretEditor(w) { newSecret = false }
}

@Composable
private fun SecretEditor(w: Workspace, dismiss: () -> Unit) {
    var name by remember { mutableStateOf("") }
    var username by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var url by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = dismiss,
        title = { Text(tr("添加凭据")) },
        text = {
            Column(
                Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedTextField(name, { name = it }, label = { Text(tr("名称")) })
                OutlinedTextField(username, { username = it }, label = { Text(tr("用户名")) })
                OutlinedTextField(
                    password,
                    { password = it },
                    label = { Text(tr("密码")) },
                    visualTransformation = PasswordVisualTransformation(),
                )
                OutlinedTextField(url, { url = it }, label = { Text(tr("地址")) })
            }
        },
        confirmButton = {
            TextButton(
                onClick = {
                    w.task {
                        w.api.command(
                            "secrets_create",
                            obj(
                                "name" to name,
                                "username" to username,
                                "password" to password,
                                "url" to url,
                            ),
                        )
                        password = ""
                        w.loadVault()
                        dismiss()
                    }
                },
                enabled = name.isNotBlank() && w.busy == 0,
            ) {
                Text(tr("保存"))
            }
        },
        dismissButton = { TextButton(onClick = dismiss) { Text(tr("取消")) } },
    )
}

@Composable
private fun RecoveryPanel(w: Workspace) {
    val recovery = w.vaultStatus.child("recovery")
    if (recovery.str("state") != "pending") return
    var password by remember { mutableStateOf("") }
    var material by remember { mutableStateOf<ByteArray?>(null) }
    var exported by remember { mutableStateOf(false) }
    val context = LocalContext.current
    var account by remember { mutableStateOf("") }
    var delivery by remember { mutableStateOf("") }
    DisposableEffect(Unit) {
        onDispose {
            material?.fill(0)
            material = null
            password = ""
        }
    }
    val output =
        rememberLauncherForActivityResult(
            ActivityResultContracts.CreateDocument("application/json")
        ) { uri ->
            val data = material
            material = null
            if (uri != null && data != null && account == w.api.scope)
                w.task {
                    try {
                        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                            context.contentResolver.openOutputStream(uri, "wt")!!.use {
                                it.write(data)
                            }
                        }
                    } finally {
                        data.fill(0)
                    }
                    exported = true
                }
            else data?.fill(0)
        }
    Panel {
        Text(tr("保存保险库恢复材料"), fontWeight = FontWeight.SemiBold)
        Caption(tr("恢复文件可解密保险库，请下载到你自己保管的位置。"))
        OutlinedTextField(
            password,
            { password = it },
            label = { Text(tr("当前登录密码")) },
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth(),
        )
        TextButton(
            onClick = {
                w.task {
                    account = w.api.scope
                    delivery = recovery.str("delivery_id")
                    val value =
                        w.api.call(
                            "vault/recovery/download",
                            "POST",
                            obj("delivery_id" to delivery, "current_password" to password),
                        )
                    password = ""
                    material = value.toString().toByteArray()
                    output.launch("TroveDeck-vault-recovery.json")
                }
            },
            enabled = password.isNotBlank() && w.busy == 0,
        ) {
            Text(tr("下载恢复文件"))
        }
        if (exported)
            Button(
                onClick = {
                    w.task {
                        w.api.call(
                            "vault/recovery/confirm",
                            "POST",
                            obj("delivery_id" to delivery, "saved" to true),
                        )
                        w.loadVault()
                    }
                },
                enabled = w.busy == 0,
            ) {
                Text(tr("我已独立保存恢复材料"))
            }
    }
}

@Composable
fun SettingsScreen(w: Workspace) {
    val context = LocalContext.current
    var color by
        remember(w.user) {
            mutableStateOf(w.user?.str("theme_color").orEmpty().ifBlank { "#2d624c" })
        }
    var logout by remember { mutableStateOf(false) }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item {
            Panel {
                Text(w.name, fontSize = 24.sp, fontWeight = FontWeight.SemiBold)
                Caption(w.user?.str("username").orEmpty())
                Caption(w.api.server)
            }
        }
        item {
            Panel {
                SectionLabel(tr("界面语言"))
                SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                    InterfaceLanguage.entries.forEachIndexed { index, language ->
                        SegmentedButton(
                            selected = LanguagePreference.current == language,
                            onClick = { LanguagePreference.select(context, language) },
                            modifier = Modifier.testTag("settings.language." + language.tag),
                            shape =
                                SegmentedButtonDefaults.itemShape(
                                    index,
                                    InterfaceLanguage.entries.size,
                                ),
                        ) {
                            Text(language.nativeName)
                        }
                    }
                }
                Caption(tr("语言仅保存在此设备上。"))
            }
        }
        item {
            Panel {
                SectionLabel(tr("外观"))
                Choice(
                    tr("外观模式"),
                    w.user?.str("theme_mode") ?: "system",
                    listOf("light" to tr("浅色"), "dark" to tr("深色"), "system" to tr("跟随系统")),
                    {
                        w.appearance(w.user?.str("theme_color").orEmpty().ifBlank { "#2d624c" }, it)
                    },
                )
                ColorChoices(color) { color = it }
                OutlinedTextField(
                    color,
                    { color = it },
                    label = { Text(tr("主题色 · #RRGGBB")) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                TextButton(
                    onClick = { w.appearance(color, w.user?.str("theme_mode") ?: "system") },
                    enabled = w.busy == 0 && color.matches(Regex("#[0-9a-fA-F]{6}")),
                ) {
                    Text(tr("保存主题色"))
                }
                Caption(tr("设置按账户保存，与网页共用。"))
            }
        }
        item {
            Panel {
                SectionLabel(tr("账户与服务"))
                TextButton(onClick = { w.page = "membership" }) { Text(tr("会员与用量")) }
                TextButton(onClick = { openBrowser(context, w.api.server + "/app/") }) {
                    Text(tr("打开完整网页工作台"))
                }
                if (w.user?.bool("admin") == true)
                    TextButton(onClick = { openBrowser(context, w.api.server + "/app/admin") }) {
                        Text(tr("打开网页管理后台"))
                    }
                Caption(tr("模型、检索、存储和语音连接由管理员统一管理。网页使用独立登录会话。"))
            }
        }
        item {
            OutlinedButton(onClick = { logout = true }, modifier = Modifier.fillMaxWidth()) {
                Text(tr("退出登录"))
            }
            Spacer(Modifier.height(20.dp))
        }
    }
    if (logout)
        ConfirmDialog(
            tr("退出当前账户？"),
            tr("本机保存的会话与临时内容会清除。已同步的文档草稿保留在服务器。"),
            { logout = false },
            {
                logout = false
                w.logout()
            },
        )
}

@Composable
fun MembershipScreen(w: Workspace) {
    val value = w.membership
    val ent = value.child("entitlement")
    val limits = ent.child("limits")
    LaunchedEffect(Unit) {
        try {
            w.membership = w.api.call("membership")
        } catch (e: Exception) {
            w.fail(e)
        }
    }
    fun quota(key: String, bytes: Boolean = false): String =
        when (val limit = limits[key]) {
            null -> "—"
            JsonNull -> tr("不限")
            else -> if (bytes) "%.1f MiB".format(limits.long(key) / 1048576.0) else limit.toString()
        }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        item {
            Panel {
                Text(
                    when {
                        ent.str("kind") == "free" && ent.child("plan").str("name") == "免费套餐" ->
                            tr("免费套餐")
                        ent.str("kind") == "legacy" && ent.child("plan").str("name") == "历史账户" ->
                            tr("历史账户权益")
                        else -> ent.child("plan").str("name").ifBlank { tr("当前套餐") }
                    },
                    fontSize = 24.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Spacer(Modifier.height(8.dp))
                Caption(
                    tr("有效期：") +
                        if (ent.str("expires_at").isBlank()) tr("长期有效")
                        else timestamp(ent.str("expires_at"), w.timezone)
                )
                Caption(
                    tr("当前周期：") +
                        timestamp(ent.str("period_start"), w.timezone) +
                        tr(" 至 ") +
                        timestamp(ent.str("period_end"), w.timezone)
                )
                Caption(tr("额度每 {0} 天重置，服务端实时核对。", limits.int("cycle_days")))
            }
        }
        item {
            Panel {
                SectionLabel(tr("本周期用量"))
                val rows =
                    listOf(
                        "Token" to
                            "${value.child("tokens").long("used")} / ${quota("token_limit")}",
                        tr("语音识别（秒）") to
                            "${value.child("speech").long("used")} / ${quota("asr_seconds_limit")}",
                        tr("网页搜索（次）") to
                            "${value.child("web").child("search").long("used")} / ${quota("web_search_limit")}",
                        tr("网页抓取（次）") to
                            "${value.child("web").child("fetch").long("used")} / ${quota("web_fetch_limit")}",
                        tr("文档空间") to
                            ("%.1f MiB".format(value.child("storage").long("bytes") / 1048576.0) +
                                " / " +
                                quota("storage_bytes", true)),
                        tr("助手附件") to
                            ("%.1f MiB"
                                .format(value.child("attachments").long("bytes") / 1048576.0) +
                                " / " +
                                quota("assistant_storage_bytes", true)),
                    )
                rows.forEach { (label, used) ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 10.dp)) {
                        Text(label, Modifier.weight(1f), fontSize = 14.sp)
                        Text(used, fontSize = 13.sp)
                    }
                }
                Caption(tr("用量包含已结算与仍在预占的部分，避免重复消费额度。"))
            }
        }
        item {
            Panel {
                SectionLabel(tr("空间权益"))
                Caption(tr("资料库：{0} 个 · 文档：{1} 份", quota("library_limit"), quota("document_limit")))
                Caption(tr("单文件上限：{0}", quota("file_bytes", true)))
                Caption(tr("长期记忆：{0} 条", quota("memory_limit")))
            }
        }
    }
}
