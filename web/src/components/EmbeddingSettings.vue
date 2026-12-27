<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ArrowRight, Cloud, Database, KeyRound, Pause, Play, Plus, RefreshCw, ScanSearch, ShieldCheck, X } from '@lucide/vue'
import { api, attempt, dateText, ui } from '../api'
import { useReadState } from '../readState'
import { embeddingPreset, embeddingProgress, embeddingProtocols, embeddingStates } from '../embedding'
import '../storage.css'

const { state: readState, run: readPage } = useReadState()
const data = ref<any>({ current: {}, profiles: [], migrations: [], cloud_enabled: true })
const busy = ref(false), editing = ref(false), rotating = ref<any>(null), confirmation = ref<any>(null)
const form = reactive<any>(embeddingPreset('openai')), target = ref(''), apiKey = ref(''), stale = ref(false)
const active = computed(() => data.value.migrations.find((job: any) => job.id === data.value.migration_id))
const targets = computed(() => [{ value: 'local', label: tr('本地 BGE-M3') }, ...data.value.profiles.filter((p: any) => p.tested_version === p.version).map((p: any) => ({ value: p.id, label: p.name }))])
const selected = computed(() => targets.value.find(p => p.value === target.value))
let timer: ReturnType<typeof setTimeout> | undefined, disposed = false, loading = false
const pending = new Map<string, string>()
async function mutation(path: string, body: any, method = 'POST') {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(path + method + JSON.stringify(body)))
  const fingerprint = Array.from(new Uint8Array(hash), x => x.toString(16).padStart(2, '0')).join('')
  const key = pending.get(fingerprint) || crypto.randomUUID(); pending.set(fingerprint, key)
  try { const result = await api('embedding/' + path, { method, body: JSON.stringify(body), headers: { 'Idempotency-Key': key } }); pending.delete(fingerprint); return result }
  catch (error: any) { if (error.status && error.status < 500) pending.delete(fingerprint); throw error }
}
async function load(quiet = false) {
  if (loading) return
  loading = true
  try {
    if (quiet) { data.value = await api('embedding'); stale.value = false }
    else await readPage(() => api('embedding'), result => { data.value = result })
  } catch { stale.value = true }
  finally { loading = false }
}
async function poll() {
  if (disposed) return
  if (active.value && !editing.value && !rotating.value && !confirmation.value) await load(true)
  if (!disposed) timer = setTimeout(poll, 3000)
}
function openCreate() { Object.assign(form, embeddingPreset('openai')); editing.value = true }
function preset(protocol: string) { const name = form.name; Object.assign(form, embeddingPreset(protocol)); form.name = name }
function closeEdit() { if (!busy.value) { editing.value = false; form.api_key = '' } }
async function save() {
  busy.value = true
  await attempt(async () => { await mutation('profiles', { ...form }); editing.value = false; form.api_key = ''; await load(); ui.message = tr('检索模型已保存。测试通过后，可选择它重建索引。') })
  busy.value = false
}
async function rotate() {
  busy.value = true
  await attempt(async () => { await mutation(`profiles/${rotating.value.id}/credentials`, { expected_version: rotating.value.version, api_key: apiKey.value }, 'PUT'); rotating.value = null; apiKey.value = ''; await load(); ui.message = tr('API Key 已更新，请重新测试连接后使用。') })
  busy.value = false
}
async function probe(profile: any) {
  busy.value = true
  await attempt(async () => { await mutation(`profiles/${profile.id}/test`, { expected_version: profile.version }); await load(); ui.message = tr('查询、文档及已启用的图片能力测试通过，返回维度符合配置。') })
  busy.value = false
}
async function decide(action: string, job: any) {
  if (['switch', 'cancel', 'resume'].includes(action)) { confirmation.value = { kind: action, job }; return }
  busy.value = true
  await attempt(async () => { await mutation(`migrations/${job.id}`, { action, expected_version: job.version, confirmed: true }); await load() })
  busy.value = false
}
async function confirm() {
  const chosen = confirmation.value
  if (!chosen) return
  busy.value = true
  await attempt(async () => {
    if (chosen.kind === 'start') await mutation('migrations', { target_id: chosen.target.value === 'local' ? null : chosen.target.value, expected_version: data.value.version, confirmed: true })
    else if (chosen.kind === 'enable') await mutation('enable-cloud', { expected_version: data.value.version, confirmed: true })
    else await mutation(`migrations/${chosen.job.id}`, { action: chosen.kind, expected_version: chosen.job.version, confirmed: true })
    confirmation.value = null; await load()
  })
  busy.value = false
}
onMounted(async () => { await load(); poll() })
onUnmounted(() => { disposed = true; clearTimeout(timer); form.api_key = ''; apiKey.value = '' })
</script>

<template>
  <UiLoadState :state="readState" @retry="load()">
    <section class="panel storage-settings" id="embedding-settings">
      <div class="panel-head"><div><h2><ScanSearch :size="19"/>{{ tr('检索模型') }}</h2><p class="footnote">{{ tr('为知识库选择文本或图文 embedding 模型。') }}</p></div><UiButton class="icon-button" :aria-label="tr('刷新检索模型')" :disabled="busy" @click="load()"><RefreshCw :size="17"/></UiButton></div>
      <div class="panel-body">
        <p v-if="stale" class="inline-error">{{ tr('状态更新失败，当前显示上次结果，请刷新后操作。') }}</p>
        <div class="storage-current"><span class="storage-icon"><Cloud v-if="data.current.profile_id" :size="24"/><Database v-else :size="24"/></span><div><small class="muted">{{ tr('当前检索模型') }}</small><h3>{{ !data.current.profile_id && data.current.name === '本地 BGE-M3' ? tr('本地 BGE-M3') : data.current.name }}</h3><p class="footnote">{{ tr('{0} · {1} 维 · {2}', data.current.model, data.current.dimensions, data.current.supports_images ? tr('文字与图片') : tr('文本')) }}</p></div><span class="badge">{{ active ? tr('重建中') : tr('使用中') }}</span></div>
        <p class="footnote">{{data.current.chunk_version==='kc-structure-2'?tr('当前按章节、段落和表格行切分正文。'):tr('当前沿用旧切分规则。选择同一模型重建并切换索引后，才会启用结构化切分。')}}</p>
        <div v-if="!data.cloud_enabled" class="storage-migration"><h3>{{ tr('云端访问已暂停') }}</h3><p>{{ tr('从备份恢复后，需要确认才能继续向云端模型发送资料和查询。') }}</p><UiButton :disabled="busy" @click="confirmation = { kind: 'enable' }">{{ tr('启用云端检索') }}</UiButton></div>
        <div v-if="active" class="storage-migration" aria-live="polite"><div class="storage-section-heading"><h3>{{ embeddingStates[active.state] }}</h3><span>{{ embeddingProgress(active) }}%</span></div><div class="storage-route"><span>{{ active.source.name }}</span><ArrowRight :size="16"/><strong>{{ active.destination.name }}</strong></div><progress :value="embeddingProgress(active)" max="100" :aria-label="tr('索引重建进度')"/><p class="footnote">{{ tr('已完成 {0} / {1} 份资料', active.completed, active.total) }}<span v-if="active.failed"> {{ tr('· {0} 份失败', active.failed) }}</span></p><p v-if="active.state === 'ready'">{{ tr('新索引已完成。确认切换时会再次核对原件与向量，旧索引将保留。') }}</p><p v-else>{{ tr('原来的检索仍可使用。资料上传、编辑、删除和扫描暂时暂停，请同时暂停从 NAS 或云控制台修改原件。') }}</p><p v-if="active.state === 'failed'" class="inline-error">{{ tr('请检查连接、模型配额或资料状态后重试，也可取消此次迁移恢复写入。') }}</p><details v-if="active.failures.length"><summary>{{ tr('查看失败原因') }}</summary><p class="footnote" v-for="failure in active.failures" :key="failure.document_id">{{ failure.document_id }} · {{ failure.code }}</p></details><div class="storage-actions"><UiButton v-if="active.state === 'ready'" class="primary" :disabled="busy" @click="decide('switch', active)">{{ tr('确认切换') }}</UiButton><UiButton v-else-if="['paused','failed'].includes(active.state)" :disabled="busy" @click="decide('resume', active)"><Play :size="16"/>{{ active.state === 'failed' ? tr('重试未完成资料') : tr('继续重建') }}</UiButton><UiButton v-else :disabled="busy" @click="decide('pause', active)"><Pause :size="16"/>{{ tr('暂停') }}</UiButton><UiButton :disabled="busy" @click="decide('cancel', active)">{{ tr('取消重建') }}</UiButton><small class="muted">{{ dateText(active.updated_at) }}</small></div></div>
        <div class="storage-section-heading"><h3>{{ tr('云端模型配置') }}</h3><UiButton :disabled="busy" @click="openCreate"><Plus :size="16"/>{{ tr('添加模型') }}</UiButton></div>
        <div v-if="!data.profiles.length" class="storage-empty"><ScanSearch :size="27"/><p>{{ tr('连接文本或图文检索模型') }}</p><small>{{ tr('与智能助手的聊天模型分别配置，普通用户无需填写 API Key。') }}</small></div>
        <div v-else class="storage-connections"><article class="storage-connection" v-for="profile in data.profiles" :key="profile.id"><div class="storage-section-heading"><h3>{{ profile.name }}</h3><span class="badge">{{ profile.supports_images ? tr('图文') : tr('文本') }}</span></div><p class="storage-location">{{ tr('{0} · {1} 维', profile.model, profile.dimensions) }}</p><p class="footnote">{{ profile.tested_version === profile.version ? tr('测试通过') : tr('需要测试') }}<span v-if="profile.tested_at"> · {{ dateText(profile.tested_at) }}</span></p><details><summary class="footnote">{{ tr('连接详情') }}</summary><p class="storage-location">{{ profile.endpoint }}</p><p class="footnote">{{ profile.protocol }} · {{ profile.allow_private ? tr('允许内网地址') : tr('仅公网 HTTPS') }}</p></details><div class="storage-actions"><UiButton :disabled="busy" @click="probe(profile)"><ShieldCheck :size="15"/>{{ tr('测试连接') }}</UiButton><UiButton :disabled="busy" @click="rotating = profile; apiKey = ''"><KeyRound :size="15"/>{{ tr('更新密钥') }}</UiButton></div></article></div>
        <div v-if="!active" class="storage-start"><div><h3>{{ tr('迁移或重新索引') }}</h3><p class="footnote">{{ tr('选择目标模型，重建全部有效资料。可用同一模型重建，也可返回本地模型。') }}</p></div><div class="storage-start-controls"><UiSelect v-model="target" :options="[{ value: '', label: tr('选择已测试的目标模型') }, ...targets]" :aria-label="tr('目标检索模型')"/><UiButton class="primary" :disabled="busy || !selected || (!data.cloud_enabled && target !== 'local')" @click="confirmation = { kind: 'start', target: selected }">{{ tr('重建索引') }}</UiButton></div></div>
        <p class="storage-boundary"><ShieldCheck :size="16"/>{{ tr('配置不会立即切换。仅管理员确认迁移后，才会向目标模型发送知识库内容。') }}</p>
        <details v-if="data.migrations.length" class="storage-history"><summary>{{ tr('索引迁移记录') }}</summary><div class="storage-history-row" v-for="job in data.migrations" :key="job.id"><div><strong>{{ job.source.name }} → {{ job.destination.name }}</strong><small>{{ tr('{0} · {1}/{2} 份资料', dateText(job.created_at), job.completed, job.total) }}</small></div><span>{{ embeddingStates[job.state] }}</span></div></details>
      </div>
    </section>
  </UiLoadState>
  <div v-if="editing" class="modal-backdrop" @click.self="closeEdit"><UiDialog as="form" :aria-label="tr('添加检索模型')" @submit.prevent="save"><div class="modal-head"><h2>{{ tr('添加检索模型') }}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭检索模型配置')" :disabled="busy" @click="closeEdit"><X :size="20"/></UiButton></div><div class="modal-body form-grid"><UiField><template #label>{{ tr('配置名称') }}</template><UiInput v-model="form.name" required maxlength="100" :placeholder="tr('例如：图文知识检索')"/></UiField><UiField><template #label>{{ tr('协议') }}</template><UiSelect v-model="form.protocol" :options="embeddingProtocols" @change="preset(String($event))"/></UiField><UiField class="span-2"><template #label>{{ tr('Embedding 接口完整地址') }}</template><UiInput v-model="form.endpoint" type="url" required/><small class="footnote">{{ tr('包含接口路径，例如 /v1/embeddings。请按供应商和区域填写。') }}</small></UiField><UiField><template #label>{{ tr('模型名称') }}</template><UiInput v-model="form.model" required maxlength="150"/><small class="footnote">{{ tr('优先使用固定版本名称，避免供应商更新别名导致向量空间变化。') }}</small></UiField><UiField><template #label>{{ tr('向量维度') }}</template><UiInput v-model.number="form.dimensions" type="number" min="32" max="8192" required/></UiField><div class="span-2 form-stack"><UiCheckbox v-model="form.send_dimensions">{{ tr('向接口发送维度参数（需模型支持）') }}</UiCheckbox><UiCheckbox v-if="form.protocol !== 'openai'" v-model="form.supports_images">{{ tr('启用图片输入') }}</UiCheckbox></div><template v-if="form.protocol !== 'openai'"><UiField><template #label>{{ form.protocol === 'jina' ? tr('查询 task（可选）') : tr('查询 instruct（可选）') }}</template><UiInput v-model="form.query_task" maxlength="300"/></UiField><UiField><template #label>{{ form.protocol === 'jina' ? tr('文档 task（可选）') : tr('文档 instruct（可选）') }}</template><UiInput v-model="form.document_task" maxlength="300"/></UiField></template><UiField class="span-2"><template #label>API Key</template><UiInput v-model="form.api_key" type="password" autocomplete="new-password" required/></UiField><UiCheckbox class="span-2" v-model="form.allow_private">{{ tr('允许内网模型服务（内网可使用 HTTP）') }}</UiCheckbox><p class="footnote span-2">{{ tr('密钥加密保存且不返回浏览器。测试仅发送合成文字与已启用的合成图片。模型参数保存后固定；更换模型或维度请新建配置并重建索引。') }}</p><p v-if="form.supports_images" class="footnote span-2">{{ tr('图片原件、文章内嵌图片及 PDF 页面参与视觉索引，文本仍可搜索。每份资料最多 100 张图片或 PDF 页面；不支持音视频和外链图片，Office 文件保留文本索引。') }}</p></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="closeEdit">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy">{{ busy ? tr('正在保存…') : tr('保存配置') }}</UiButton></div></UiDialog></div>
  <div v-if="rotating" class="modal-backdrop"><UiDialog as="form" :aria-label="tr('更新检索模型密钥')" @submit.prevent="rotate"><div class="modal-head"><h2>{{ tr('更新 API Key') }}</h2></div><div class="modal-body form-stack"><p>{{ tr('{0} · 更新后需要重新测试连接。', rotating.name) }}</p><UiField><template #label>{{ tr('新的 API Key') }}</template><UiInput v-model="apiKey" type="password" autocomplete="new-password" required/></UiField></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="rotating = null; apiKey = ''">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy">{{ tr('保存密钥') }}</UiButton></div></UiDialog></div>
  <div v-if="confirmation" class="modal-backdrop"><UiDialog :aria-label="tr('确认索引操作')"><div class="modal-head"><h2>{{ confirmation.kind === 'start' ? tr('重建知识库索引') : confirmation.kind === 'switch' ? tr('切换检索模型') : confirmation.kind === 'cancel' ? tr('取消索引重建') : confirmation.kind === 'enable' ? tr('启用云端访问') : tr('继续索引重建') }}</h2></div><div class="modal-body form-stack"><template v-if="confirmation.kind === 'start'"><p>{{ tr('使用') }} <strong>{{ confirmation.target.label }}</strong> {{ tr('为所有用户的有效资料重新建立索引。') }}</p><p v-if="confirmation.target.value !== 'local'">{{ tr('知识库文本，以及启用图文模型时的图片，将发送到所配置的云端服务，可能产生费用。请确认供应商的数据处理政策与账户额度。') }}</p><p>{{ tr('资料写入和扫描将暂停，原有检索继续可用。完成后需要再次确认切换；原件和旧索引保留。') }}</p></template><template v-else-if="confirmation.kind === 'switch'"><p>{{ tr('核对所有资料与新索引后，查询模型和文档版本将一起切换。') }}</p><p>{{ tr('旧索引保留。之后需要返回旧模型时，请选择它重新索引，以包含新增内容。') }}</p></template><template v-else-if="confirmation.kind === 'cancel'"><p>{{ tr('继续使用原有模型与索引，恢复资料写入。已经生成的新索引保留，不自动删除。') }}</p></template><template v-else-if="confirmation.kind === 'enable'"><p>{{ tr('允许继续向管理员配置的云端模型发送查询和资料。原模型的 API Key 仍需重新测试后才能使用。') }}</p></template><template v-else><p>{{ tr('继续处理未完成的资料。中断或失败的文档可能重新发送至模型服务并产生费用，已经完成的文档会保留。') }}</p></template></div><div class="modal-foot"><UiButton :disabled="busy" autofocus @click="confirmation = null">{{ tr('返回') }}</UiButton><UiButton class="primary" :disabled="busy" @click="confirm">{{ busy ? tr('正在处理…') : tr('确认继续') }}</UiButton></div></UiDialog></div>
</template>
