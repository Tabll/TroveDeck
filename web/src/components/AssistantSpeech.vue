<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Mic, Pause, Play, Square, Upload, X } from '@lucide/vue'
import { api, dateText } from '../api'
import { durationText, normalizeAudio, SpeechRecorder } from '../speech'

const props = defineProps<{ connection: any; remaining: number; disabled: boolean }>()
const emit = defineEmits<{ close: []; insert: [text: string] }>()
const picker = ref<HTMLInputElement>(), player = ref<HTMLAudioElement>()
const phase = ref<'idle'|'permission'|'recording'|'converting'|'ready'|'recognizing'|'result'>('idle')
const elapsed = ref(0), seconds = ref(0), name = ref(''), url = ref(''), waveform = ref<number[]>([])
const text = ref(''), error = ref(''), requestId = ref(''), charge = ref<any>(null), recent = ref<any[]>([]), playing = ref(false)
const locked = computed(() => ['permission', 'recording', 'converting', 'recognizing'].includes(phase.value))
const canRecord = typeof navigator.mediaDevices?.getUserMedia === 'function' && typeof MediaRecorder !== 'undefined' && typeof AudioContext !== 'undefined'
let recorder: SpeechRecorder | undefined, audio: Blob | undefined, disposed = false, generation = 0
const limit = Math.min(120, props.connection.asr_max_seconds || 120)

function clearAudio() { player.value?.pause(); playing.value = false; if (url.value) URL.revokeObjectURL(url.value); url.value = ''; audio = undefined; waveform.value = [] }
function reset() { generation++; recorder?.cancel(); recorder = undefined; clearAudio(); text.value = ''; error.value = ''; charge.value = null; requestId.value = ''; phase.value = 'idle' }
async function prepare(blob: Blob, label: string, recorded = false) {
  const current = ++generation; phase.value = 'converting'; error.value = ''; clearAudio()
  try {
    const value = await normalizeAudio(blob, limit, recorded)
    if (disposed || current !== generation) return
    audio = value.blob; url.value = URL.createObjectURL(audio); seconds.value = value.seconds; waveform.value = value.waveform; name.value = label; phase.value = 'ready'; requestId.value = crypto.randomUUID()
  } catch (e: any) { if (!disposed && current === generation) { error.value = e.message; phase.value = 'idle' } }
}
function selected(event: Event) { const input = event.target as HTMLInputElement, file = input.files?.[0]; input.value = ''; if (file && !locked.value) { reset(); void prepare(file, file.name) } }
function record() {
  reset(); phase.value = 'permission'; elapsed.value = 0
  recorder = new SpeechRecorder(limit, value => { elapsed.value = value; phase.value = 'recording' },
    blob => { if (!disposed) void prepare(blob, tr('我的录音'), true) },
    e => { if (!disposed) { error.value = e.message; phase.value = 'idle' } })
  void recorder.start()
}
function stop() { phase.value = 'converting'; recorder?.stop() }
function hidden() { if (document.hidden && phase.value === 'recording') stop(); else if (document.hidden && phase.value === 'permission') reset() }
async function play() { if (!player.value) return; if (playing.value) player.value.pause(); else try { await player.value.play() } catch { error.value = tr('音频暂不能播放，请重新选择。') } }
function display(result: any) {
  charge.value = result
  if (result.state === 'reserved') { phase.value = 'recognizing'; return }
  phase.value = 'result'; text.value = result.result_available ? result.text : ''
  error.value = result.state === 'unknown' ? tr('识别结果未知，时长暂时预占。不会自动重试，可在会员用量中查看并联系管理员核对。')
    : result.http_status === 200 && result.result_available ? '' : result.http_status === 200 ? tr('识别文字已清除或过期。') : tr('此次未取得识别结果，请检查配置、额度或重新录音。')
}
async function loadRecent() { try { const value = await api('assistant/speech/recent'); if (!disposed) recent.value = value.items } catch { /* A fresh upload can still proceed; no hidden retry. */ } }
async function check(id = requestId.value) {
  const current = generation
  try { const value = await api('assistant/speech/' + id); if (!disposed && current === generation) { requestId.value = id; display(value) } }
  catch (e: any) { if (!disposed && current === generation) error.value = e.status === 404 ? tr('服务器尚无此识别记录。请稍后再查询，避免重复上传。') : e.message }
}
async function recognize() {
  if (!audio || phase.value !== 'ready') return
  const id = requestId.value, current = generation; error.value = ''; phase.value = 'recognizing'; player.value?.pause()
  try {
    const result = await api(`assistant/speech/${id}?connection_id=${props.connection.id}&version=${props.connection.version}`,
      { method: 'PUT', headers: { 'Content-Type': 'audio/wav' }, body: audio })
    if (!disposed && current === generation) { display(result); void loadRecent() }
  } catch (e: any) {
    if (disposed || current !== generation) return
    if (e.status && e.status < 500) { phase.value = 'ready'; error.value = e.message }
    else { error.value = tr('连接中断，识别可能仍在处理。请查询本次结果，不会自动重复提交。'); await check(id) }
  }
}
async function clear(id: string) { try { await api(`assistant/speech/${id}/result`, { method: 'DELETE' }); recent.value = recent.value.filter(row => row.id !== id); if (requestId.value === id) reset() } catch (e: any) { error.value = e.message } }
function insert() {
  if (!text.value.trim() || text.value.length > props.remaining || props.disabled) return
  const id = requestId.value
  emit('insert', text.value)
  if (id) void api(`assistant/speech/${id}/result`, { method: 'DELETE' }).catch(() => {})
  emit('close')
}
onMounted(() => { void loadRecent(); document.addEventListener('visibilitychange', hidden) })
onBeforeUnmount(() => { disposed = true; generation++; recorder?.cancel(); clearAudio(); document.removeEventListener('visibilitychange', hidden) })
</script>

<template>
 <Teleport to="body"><div class="modal-backdrop" @click.self="emit('close')"><UiDialog class="speech-dialog" :aria-label="tr('语音输入')">
  <div class="modal-head"><div><h2>{{ tr('语音输入') }}</h2><p class="footnote">{{ tr('{0} · 最长 {1} 秒', connection.name, limit) }}</p></div><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭语音输入')" @click="emit('close')"><X :size="20"/></UiButton></div>
  <div class="modal-body form-stack">
   <input ref="picker" class="screen-reader" type="file" accept="audio/*,.wav,.mp3,.m4a,.ogg,.webm" tabindex="-1" :aria-label="tr('选择音频文件')" @change="selected"/>
   <div v-if="phase==='idle'||phase==='permission'||phase==='recording'||phase==='converting'" class="speech-capture">
    <div class="speech-orb" :class="{'is-recording':phase==='recording'}"><Mic :size="28"/></div>
    <strong v-if="phase==='recording'" class="speech-timer" role="timer">{{Math.floor(elapsed/60).toString().padStart(2,'0')}}:{{Math.floor(elapsed%60).toString().padStart(2,'0')}}</strong>
    <strong v-else>{{phase==='permission'?tr('等待麦克风权限'):phase==='converting'?tr('正在本机处理音频…'):tr('把想法说出来')}}</strong>
    <p class="footnote">{{phase==='recording'?tr('录音仅在本机，停止后可试听。切换到后台会自动停止。'):tr('录音或选择音频，确认后才会发送识别。')}}</p>
    <div class="toolbar"><UiButton v-if="phase==='recording'" class="primary" @click="stop"><Square :size="16"/>{{ tr('停止录音') }}</UiButton><UiButton v-else-if="phase==='permission'" @click="reset">{{ tr('取消录音') }}</UiButton><template v-else-if="phase==='idle'"><UiButton class="primary" :disabled="!canRecord" @click="record"><Mic :size="17"/>{{ tr('开始录音') }}</UiButton><UiButton @click="picker?.click()"><Upload :size="17"/>{{ tr('选择音频') }}</UiButton></template></div>
    <p v-if="!canRecord" class="footnote">{{ tr('此浏览器暂不支持录音，可选择音频文件。录音需要 HTTPS 或本机页面。') }}</p>
   </div>
   <div v-if="url" class="speech-preview"><audio ref="player" :src="url" preload="metadata" @play="playing=true" @pause="playing=false" @ended="playing=false"/><UiButton class="icon-button" :aria-label="playing?tr('暂停试听'):tr('试听音频')" @click="play"><Pause v-if="playing" :size="19"/><Play v-else :size="19"/></UiButton><div class="speech-audio-info"><strong>{{name}}</strong><div class="speech-waveform" aria-hidden="true"><i v-for="(value,index) in waveform" :key="index" :style="{height:Math.max(8,value*100)+'%'}"/></div></div><span class="muted">{{durationText(seconds)}}</span></div>
   <p v-if="phase==='ready'" class="footnote">{{ tr('确认后音频将发送至管理员配置的 {0}。本次预占 {1} 秒，识别结束后可修改文字；不会自动发送聊天消息。', connection.name, Math.ceil(seconds)) }}</p>
   <div v-if="phase==='recognizing'" class="speech-status" role="status"><span class="speech-progress"/>{{ tr('正在识别，整段处理完成后显示文字。可关闭面板，稍后在最近结果中查看。') }}<UiButton @click="check()">{{ tr('查询结果') }}</UiButton></div>
   <template v-if="phase==='result'&&charge?.result_available"><UiField><template #label>{{ tr('识别文字 · 可编辑') }}</template><UiInput v-model="text" as="textarea" rows="7" maxlength="16000" :placeholder="tr('未识别到语音，可重新录制。')"/></UiField><p class="footnote">{{ tr('本次计入 {0} 秒。文字暂存 1 小时，最多保留最近 5 条；插入后清除暂存。', charge.charged_seconds) }}</p><p v-if="text.length>remaining" class="inline-error">{{ tr('文字超过当前输入框剩余的 {0} 字，请精简后插入。', remaining) }}</p></template>
   <p v-if="error" class="inline-error" role="alert">{{error}}</p>
   <details v-if="recent.length&&!locked" class="speech-recent"><summary>{{ tr('最近识别结果 · 仅本人可见') }}</summary><div v-for="row in recent" :key="row.id" class="speech-recent-row"><button type="button" class="speech-recent-open" @click="reset();check(row.id)"><span>{{row.state==='reserved'?tr('正在处理'):row.text?.trim().slice(0,60)||tr('未识别到语音')}}</span><small>{{dateText(row.created_at)}} · {{durationText(row.reserved_seconds)}}</small></button><UiButton v-if="row.state!=='reserved'" class="icon-button" :aria-label="tr('清除暂存文字')" @click="clear(row.id)"><X :size="16"/></UiButton></div></details>
   <p class="footnote">{{ tr('支持浏览器可解码的音频（如 WAV、MP3、M4A），文件不超过 8 MiB。服务端不保存音频；套餐识别时长可在会员用量中查看。') }}</p>
  </div>
  <div v-if="!locked&&phase!=='idle'" class="modal-foot"><UiButton @click="reset">{{ tr('重新选择') }}</UiButton><UiButton v-if="phase==='ready'" class="primary" @click="recognize">{{ tr('确认识别') }}</UiButton><UiButton v-if="phase==='result'&&charge?.result_available" class="primary" :disabled="!text.trim()||text.length>remaining||disabled" @click="insert">{{ tr('插入输入框') }}</UiButton></div>
 </UiDialog></div></Teleport>
</template>
