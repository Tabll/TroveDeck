package cn.tabll.knowledgecenter.ui

import androidx.compose.animation.*
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.MenuBook
import androidx.compose.material.icons.automirrored.outlined.Notes
import androidx.compose.material.icons.automirrored.outlined.ViewSidebar
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import cn.tabll.knowledgecenter.core.*
import kotlinx.serialization.json.JsonNull

private fun stepIcon(step: Obj): ImageVector {
    val name = step.str("name")
    return when {
        step.str("kind") == "reasoning" -> Icons.Outlined.AutoAwesome
        step.str("kind") == "text" -> Icons.AutoMirrored.Outlined.Notes
        "search" in name -> Icons.Outlined.Search
        name.startsWith("kb_") -> Icons.AutoMirrored.Outlined.MenuBook
        name.startsWith("calendar_") -> Icons.Outlined.CalendarMonth
        name.startsWith("todo_") -> Icons.Outlined.Checklist
        name.startsWith("finance_") ->
            if ("statistic" in name) Icons.Outlined.BarChart
            else Icons.Outlined.AccountBalanceWallet
        name.startsWith("secrets_") -> Icons.Outlined.Key
        name.startsWith("web_") -> Icons.Outlined.Language
        else -> Icons.Outlined.Build
    }
}

@Composable
private fun Expander(open: Boolean) {
    val angle by
        animateFloatAsState(
            if (open) 180f else 0f,
            tween(if (LocalLook.current.reduced) 0 else 170),
            label = tr("展开记录"),
        )
    Icon(Icons.Outlined.ExpandMore, null, Modifier.size(18.dp).rotate(angle))
}

@Composable
private fun Reveal(open: Boolean, content: @Composable () -> Unit) {
    if (LocalLook.current.reduced) {
        if (open) content()
    } else {
        AnimatedVisibility(
            visible = open,
            enter = fadeIn(tween(145)) + expandVertically(tween(195), expandFrom = Alignment.Top),
            exit =
                fadeOut(tween(100)) + shrinkVertically(tween(165), shrinkTowards = Alignment.Top),
        ) {
            content()
        }
    }
}

@Composable
internal fun ActivityTrace(
    activity: AssistantActivity,
    preview: Boolean = false,
    inspector: Boolean = false,
    onRead: () -> Unit = {},
    inspect: () -> Unit = {},
) {
    val appearance = LocalLook.current
    val colors = MaterialTheme.colorScheme
    val separate = !preview && !inspector && appearance.layout == ChatLayout.Desk
    var choice by remember { mutableStateOf<Boolean?>(null) }
    val open =
        inspector ||
            (!separate &&
                (choice ?: (preview || (activity.live && appearance.layout == ChatLayout.Flow))))
    val expandable = activity.steps.isNotEmpty()
    Column(Modifier.fillMaxWidth()) {
        if (!inspector) {
            Row(
                Modifier.fillMaxWidth()
                    .then(
                        if (expandable)
                            Modifier.clip(RoundedCornerShape(12.dp))
                                .clickable {
                                    onRead()
                                    if (separate) inspect() else choice = !open
                                }
                                .semantics {
                                    stateDescription =
                                        if (separate) tr("查看详情")
                                        else if (open) tr("已展开") else tr("已收起")
                                }
                        else Modifier
                    )
                    .heightIn(min = 48.dp)
                    .testTag("assistant.trace"),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                MotionMark(active = activity.live)
                Text("Trove", fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                Text(
                    activity.summary,
                    Modifier.weight(1f, fill = false).semantics {
                        liveRegion = LiveRegionMode.Polite
                    },
                    color =
                        when {
                            activity.attention.isNotEmpty() -> colors.tertiary
                            activity.warning -> colors.error
                            activity.live -> colors.primary
                            else -> colors.onSurfaceVariant
                        },
                    fontSize = 14.sp,
                    lineHeight = 21.sp,
                )
                if (expandable) {
                    if (separate)
                        Icon(Icons.AutoMirrored.Outlined.ViewSidebar, null, Modifier.size(18.dp))
                    else Expander(open)
                }
            }
        }
        Reveal(open && expandable) {
            Column(
                Modifier.fillMaxWidth()
                    .padding(start = 10.dp)
                    .drawBehind {
                        val width = 1.dp.toPx()
                        val x =
                            if (layoutDirection == LayoutDirection.Ltr) width / 2
                            else size.width - width / 2
                        drawLine(
                            colors.outlineVariant,
                            Offset(x, 0f),
                            Offset(x, size.height),
                            width,
                        )
                    }
                    .padding(start = 11.dp)
            ) {
                activity.steps.forEachIndexed { index, step ->
                    key(step.str("key").ifBlank { step.id.ifEmpty { index.toString() } }) {
                        ActivityRow(step, onRead)
                    }
                }
            }
        }
    }
}

@Composable
private fun ActivityRow(step: Obj, onRead: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    val state = step.str("state")
    val active = state == "executing"
    val tone =
        when {
            active -> colors.primary
            state in listOf("denied", "expired") -> colors.tertiary
            state in listOf("failed", "interrupted") -> colors.error
            else -> colors.onSurfaceVariant
        }
    val layout = LocalLook.current.layout
    val kind = step.str("kind")
    var choice by remember { mutableStateOf<Boolean?>(null) }
    val open = choice ?: (kind == "reasoning" && layout != ChatLayout.Quiet)
    val detail = activityDetail(step)
    val large = LocalDensity.current.fontScale >= 1.5f
    Row(
        Modifier.fillMaxWidth()
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(11.dp))
            .background(if (active) colors.primary.copy(.08f) else Color.Transparent)
            .clickable {
                onRead()
                choice = !open
            }
            .semantics { stateDescription = if (open) tr("已展开") else tr("已收起") }
            .padding(horizontal = 8.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        Icon(stepIcon(step), null, Modifier.size(17.dp), tint = tone)
        Column(Modifier.weight(1f)) {
            Text(
                activityTitle(step),
                color = tone,
                fontSize = 14.sp,
                lineHeight = 20.sp,
                fontWeight = if (active) FontWeight.SemiBold else FontWeight.Medium,
            )
            if (detail.isNotEmpty())
                Text(
                    detail,
                    fontSize = 12.sp,
                    lineHeight = 18.sp,
                    color = tone,
                    maxLines = if (open) Int.MAX_VALUE else 2,
                    overflow = TextOverflow.Ellipsis,
                )
            if (large && state.isNotEmpty()) Caption(toolStateLabel(state))
        }
        if (state.isNotEmpty() && !large) {
            if (state == "completed")
                Icon(Icons.Outlined.Check, tr("已完成"), Modifier.size(16.dp), colors.primary)
            else Text(toolStateLabel(state), color = tone, fontSize = 12.sp)
        }
        Expander(open)
    }
    Reveal(open) {
        SelectionContainer {
            Column(
                Modifier.fillMaxWidth()
                    .padding(bottom = 6.dp)
                    .background(colors.surfaceVariant, RoundedCornerShape(11.dp))
                    .padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                when (kind) {
                    "tool_stream" -> Caption(tr("正在准备调用参数"))
                    "tool" -> {
                        val preview = step.child("preview")
                        Text(step.str("name"), fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                        if (preview.str("summary").isNotBlank()) Caption(preview.str("summary"))
                        if (preview.str("risk").isNotEmpty())
                            Text(
                                serviceText(preview.str("risk")),
                                color = colors.tertiary,
                                fontSize = 13.sp,
                            )
                        if (step.str("error").isNotBlank())
                            Text(step.str("error"), color = colors.error, fontSize = 13.sp)
                        if (step.child("result").str("message").isNotEmpty())
                            Caption(step.child("result").str("message"))
                        val args = step["arguments"]
                        if (args != null && args != JsonNull) {
                            var arguments by remember { mutableStateOf(false) }
                            TextButton(
                                onClick = {
                                    onRead()
                                    arguments = !arguments
                                }
                            ) {
                                Text(tr("调用参数"))
                                Expander(arguments)
                            }
                            if (arguments)
                                Text(
                                    args.toString(),
                                    fontFamily = FontFamily.Monospace,
                                    fontSize = 12.sp,
                                )
                        }
                    }
                    else ->
                        Text(
                            step.str("text").ifBlank { tr("正在整理…") },
                            fontSize = 14.sp,
                            lineHeight = 22.sp,
                        )
                }
            }
        }
    }
}
