package cn.tabll.knowledgecenter.ui

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.graphics.toColorInt
import cn.tabll.knowledgecenter.core.*
import java.time.LocalDate

@Composable
internal fun WorkspaceHeading(
    title: String,
    subtitle: String,
    create: String? = null,
    action: () -> Unit = {},
) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(
                title,
                Modifier.semantics { heading() },
                fontSize = 26.sp,
                lineHeight = 34.sp,
                fontWeight = FontWeight.SemiBold,
            )
            if (subtitle.isNotBlank()) Caption(subtitle)
        }
        if (create != null) {
            FilledIconButton(onClick = action) { Icon(Icons.Outlined.Add, create) }
        }
    }
}

@Composable
internal fun RecordSymbol(symbol: ImageVector) {
    val colors = MaterialTheme.colorScheme
    Box(
        Modifier.size(38.dp)
            .background(colors.primaryContainer.copy(alpha = .72f), RoundedCornerShape(12.dp)),
        contentAlignment = Alignment.Center,
    ) {
        Icon(symbol, null, Modifier.size(20.dp), tint = colors.primary)
    }
}

@Composable
internal fun WorkspaceSearch(query: String, hint: String, update: (String) -> Unit) {
    val colors = MaterialTheme.colorScheme
    OutlinedTextField(
        value = query,
        onValueChange = update,
        label = { Text(hint) },
        leadingIcon = { Icon(Icons.Outlined.Search, null) },
        trailingIcon =
            if (query.isEmpty()) null
            else
                ({
                    IconButton(onClick = { update("") }) { Icon(Icons.Outlined.Close, tr("清空筛选")) }
                }),
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = colors.outlineVariant),
        singleLine = true,
    )
}

@Composable
internal fun ColorChoices(selected: String, choose: (String) -> Unit) {
    val swatches =
        listOf(
            "#2d624c" to tr("松绿"),
            "#2563EB" to tr("海蓝"),
            "#7C3AED" to tr("紫罗兰"),
            "#B45309" to tr("琥珀"),
            "#BE185D" to tr("玫瑰"),
        )
    val haptic = LocalHapticFeedback.current
    Row(
        Modifier.horizontalScroll(rememberScrollState()).selectableGroup().padding(vertical = 6.dp)
    ) {
        swatches.forEach { (hex, label) ->
            val chosen = selected.equals(hex, ignoreCase = true)
            val tint = Color(hex.toColorInt())
            Box(
                Modifier.size(50.dp)
                    .clip(CircleShape)
                    .selectable(chosen, role = Role.RadioButton) {
                        haptic.performHapticFeedback(HapticFeedbackType.SegmentTick)
                        choose(hex)
                    }
                    .semantics { contentDescription = label }
                    .padding(6.dp)
                    .background(tint, CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                if (chosen)
                    Icon(
                        Icons.Outlined.Check,
                        null,
                        tint = if (tint.luminance() < .4f) Color.White else Color.Black,
                    )
            }
        }
    }
}

@Composable
internal fun WeekStrip(selected: LocalDate, today: LocalDate, choose: (LocalDate) -> Unit) {
    val first = selected.minusDays(selected.dayOfWeek.value - 1L)
    val haptics = LocalHapticFeedback.current
    val colors = MaterialTheme.colorScheme
    val duration = if (LocalLook.current.reduced) 0 else 160
    fun select(day: LocalDate) {
        if (selected == day) return
        haptics.performHapticFeedback(HapticFeedbackType.SegmentTick)
        choose(day)
    }
    FlowRow(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        itemVerticalAlignment = Alignment.CenterVertically,
    ) {
        DayField(tr("日期"), selected.toString()) { select(LocalDate.parse(it)) }
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { select(selected.minusWeeks(1)) }) {
                Icon(Icons.Outlined.ChevronLeft, tr("上一周"))
            }
            TextButton(onClick = { select(today) }, enabled = selected != today) { Text(tr("今天")) }
            IconButton(onClick = { select(selected.plusWeeks(1)) }) {
                Icon(Icons.Outlined.ChevronRight, tr("下一周"))
            }
        }
    }
    Spacer(Modifier.height(12.dp))
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        // Keep a full tap target on narrow screens, and reveal the selected day after date picking.
        val cell = maxOf(maxWidth / 7, 48.dp * LocalDensity.current.fontScale.coerceAtLeast(1f))
        val days = rememberLazyListState()
        LaunchedEffect(selected, cell) {
            days.scrollToItem((selected.dayOfWeek.value - 4).coerceAtLeast(0))
        }
        LazyRow(Modifier.fillMaxWidth().selectableGroup(), state = days) {
            items(7) { index ->
                val date = first.plusDays(index.toLong())
                val active = date == selected
                val english = LanguagePreference.current == InterfaceLanguage.English
                val label =
                    if (english)
                        date.dayOfWeek.getDisplayName(
                            java.time.format.TextStyle.SHORT,
                            java.util.Locale.ENGLISH,
                        )
                    else "一二三四五六日"[index].toString()
                val weekday =
                    if (english)
                        date.dayOfWeek.getDisplayName(
                            java.time.format.TextStyle.FULL,
                            java.util.Locale.ENGLISH,
                        )
                    else "星期$label"
                val fill by
                    animateColorAsState(
                        when {
                            active -> colors.primary
                            date == today -> colors.primaryContainer
                            else -> Color.Transparent
                        },
                        tween(duration),
                        label = "日期背景",
                    )
                val ink by
                    animateColorAsState(
                        if (active) colors.onPrimary
                        else if (date == today) colors.primary else colors.onSurface,
                        tween(duration),
                        label = "日期文字",
                    )
                Column(
                    Modifier.width(cell)
                        .padding(horizontal = 2.dp)
                        .clip(RoundedCornerShape(16.dp))
                        .background(fill)
                        .testTag("calendar.$date")
                        .selectable(active, role = Role.RadioButton) { select(date) }
                        .semantics {
                            contentDescription =
                                "$date $weekday" + if (date == today) tr(" 今天") else ""
                        }
                        .padding(vertical = 11.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(label, fontSize = 12.sp, color = ink.copy(alpha = .82f))
                    Text(
                        date.dayOfMonth.toString(),
                        fontSize = 18.sp,
                        color = ink,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            }
        }
    }
}
