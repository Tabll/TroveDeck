package cn.tabll.knowledgecenter.core

import android.net.Uri
import androidx.compose.runtime.*
import java.util.UUID
import kotlin.math.sin
import kotlinx.coroutines.*
import kotlinx.serialization.json.*

class SpeechState(private val w: Workspace, private val scope: CoroutineScope) {
    private val audio = AudioEngine(w.getApplication())
    var visible by mutableStateOf(false)
    var phase by mutableStateOf("idle")
    var connection by mutableStateOf(obj())
    var membership by mutableStateOf(obj())
    var clip by mutableStateOf<AudioClip?>(null)
    var elapsed by mutableFloatStateOf(0f)
    var text by mutableStateOf("")
    var recent by mutableStateOf<List<Obj>>(emptyList())
    var message by mutableStateOf<String?>(null)
    var requestId by mutableStateOf("")
    var confirm by mutableStateOf(false)
    private var generation = UUID.randomUUID().toString()
    private var job: Job? = null
    private var context = ""
    val maximum
        get() = connection.int("asr_max_seconds").coerceIn(1, 120)

    val enabled
        get() = connection.id.isNotEmpty() && connection.bool("enabled")

    val remaining: Int?
        get() {
            val limits = membership.child("entitlement").child("limits")
            if (!limits.containsKey("asr_seconds_limit")) return 0
            if (limits["asr_seconds_limit"] == JsonNull) return null
            return (limits.int("asr_seconds_limit") - membership.child("speech").int("used"))
                .coerceAtLeast(0)
        }

    val canRecognize
        get() =
            phase == "ready" &&
                enabled &&
                clip != null &&
                (remaining == null || remaining!! >= clip!!.reserved)

    fun ticket() = generation + "|" + w.assistant.ticket

    fun current(token: String) =
        visible && token == ticket() && context == w.assistant.ticket && w.user != null

    fun open() {
        dispose()
        visible = true
        context = w.assistant.ticket
        phase = "loading"
        val token = ticket()
        job = scope.launch {
            try {
                val catalog = w.api.call("assistant/connections")
                val usage = w.api.call("membership")
                val results = w.api.call("assistant/speech/recent")
                if (!current(token)) return@launch
                connection =
                    catalog.items().firstOrNull { it.str("kind") == "speech" && it.bool("enabled") }
                        ?: obj()
                membership = usage
                recent = results.items()
                phase = "idle"
                val pending =
                    w.privateStore.read("speech-pending:" + w.accountScope)?.decodeToString()
                if (!pending.isNullOrBlank()) {
                    requestId = pending
                    phase = "unknown"
                    message = tr("有一条语音请求待核对，请查询原请求。")
                }
            } catch (e: Exception) {
                if (current(token)) {
                    phase = "idle"
                    message = e.message
                }
                if (e is ApiFailure && e.status == 401) w.fail(e)
            }
        }
    }

    fun startRecording(token: String) {
        if (
            !current(token) ||
                !w.foreground ||
                !enabled ||
                phase !in setOf("idle", "ready", "result")
        )
            return
        clip = null
        text = ""
        message = null
        elapsed = 0f
        phase = "recording"
        job = scope.launch {
            try {
                val result = audio.record(maximum) { if (current(token)) elapsed = it }
                if (current(token)) {
                    clip = result
                    phase = "ready"
                    requestId = UUID.randomUUID().toString()
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (current(token)) {
                    phase = "idle"
                    message = e.message
                }
            }
        }
    }

    fun stopRecording() {
        audio.stop()
    }

    fun select(uri: Uri, token: String) {
        if (!current(token)) return
        phase = "converting"
        message = null
        clip = null
        text = ""
        job = scope.launch {
            try {
                val value = audio.import(uri, maximum)
                if (current(token)) {
                    clip = value
                    requestId = UUID.randomUUID().toString()
                    phase = "ready"
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (current(token)) {
                    phase = "idle"
                    message = e.message
                }
            }
        }
    }

    fun syntheticClip() {
        if (!w.synthetic) return
        val pcm = ByteArray(64000)
        for (i in 0 until 32000) {
            val sample = (sin(i * 2.0 * Math.PI * 440 / 16000) * 1000).toInt()
            pcm[i * 2] = sample.toByte()
            pcm[i * 2 + 1] = (sample shr 8).toByte()
        }
        clip = PcmConverter(16000, 1).apply { add(pcm) }.finish()
        phase = "ready"
        text = ""
        requestId = UUID.randomUUID().toString()
        message = tr("2 秒合成音频，仅用于本机流程验收")
    }

    fun play() {
        val value = clip ?: return
        job = scope.launch {
            try {
                audio.play(value)
            } catch (e: Exception) {
                if (e !is CancellationException) message = e.message
            }
        }
    }

    fun recognize() {
        if (!canRecognize) return
        val value = clip!!
        val id = requestId
        val config = connection
        val token = ticket()
        audio.stopPlayback()
        phase = "recognizing"
        message = null
        confirm = false
        val pendingKey = "speech-pending:" + w.accountScope
        w.privateStore.write(pendingKey, id.toByteArray())
        job = scope.launch {
            try {
                val result =
                    w.api.upload(
                        "assistant/speech/$id",
                        value.wav,
                        "audio/wav",
                        mapOf(
                            "connection_id" to config.id,
                            "version" to config.int("version").toString(),
                        ),
                    )
                if (current(token)) {
                    apply(result)
                    if (phase != "unknown") w.privateStore.remove(pendingKey)
                    refreshQuota(token)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (!current(token)) return@launch
                if (e is ApiFailure && e.status in 400..499 && e.status !in setOf(408, 409)) {
                    phase = "ready"
                    message = e.message
                    w.privateStore.remove(pendingKey)
                    if (e.status == 401) w.fail(e)
                } else {
                    phase = "unknown"
                    message = tr("识别结果尚未确定，请查询原请求。不会自动重复上传。")
                }
            }
        }
    }

    private fun apply(result: Obj) {
        text = result.str("text").ifEmpty { result.str("result_text") }
        phase =
            if (text.isNotEmpty()) "result"
            else if (result.str("state") in setOf("reserved", "unknown")) "unknown" else "idle"
        message =
            if (phase == "unknown") tr("请求仍待核对，请稍后查询。")
            else if (text.isEmpty()) tr("请求已核对，结果文字已过期或不可恢复。") else null
    }

    private suspend fun refreshQuota(token: String) {
        val usage = w.api.call("membership")
        val results = w.api.call("assistant/speech/recent")
        if (current(token)) {
            membership = usage
            recent = results.items()
        }
    }

    fun lookup(id: String = requestId) {
        if (id.isEmpty()) return
        val token = ticket()
        requestId = id
        phase = "querying"
        job = scope.launch {
            try {
                val result = w.api.call("assistant/speech/$id")
                if (current(token)) {
                    apply(result)
                    if (phase != "unknown")
                        w.privateStore.remove("speech-pending:" + w.accountScope)
                    refreshQuota(token)
                }
            } catch (e: Exception) {
                if (current(token)) {
                    phase = "unknown"
                    message = e.message
                    if (e is ApiFailure && e.status == 404) {
                        phase = if (clip == null) "idle" else "ready"
                        w.privateStore.remove("speech-pending:" + w.accountScope)
                        message = tr("服务器没有该识别记录，可重新确认识别。")
                    }
                }
            }
        }
    }

    fun clearResult(id: String) = w.task {
        w.api.call("assistant/speech/$id/result", "DELETE")
        if (requestId == id) text = ""
        refreshQuota(ticket())
    }

    fun insert() {
        if (text.isBlank() || context != w.assistant.ticket) return
        val joined =
            w.assistant.draft + (if (w.assistant.draft.isBlank()) "" else "\n") + text.trim()
        if (joined.codePointCount(0, joined.length) > 16000) {
            message = tr("插入后超过 16000 个字符，请先精简文字")
            return
        }
        w.assistant.draft = joined
        val id = requestId
        if (id.isNotEmpty()) w.task { w.api.call("assistant/speech/$id/result", "DELETE") }
        dispose()
    }

    fun background() {
        audio.stop()
        if (phase == "converting") {
            job?.cancel()
            phase = "idle"
            message = tr("导入已暂停，请重新选择音频。")
        } else if (phase == "recording") message = tr("已停止录音，请回到前台检查音频。")
    }

    fun dispose() {
        generation = UUID.randomUUID().toString()
        visible = false
        confirm = false
        audio.stop()
        job?.cancel()
        job = null
        clip = null
        text = ""
        requestId = ""
        recent = emptyList()
        message = null
        phase = "idle"
    }
}
