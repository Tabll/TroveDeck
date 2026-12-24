package cn.tabll.knowledgecenter.ui

import android.animation.ValueAnimator
import android.content.Context
import androidx.compose.animation.core.*
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.MotionDurationScale
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import cn.tabll.knowledgecenter.core.AgentMark
import cn.tabll.knowledgecenter.core.AssistantLook
import kotlin.math.PI
import kotlin.math.cos

// These are the only persisted values. Account data, inputs and tool results stay out of
// preferences.
@Stable
internal class LookSettings(context: Context, scope: String) {
    private val prefs = context.getSharedPreferences("workspace_appearance", Context.MODE_PRIVATE)
    private val key = AssistantLook.key(scope)
    var value by
        mutableStateOf(
            AssistantLook.read(
                prefs.getString("$key.mark", null),
                prefs.getString("$key.layout", null),
                prefs.getBoolean("$key.reduced", false),
            )
        )
        private set

    fun change(next: AssistantLook) {
        value = next
        prefs.edit {
            putString("$key.mark", next.mark.name)
            putString("$key.layout", next.layout.name)
            putBoolean("$key.reduced", next.reduced)
        }
    }
}

@Composable
internal fun rememberLook(scope: String): LookSettings {
    val context = LocalContext.current.applicationContext
    return remember(context, scope) { LookSettings(context, scope) }
}

internal val LocalLookSettings =
    staticCompositionLocalOf<LookSettings> { error("Missing appearance provider") }
internal val LocalLook = compositionLocalOf { AssistantLook() }

@Composable
internal fun systemReducedMotion(): Boolean {
    val scale = rememberCoroutineScope().coroutineContext[MotionDurationScale]
    return (scale?.scaleFactor == 0f || !ValueAnimator.areAnimatorsEnabled())
}

private val wave = floatArrayOf(6f, 12f, 19f, 10f, 15f, 5f)

private fun smooth(value: Float): Float {
    val x = value.coerceIn(0f, 1f)
    return x * x * (3 - 2 * x)
}

@Composable
internal fun MotionMark(
    modifier: Modifier = Modifier,
    mark: AgentMark = LocalLook.current.mark,
    active: Boolean = false,
    size: Dp = 22.dp,
    color: Color = MaterialTheme.colorScheme.primary,
) {
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val playing = active && lifecycle == Lifecycle.State.RESUMED && !LocalLook.current.reduced
    val phase =
        if (playing) {
            rememberInfiniteTransition(label = "助手动效")
                .animateFloat(
                    initialValue = 0f,
                    targetValue = 1f,
                    animationSpec =
                        infiniteRepeatable(
                            tween(if (mark == AgentMark.Wave) 950 else 2800, easing = LinearEasing)
                        ),
                    label = mark.title,
                )
        } else null

    // Reading phase in the draw pass avoids invalidating the composer or Markdown on each frame.
    Canvas(modifier.size(size)) {
        val t = phase?.value ?: 0f
        val zoom = this.size.minDimension / 24f
        translate(center.x, center.y) {
            scale(zoom, zoom, Offset.Zero) {
                when (mark) {
                    AgentMark.Bloom -> {
                        val tuck = smooth((t - .57f) / .11f)
                        val turn = smooth((t - .68f) / .26f)
                        val factor = 1 - .17f * (tuck - turn)
                        rotate(tuck * 8 + turn * 82, Offset.Zero) {
                            scale(factor, factor, Offset.Zero) {
                                repeat(4) { index ->
                                    val tick = (t + 1 - index / 14f) % 1
                                    val pulse = smooth(tick / .15f) - smooth((tick - .15f) / .23f)
                                    val side = if (playing) 6.58f + .91f * pulse else 7f
                                    val x = if (index == 1 || index == 2) 5.5f else -5.5f
                                    val y = if (index > 1) 5.5f else -5.5f
                                    val origin = Offset(x - side / 2, y - side / 2)
                                    val box = Size(side, side)
                                    val opacity =
                                        if (playing) .12f + .83f * pulse
                                        else if (index == 1) .68f else .13f
                                    drawRoundRect(
                                        color,
                                        origin,
                                        box,
                                        CornerRadius(1.4f),
                                        alpha = opacity,
                                    )
                                    drawRoundRect(
                                        color,
                                        origin,
                                        box,
                                        CornerRadius(1.4f),
                                        style = Stroke(1.9f),
                                        alpha = if (playing) .75f + .25f * pulse else 1f,
                                    )
                                }
                            }
                        }
                    }
                    AgentMark.Orbit -> {
                        rotate(t * 360, Offset.Zero) {
                            repeat(2) { index ->
                                drawArc(
                                    color,
                                    24f + index * 180,
                                    132f,
                                    false,
                                    Offset(-9f, -9f),
                                    Size(18f, 18f),
                                    style = Stroke(1.8f, cap = StrokeCap.Round),
                                )
                                drawCircle(
                                    color,
                                    2f,
                                    Offset(-9f + index * 18, 0f),
                                    style = Stroke(1.7f),
                                )
                            }
                            val radius =
                                if (playing) 2.3f - .6f * cos(t * PI * 4).toFloat() else 2.5f
                            drawCircle(color, radius, Offset.Zero)
                        }
                    }
                    AgentMark.Wave -> {
                        wave.forEachIndexed { index, height ->
                            val beat = t + index * .17f / .95f
                            val h =
                                height *
                                    if (playing) .865f - .365f * cos(beat * PI * 2).toFloat()
                                    else 1f
                            drawRoundRect(
                                color,
                                Offset(index * 4f - 11, -h / 2),
                                Size(2f, h),
                                CornerRadius(1f),
                            )
                        }
                    }
                }
            }
        }
    }
}
