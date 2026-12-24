import { tr } from './i18n.ts'
export const MAX_AUDIO_BYTES = 8 * 1024 ** 2
export const SAMPLE_RATE = 16000

export function durationText(seconds: number) {
  const n = Math.max(0, Math.ceil(seconds))
  return n >= 60 ? tr('{0} 分 {1} 秒', Math.floor(n / 60), n % 60) : tr('{0} 秒', n)
}

export function encodeWav(samples: Float32Array): ArrayBuffer {
  const buffer = new ArrayBuffer(44 + samples.length * 2), view = new DataView(buffer)
  function text(offset: number, value: string) { for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i)) }
  text(0, 'RIFF'); view.setUint32(4, buffer.byteLength - 8, true); text(8, 'WAVE'); text(12, 'fmt ')
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true)
  view.setUint32(24, SAMPLE_RATE, true); view.setUint32(28, SAMPLE_RATE * 2, true)
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); text(36, 'data'); view.setUint32(40, samples.length * 2, true)
  for (let i = 0; i < samples.length; i++) { const sample = Math.max(-1, Math.min(1, samples[i] || 0)); view.setInt16(44 + i * 2, Math.round(sample * (sample < 0 ? 32768 : 32767)), true) }
  return buffer
}

function metadata(blob: Blob): Promise<number> {
  return new Promise((resolve, reject) => {
    const audio = new Audio(), url = URL.createObjectURL(blob)
    const timer = setTimeout(() => finish(new Error(tr('无法读取音频时长，请转换为 WAV 后重试。'))), 10000)
    function finish(error?: Error) {
      const duration = audio.duration
      clearTimeout(timer); audio.onloadedmetadata = null; audio.onerror = null; audio.removeAttribute('src'); audio.load(); URL.revokeObjectURL(url)
      error ? reject(error) : resolve(duration)
    }
    audio.preload = 'metadata'; audio.onloadedmetadata = () => finish(); audio.onerror = () => finish(new Error(tr('浏览器无法读取这个音频，请选择 WAV、MP3、M4A 或可播放的音频。'))); audio.src = url
  })
}

export async function normalizeAudio(blob: Blob, limit: number, recorded = false) {
  if (!blob.size || blob.size > MAX_AUDIO_BYTES) throw new Error(tr('请选择 8 MiB 以内的音频。'))
  if (!recorded) {
    const duration = await metadata(blob)
    if (!Number.isFinite(duration) || duration <= 0) throw new Error(tr('音频没有可靠的时长信息，请转换为 WAV 或重新录音。'))
    if (duration > limit) throw new Error(tr('单段音频不能超过 {0} 秒，请先裁剪。', limit))
  }
  const context = new AudioContext()
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer())
    // Recording encoders can append a few milliseconds of padding at the stop boundary.
    if (decoded.duration <= 0 || decoded.duration > limit + (recorded ? 1 : 0)) throw new Error(tr('单段音频不能超过 {0} 秒。', limit))
    const frames = Math.min(Math.ceil(decoded.duration * SAMPLE_RATE), limit * SAMPLE_RATE)
    const renderer = new OfflineAudioContext(1, frames, SAMPLE_RATE), source = renderer.createBufferSource()
    source.buffer = decoded; source.connect(renderer.destination); source.start()
    const rendered = await renderer.startRendering(), samples = rendered.getChannelData(0)
    return { blob: new Blob([encodeWav(samples)], { type: 'audio/wav' }), seconds: frames / SAMPLE_RATE,
      waveform: Array.from({ length: 48 }, (_, i) => {
        const start = Math.floor(samples.length * i / 48), end = Math.floor(samples.length * (i + 1) / 48)
        let peak = 0; for (let j = start; j < end; j += 8) peak = Math.max(peak, Math.abs(samples[j]!))
        return peak
      }) }
  } catch (error) {
    if (error instanceof DOMException) throw new Error(tr('浏览器暂不支持此音频编码，请转换为 WAV 后重试。'))
    throw error
  } finally { await context.close() }
}

export class SpeechRecorder {
  private stream?: MediaStream
  private recorder?: MediaRecorder
  private timer?: ReturnType<typeof setInterval>
  private cancelled = false
  private limit: number
  private tick: (seconds: number) => void
  private complete: (blob: Blob) => void
  private failed: (error: Error) => void
  constructor(limit: number, tick: (seconds: number) => void,
    complete: (blob: Blob) => void, failed: (error: Error) => void) {
    this.limit = limit; this.tick = tick; this.complete = complete; this.failed = failed
  }
  async start() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true }, video: false })
      if (this.cancelled) { stream.getTracks().forEach(track => track.stop()); return }
      this.stream = stream
      const mimeType = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus'].find(type => MediaRecorder.isTypeSupported(type))
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined), chunks: Blob[] = []
      this.recorder = recorder
      let size = 0
      recorder.ondataavailable = event => {
        if (this.cancelled) return
        size += event.data.size
        if (size > MAX_AUDIO_BYTES) { this.cancel(); this.failed(new Error(tr('录音超过大小上限，请缩短后重录。'))); return }
        if (event.data.size) chunks.push(event.data)
      }
      recorder.onerror = () => { this.cancel(); this.failed(new Error(tr('录音中断，请检查麦克风后重录。'))) }
      recorder.onstop = () => { this.release(); if (!this.cancelled) this.complete(new Blob(chunks, { type: recorder.mimeType })) }
      const started = performance.now()
      recorder.start(250); this.tick(0)
      this.timer = setInterval(() => { const elapsed = (performance.now() - started) / 1000; this.tick(Math.min(elapsed, this.limit)); if (elapsed >= this.limit) this.stop() }, 100)
    } catch {
      const notify = !this.cancelled
      this.cancel()
      if (notify) this.failed(new Error(tr('无法使用麦克风，请检查浏览器权限；也可以选择音频文件。')))
    }
  }
  private release() { if (this.timer) clearInterval(this.timer); this.timer = undefined; this.stream?.getTracks().forEach(track => track.stop()); this.stream = undefined }
  stop() { if (this.recorder?.state === 'recording') this.recorder.stop(); this.release() }
  cancel() { this.cancelled = true; this.stop() }
}
