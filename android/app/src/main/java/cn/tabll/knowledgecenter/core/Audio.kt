package cn.tabll.knowledgecenter.core

import android.content.Context
import android.media.*
import android.net.Uri
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.*
import kotlinx.coroutines.*

data class AudioClip(val wav: ByteArray, val samples: Int) {
    val seconds: Double
        get() = samples / 16000.0

    val reserved: Int
        get() = ceil(seconds).toInt()
}

/**
 * Streaming linear conversion, mono PCM16 at 16 kHz. Keeps only the bounded output and one input
 * frame.
 */
class PcmConverter(
    private val rate: Int,
    private val channels: Int,
    private val maximum: Int = 120,
) {
    private val output = ByteArrayOutputStream()
    private var frames = 0L
    private var next = 0.0
    private var previous = 0.0
    private var remainder = ByteArray(0)

    init {
        require(rate in 8000..192000 && channels in 1..8 && maximum in 1..120)
    }

    fun add(bytes: ByteArray) {
        val source = remainder + bytes
        val frameBytes = channels * 2
        val count = source.size / frameBytes
        for (frame in 0 until count) {
            var value = 0.0
            for (channel in 0 until channels) {
                val i = frame * frameBytes + channel * 2
                value +=
                    ((source[i].toInt() and 255) or (source[i + 1].toInt() shl 8))
                        .toShort()
                        .toDouble() / channels
            }
            while (next <= frames) {
                val sample =
                    if (frames == 0L) value
                    else previous + (value - previous) * (next - (frames - 1))
                require(output.size() + 2 <= maximum * 32000) { tr("音频超过 {0} 秒，请先裁剪", maximum) }
                val quantized = sample.roundToInt().coerceIn(-32768, 32767)
                output.write(quantized and 255)
                output.write((quantized shr 8) and 255)
                next += rate / 16000.0
            }
            frames++
            previous = value
        }
        remainder = source.copyOfRange(count * frameBytes, source.size)
    }

    fun finish(): AudioClip {
        require(remainder.isEmpty() && output.size() >= 3200) { tr("音频太短或数据不完整") }
        val pcm = output.toByteArray()
        val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
        header
            .put("RIFF".toByteArray())
            .putInt(pcm.size + 36)
            .put("WAVEfmt ".toByteArray())
            .putInt(16)
            .putShort(1)
            .putShort(1)
            .putInt(16000)
            .putInt(32000)
            .putShort(2)
            .putShort(16)
            .put("data".toByteArray())
            .putInt(pcm.size)
        return AudioClip(header.array() + pcm, pcm.size / 2)
    }
}

fun readPcmWav(bytes: ByteArray, maximum: Int): AudioClip? {
    if (
        bytes.size < 44 ||
            bytes.copyOfRange(0, 4).decodeToString() != "RIFF" ||
            bytes.copyOfRange(8, 12).decodeToString() != "WAVE"
    )
        return null
    val buffer = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
    var position = 12
    var format: Triple<Int, Int, Int>? = null
    var audio: ByteArray? = null
    while (position + 8 <= bytes.size) {
        val name = bytes.copyOfRange(position, position + 4).decodeToString()
        val length = buffer.getInt(position + 4)
        require(length >= 0 && length <= bytes.size - position - 8) { tr("WAV 文件长度无效") }
        val start = position + 8
        if (name == "fmt ") {
            require(
                length >= 16 &&
                    buffer.getShort(start).toInt() == 1 &&
                    buffer.getShort(start + 14).toInt() == 16
            ) {
                tr("请选择 16 位 PCM WAV，或 MP3 / M4A 文件")
            }
            format =
                Triple(
                    buffer.getInt(start + 4),
                    buffer.getShort(start + 2).toInt(),
                    buffer.getShort(start + 12).toInt(),
                )
        }
        if (name == "data") audio = bytes.copyOfRange(start, start + length)
        position += 8 + length + length % 2
    }
    val f = requireNotNull(format) { tr("WAV 缺少格式") }
    val data = requireNotNull(audio) { tr("WAV 缺少音频") }
    require(f.third == f.second * 2) { tr("WAV 帧长度无效") }
    return PcmConverter(f.first, f.second, maximum).apply { add(data) }.finish()
}

class AudioEngine(private val context: Context) {
    private var recorder: AudioRecord? = null
    private var player: AudioTrack? = null
    private val recording = AtomicBoolean(false)

    fun stop() {
        recording.set(false)
        runCatching { recorder?.stop() }
        stopPlayback()
    }

    fun stopPlayback() {
        player?.let {
            runCatching { it.stop() }
            it.release()
        }
        player = null
    }

    @android.annotation.SuppressLint("MissingPermission")
    suspend fun record(maximum: Int, progress: (Float) -> Unit): AudioClip =
        withContext(Dispatchers.IO) {
            check(recording.compareAndSet(false, true))
            var input: AudioRecord? = null
            try {
                var rate = 16000
                for (candidate in listOf(16000, 48000)) {
                    val minimum =
                        AudioRecord.getMinBufferSize(
                            candidate,
                            AudioFormat.CHANNEL_IN_MONO,
                            AudioFormat.ENCODING_PCM_16BIT,
                        )
                    if (minimum <= 0) continue
                    val trial =
                        runCatching {
                            AudioRecord.Builder()
                                .setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
                                .setAudioFormat(
                                    AudioFormat.Builder()
                                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                                        .setSampleRate(candidate)
                                        .setChannelMask(AudioFormat.CHANNEL_IN_MONO)
                                        .build()
                                )
                                .setBufferSizeInBytes(max(minimum * 2, 8192))
                                .build()
                        }
                            .getOrNull() ?: continue
                    if (trial.state == AudioRecord.STATE_INITIALIZED) {
                        input = trial
                        rate = candidate
                        break
                    } else trial.release()
                }
                val source = requireNotNull(input) { tr("无法打开麦克风，请检查权限和音频设备") }
                recorder = source
                val converter = PcmConverter(rate, 1, maximum)
                val chunk = ByteArray(4096)
                var bytes = 0
                source.startRecording()
                while (
                    recording.get() &&
                        currentCoroutineContext().isActive &&
                        bytes < rate * 2 * maximum
                ) {
                    val count = source.read(chunk, 0, min(chunk.size, rate * 2 * maximum - bytes))
                    if (count < 0) {
                        if (!recording.get()) break else error(tr("录音设备已断开"))
                    }
                    if (count == 0) continue
                    converter.add(chunk.copyOf(count))
                    bytes += count
                    withContext(Dispatchers.Main) { progress(bytes.toFloat() / (rate * 2)) }
                }
                converter.finish()
            } finally {
                recording.set(false)
                runCatching { input?.stop() }
                input?.release()
                recorder = null
            }
        }

    suspend fun import(uri: Uri, maximum: Int): AudioClip =
        withContext(Dispatchers.IO) {
            val raw =
                context.contentResolver.openInputStream(uri)?.use { stream ->
                    val bytes = ByteArrayOutputStream()
                    val chunk = ByteArray(8192)
                    while (true) {
                        val count = stream.read(chunk)
                        if (count < 0) break
                        require(bytes.size() + count <= 8 * 1024 * 1024) { tr("音频原文件最大 8 MiB") }
                        bytes.write(chunk, 0, count)
                        ensureActive()
                    }
                    bytes.toByteArray()
                } ?: error(tr("无法读取所选文件"))
            readPcmWav(raw, maximum)?.let {
                return@withContext it
            }
            val extractor = MediaExtractor()
            var decoder: MediaCodec? = null
            try {
                context.contentResolver.openAssetFileDescriptor(uri, "r")!!.use { file ->
                    if (file.declaredLength >= 0)
                        extractor.setDataSource(
                            file.fileDescriptor,
                            file.startOffset,
                            file.declaredLength,
                        )
                    else extractor.setDataSource(file.fileDescriptor)
                }
                val track =
                    (0 until extractor.trackCount).firstOrNull {
                        extractor
                            .getTrackFormat(it)
                            .getString(MediaFormat.KEY_MIME)
                            ?.startsWith("audio/") == true
                    } ?: error(tr("文件不含音轨"))
                extractor.selectTrack(track)
                val format = extractor.getTrackFormat(track)
                if (format.containsKey(MediaFormat.KEY_DURATION))
                    require(format.getLong(MediaFormat.KEY_DURATION) <= maximum * 1_000_000L) {
                        tr("音频超过 {0} 秒", maximum)
                    }
                val codec = MediaCodec.createDecoderByType(format.getString(MediaFormat.KEY_MIME)!!)
                decoder = codec
                codec.configure(format, null, null, 0)
                codec.start()
                var converter =
                    PcmConverter(
                        format.getInteger(MediaFormat.KEY_SAMPLE_RATE),
                        format.getInteger(MediaFormat.KEY_CHANNEL_COUNT),
                        maximum,
                    )
                val info = MediaCodec.BufferInfo()
                var ended = false
                var consumed = false
                val deadline = android.os.SystemClock.elapsedRealtime() + 30_000
                while (true) {
                    ensureActive()
                    check(android.os.SystemClock.elapsedRealtime() < deadline) { tr("音频转换超时") }
                    if (!ended) {
                        val index = codec.dequeueInputBuffer(10_000)
                        if (index >= 0) {
                            val buffer = codec.getInputBuffer(index)!!
                            val size = extractor.readSampleData(buffer, 0)
                            if (size < 0) {
                                codec.queueInputBuffer(
                                    index,
                                    0,
                                    0,
                                    0,
                                    MediaCodec.BUFFER_FLAG_END_OF_STREAM,
                                )
                                ended = true
                            } else {
                                codec.queueInputBuffer(index, 0, size, extractor.sampleTime, 0)
                                extractor.advance()
                            }
                        }
                    }
                    val out = codec.dequeueOutputBuffer(info, 10_000)
                    if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                        check(!consumed) { tr("音轨格式发生变化，请使用固定格式音频") }
                        val f = codec.outputFormat
                        require(
                            !f.containsKey(MediaFormat.KEY_PCM_ENCODING) ||
                                f.getInteger(MediaFormat.KEY_PCM_ENCODING) ==
                                    AudioFormat.ENCODING_PCM_16BIT
                        ) {
                            tr("音频编码暂不支持")
                        }
                        converter =
                            PcmConverter(
                                f.getInteger(MediaFormat.KEY_SAMPLE_RATE),
                                f.getInteger(MediaFormat.KEY_CHANNEL_COUNT),
                                maximum,
                            )
                    }
                    if (out >= 0) {
                        if (
                            info.size > 0 && info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0
                        ) {
                            val data = ByteArray(info.size)
                            codec.getOutputBuffer(out)!!.apply {
                                position(info.offset)
                                limit(info.offset + info.size)
                                get(data)
                            }
                            converter.add(data)
                            consumed = true
                        }
                        codec.releaseOutputBuffer(out, false)
                        if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) break
                    }
                }
                converter.finish()
            } finally {
                runCatching { decoder?.stop() }
                decoder?.release()
                extractor.release()
            }
        }

    suspend fun play(clip: AudioClip) =
        withContext(Dispatchers.IO) {
            stopPlayback()
            val track =
                AudioTrack.Builder()
                    .setAudioAttributes(
                        AudioAttributes.Builder()
                            .setUsage(AudioAttributes.USAGE_MEDIA)
                            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                            .build()
                    )
                    .setAudioFormat(
                        AudioFormat.Builder()
                            .setSampleRate(16000)
                            .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                            .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                            .build()
                    )
                    .setTransferMode(AudioTrack.MODE_STREAM)
                    .setBufferSizeInBytes(8192)
                    .build()
            player = track
            try {
                track.play()
                var offset = 44
                while (offset < clip.wav.size && player === track) {
                    ensureActive()
                    val count = track.write(clip.wav, offset, min(4096, clip.wav.size - offset))
                    if (count <= 0) break
                    offset += count
                }
                while (player === track && track.playbackHeadPosition < clip.samples) {
                    ensureActive()
                    delay(20)
                }
            } finally {
                if (player === track) stopPlayback()
            }
        }
}
