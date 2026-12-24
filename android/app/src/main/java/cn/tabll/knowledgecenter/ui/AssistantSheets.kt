package cn.tabll.knowledgecenter.ui

import androidx.compose.animation.Crossfade
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import cn.tabll.knowledgecenter.core.*

@Composable
internal fun LookSegments(labels: List<String>, selected: Int, onSelect: (Int) -> Unit) {
    val colors = MaterialTheme.colorScheme
    val haptics = LocalHapticFeedback.current
    Row(
        Modifier.fillMaxWidth()
            .selectableGroup()
            .background(colors.surfaceVariant, RoundedCornerShape(15.dp))
            .padding(4.dp)
    ) {
        labels.forEachIndexed { index, text ->
            val active = selected == index
            val fill by
                animateColorAsState(
                    if (active) colors.surface else Color.Transparent,
                    tween(if (LocalLook.current.reduced) 0 else 170),
                    label = "selectionBackground",
                )
            Box(
                Modifier.weight(1f)
                    .clip(RoundedCornerShape(12.dp))
                    .background(fill)
                    .selectable(active, role = Role.RadioButton) {
                        if (!active) {
                            haptics.performHapticFeedback(HapticFeedbackType.SegmentTick)
                            onSelect(index)
                        }
                    }
                    .heightIn(min = 48.dp)
                    .padding(horizontal = 3.dp, vertical = 7.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text,
                    fontSize = 14.sp,
                    textAlign = TextAlign.Center,
                    fontWeight = if (active) FontWeight.SemiBold else FontWeight.Normal,
                    color = if (active) colors.onSurface else colors.onSurfaceVariant,
                )
            }
        }
    }
}

// A local sample only. The sheet has no reference to the API, camera, microphone or drafts.
private fun sample(stage: Int): AssistantActivity {
    val steps = buildList {
        add(
            obj(
                "kind" to "reasoning",
                "key" to "0:reasoning",
                "text" to tr("按人民币账本的订阅分类查询本月支出，再核对每笔已入账的流水。"),
            )
        )
        if (stage != 0) {
            add(
                obj(
                    "kind" to "tool",
                    "key" to "0:book",
                    "name" to "finance_list_books",
                    "state" to "completed",
                    "preview" to
                        obj(
                            "label" to tr("查看账本"),
                            "summary" to tr("已选定本月账本。"),
                            "targets" to listOf(obj("title" to tr("个人账本 · CNY"))),
                        ),
                )
            )
            add(
                obj(
                    "kind" to "tool",
                    "key" to "0:stat",
                    "name" to "finance_statistics",
                    "state" to if (stage == 1) "executing" else "completed",
                    "preview" to
                        obj(
                            "label" to tr("查询账本统计"),
                            "summary" to tr("按本月日期范围读取收支分类。"),
                            "targets" to listOf(obj("title" to tr("12 月 · 人民币"))),
                        ),
                )
            )
        }
    }
    return describeActivity(
        obj("state" to if (stage == 2) "completed" else "running", "blocks" to steps)
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MotionSheet(settings: LookSettings, dismiss: () -> Unit) {
    val look = settings.value
    val colors = MaterialTheme.colorScheme
    val feedback = LocalHapticFeedback.current
    var stage by remember { mutableIntStateOf(1) }
    ModalBottomSheet(
        onDismissRequest = dismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = colors.surface,
    ) {
        Column(Modifier.padding(horizontal = 20.dp).padding(bottom = 8.dp)) {
            Column(
                Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(
                        tr("思考与工具动效"),
                        Modifier.semantics { heading() },
                        fontSize = 20.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Caption(tr("本地预览 · 不调用模型或工具"))
                    if (systemReducedMotion()) Caption(tr("系统已关闭动态效果，预览将保持静止。"))
                }
                Row(
                    Modifier.fillMaxWidth().selectableGroup(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    AgentMark.entries.forEach { mark ->
                        val active = mark == look.mark
                        val shape = RoundedCornerShape(15.dp)
                        val fill by
                            animateColorAsState(
                                if (active) colors.primaryContainer else colors.surface,
                                tween(if (LocalLook.current.reduced) 0 else 180),
                                label = "motionSelection",
                            )
                        Box(
                            Modifier.weight(1f)
                                .clip(shape)
                                .background(fill)
                                .border(
                                    1.dp,
                                    if (active) colors.primary else colors.outlineVariant,
                                    shape,
                                )
                                .testTag("motion." + mark.name)
                                .selectable(active, role = Role.RadioButton) {
                                    if (!active) {
                                        feedback.performHapticFeedback(
                                            HapticFeedbackType.SegmentTick
                                        )
                                        settings.change(look.copy(mark = mark))
                                    }
                                }
                                .padding(8.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            Column(
                                Modifier.padding(vertical = 8.dp),
                                horizontalAlignment = Alignment.CenterHorizontally,
                                verticalArrangement = Arrangement.spacedBy(11.dp),
                            ) {
                                MotionMark(mark = mark, size = 30.dp, active = true)
                                Text(
                                    mark.title,
                                    fontSize = 14.sp,
                                    fontWeight =
                                        if (active) FontWeight.SemiBold else FontWeight.Normal,
                                    color = if (active) colors.primary else colors.onSurface,
                                )
                            }
                            if (active)
                                Icon(
                                    Icons.Outlined.Check,
                                    null,
                                    Modifier.align(Alignment.TopEnd).size(15.dp),
                                    colors.primary,
                                )
                        }
                    }
                }
                LookSegments(listOf(tr("思考中"), tr("调用工具"), tr("已完成")), stage) { stage = it }
                // Start with the full tool example. Reserve its measured height so a
                // shorter phase never moves the controls under a user's finger.
                BoxWithConstraints(Modifier.fillMaxWidth()) {
                    val density = LocalDensity.current
                    var reserved by remember(maxWidth, density) { mutableStateOf(0.dp) }
                    Crossfade(
                        targetState = stage,
                        modifier =
                            Modifier.fillMaxWidth().heightIn(min = reserved).onSizeChanged {
                                val height = with(density) { it.height.toDp() }
                                if (height > reserved) reserved = height
                            },
                        animationSpec = tween(if (look.reduced) 0 else 160),
                        label = tr("预览阶段"),
                    ) { phase ->
                        ActivityTrace(
                            remember(phase, LanguagePreference.current) { sample(phase) },
                            preview = true,
                        )
                    }
                }
                Spacer(Modifier.height(2.dp))
            }
            HorizontalDivider()
            Row(
                Modifier.fillMaxWidth().padding(vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(
                    Modifier.weight(1f).heightIn(min = 48.dp).testTag("motion.reduced").toggleable(
                        look.reduced,
                        role = Role.Switch,
                    ) {
                        settings.change(look.copy(reduced = it))
                    },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Switch(look.reduced, onCheckedChange = null)
                    Spacer(Modifier.width(10.dp))
                    Text(tr("减少动态效果"), fontSize = 14.sp)
                }
                Button(onClick = dismiss, modifier = Modifier.testTag("motion.done")) {
                    Text(tr("完成"))
                }
            }
        }
    }
}

@Composable
internal fun TurnInspector(run: Obj?, paused: Boolean, openSource: (String) -> Unit) {
    Column(
        Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(18.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(
            tr("本轮详情"),
            Modifier.semantics { heading() },
            fontWeight = FontWeight.SemiBold,
            fontSize = 20.sp,
        )
        if (run == null) {
            Caption(tr("开始对话后，可以在这里核对工具记录、来源与成果。"))
            return@Column
        }
        Caption(run.str("prompt").take(140).ifEmpty { tr("图片对话") })
        if (run.items("sources").isNotEmpty()) {
            SectionLabel(tr("引用来源"))
            run.items("sources").forEachIndexed { index, value ->
                val available = value.bool("available")
                Row(
                    Modifier.fillMaxWidth()
                        .clickable(enabled = available) { openSource(value.id) }
                        .heightIn(min = 48.dp)
                        .padding(vertical = 6.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Caption((index + 1).toString())
                    Column(Modifier.weight(1f)) {
                        Text(
                            if (available) value.str("title") else tr("来源不可用"),
                            fontWeight = FontWeight.Medium,
                        )
                        if (available)
                            Caption(
                                when {
                                    value.str("kind") == "web" -> tr("网页快照")
                                    value.bool("historical") -> tr("引用时版本")
                                    else -> tr("资料片段")
                                }
                            )
                    }
                    Icon(if (available) Icons.Outlined.ChevronRight else Icons.Outlined.Lock, null)
                }
            }
        }
        if (run.items("artifacts").isNotEmpty()) {
            SectionLabel(tr("对话成果"))
            run.items("artifacts").forEach { Text(it.str("title")) }
            Caption(tr("在对话末尾审阅成果。"))
        }
        val activity =
            remember(run, paused, LanguagePreference.current) { describeActivity(run, paused) }
        if (activity.steps.isNotEmpty()) {
            SectionLabel(tr("执行过程"))
            ActivityTrace(activity, inspector = true)
        } else Caption(if (activity.live) activity.summary else tr("本轮没有可展开的执行记录。"))
        if (activity.attention.isNotEmpty()) Caption(tr("请在对话中核对操作。"))
    }
}
