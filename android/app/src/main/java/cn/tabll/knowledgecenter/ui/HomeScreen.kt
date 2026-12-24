package cn.tabll.knowledgecenter.ui

import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowForward
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import cn.tabll.knowledgecenter.core.*
import java.time.LocalDate
import java.time.ZoneId

@Composable
fun HomeScreen(w: Workspace) {
    val colors = MaterialTheme.colorScheme
    val day = LocalDate.now(ZoneId.of(w.timezone)).toString()
    val upcoming =
        remember(w.todos) {
            w.todos
                .filterNot { it.str("status") in listOf("done", "canceled") }
                .sortedWith(
                    compareBy<Obj> { it.str("due_date").ifBlank { "9999" } }
                        .thenByDescending { it.int("priority") }
                )
                .take(3)
        }
    val documents = w.documents
    val recent = if (documents.trash) emptyList() else documents.items.take(3)
    LazyColumn(
        Modifier.widthIn(max = 720.dp).fillMaxSize().testTag("workspace.overview"),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 14.dp),
    ) {
        item {
            Caption(w.name + if (w.synthetic) tr(" · 合成预览") else tr(" · 个人空间"))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    tr("我的一天"),
                    Modifier.weight(1f).semantics { heading() },
                    fontSize = 30.sp,
                    lineHeight = 38.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                TextButton(onClick = { w.page = "calendar" }) {
                    Icon(Icons.Outlined.CalendarMonth, tr("日历"), Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(day)
                }
            }
            Spacer(Modifier.height(19.dp))
            Surface(
                onClick = { w.tab = 2 },
                modifier = Modifier.fillMaxWidth().testTag("home.assistant"),
                shape = RoundedCornerShape(15.dp),
                color = colors.primaryContainer,
                contentColor = colors.primary,
            ) {
                Row(
                    Modifier.padding(horizontal = 16.dp, vertical = 16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    val status = w.assistant.active?.str("state")
                    MotionMark(active = status == "running" && w.assistant.streamNotice == null)
                    Text(
                        when {
                            status == "awaiting_approval" -> tr("助手正在等待确认")
                            w.assistant.conversation == null -> tr("和助手对话")
                            else -> tr("继续和助手对话")
                        },
                        Modifier.weight(1f),
                        fontWeight = FontWeight.Medium,
                    )
                    Icon(Icons.AutoMirrored.Outlined.ArrowForward, null, Modifier.size(20.dp))
                }
            }
            HomeHeading(tr("接下来"), tr("全部待办")) { w.tab = 3 }
        }
        items(upcoming, key = { "todo:" + it.id }) { item ->
            HomeTask(w, item)
            HorizontalDivider(Modifier.padding(start = 48.dp))
        }
        if (upcoming.isEmpty() && w.busy == 0) item { HomeNote(tr("暂无待处理事项")) }
        item {
            HomeHeading(if (documents.library.isEmpty()) tr("最近的资料") else tr("所选资料库"), tr("查看文档")) {
                w.tab = 1
            }
        }
        items(recent, key = { "doc:" + it.id }) { document ->
            WorkspaceLink(
                document.str("title"),
                timestamp(document.str("updated_at"), w.timezone),
                Icons.Outlined.Description,
            ) {
                w.tab = 1
                documents.open(document)
            }
        }
        if (recent.isEmpty() && w.busy == 0)
            item {
                HomeNote(if (documents.trash) tr("当前正在查看回收站") else tr("还没有资料"))
            }
        item {
            Spacer(Modifier.height(24.dp))
            WorkspaceLink(tr("凭据保险库"), tr("验证设备身份后查看"), Icons.Outlined.Shield) { w.page = "vault" }
            WorkspaceLink(tr("会员与用量"), tr("查看套餐与使用额度"), Icons.Outlined.DataUsage) {
                w.page = "membership"
            }
        }
    }
}

@Composable
private fun HomeHeading(title: String, label: String, onClick: () -> Unit) {
    Row(Modifier.padding(top = 20.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(
            title,
            Modifier.weight(1f).semantics { heading() },
            fontWeight = FontWeight.SemiBold,
            fontSize = 17.sp,
        )
        TextButton(onClick = onClick) {
            Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.width(5.dp))
            Icon(
                Icons.AutoMirrored.Outlined.ArrowForward,
                null,
                Modifier.size(15.dp),
                MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
    HorizontalDivider()
}

@Composable
private fun HomeNote(text: String) {
    Box(Modifier.padding(vertical = 18.dp)) { Caption(text) }
}

@Composable
private fun HomeTask(w: Workspace, item: Obj) {
    val manual = item.str("assignee_type") == "human" && item.str("current_run_id").isEmpty()
    val haptic = LocalHapticFeedback.current
    val title = item.str("title")
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        if (manual)
            IconButton(
                onClick = {
                    w.task {
                        w.api.command(
                            "todo_set_status",
                            obj(
                                "item_id" to item.id,
                                "expected_version" to item.int("version"),
                                "status" to "done",
                            ),
                        )
                        haptic.performHapticFeedback(HapticFeedbackType.Confirm)
                        w.refresh()
                    }
                },
                enabled = w.busy == 0,
            ) {
                Icon(
                    Icons.Outlined.RadioButtonUnchecked,
                    tr("完成：{0}", title),
                    Modifier.size(22.dp),
                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        else
            Box(Modifier.size(48.dp), contentAlignment = Alignment.Center) {
                Icon(
                    Icons.Outlined.AutoAwesome,
                    null,
                    Modifier.size(20.dp),
                    MaterialTheme.colorScheme.primary,
                )
            }
        Column(
            Modifier.weight(1f).clickable { w.tab = 3 }.padding(vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Text(title, maxLines = 2, overflow = TextOverflow.Ellipsis, lineHeight = 23.sp)
            val detail =
                listOf(
                        if (manual) tr("由我处理") else tr("AI 协作"),
                        if (item.bool("overdue")) tr("已逾期 ") + item.str("due_date")
                        else item.str("due_date"),
                        if (item.int("priority") == 3) tr("高优先级") else "",
                    )
                    .filter { it.isNotBlank() }
                    .joinToString(" · ")
            Text(
                detail,
                fontSize = 12.sp,
                lineHeight = 18.sp,
                color =
                    if (item.bool("overdue")) MaterialTheme.colorScheme.error
                    else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun WorkspaceLink(title: String, detail: String, symbol: ImageVector, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .clickable(onClick = onClick)
            .padding(vertical = 13.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Box(
            Modifier.size(36.dp)
                .background(
                    MaterialTheme.colorScheme.primary.copy(.08f),
                    RoundedCornerShape(11.dp),
                ),
            contentAlignment = Alignment.Center,
        ) {
            Icon(symbol, null, Modifier.size(18.dp), MaterialTheme.colorScheme.primary)
        }
        Column(Modifier.weight(1f)) {
            Text(
                title,
                fontWeight = FontWeight.Medium,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            Caption(detail)
        }
        Icon(
            Icons.Outlined.ChevronRight,
            null,
            Modifier.size(17.dp),
            MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
    HorizontalDivider(Modifier.padding(start = 48.dp))
}
