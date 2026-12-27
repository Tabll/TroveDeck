<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ArrowRight, Check, Cloud, Database, FolderSync, HardDrive, Pause, Play, Plus, RefreshCw, Settings2, ShieldCheck, X } from '@lucide/vue'
import { api, attempt, dateText, ui } from '../api'
import { migrationActive, migrationLabels, migrationProgress, storageBytes, type Migration } from '../storage'
import { useReadState } from '../readState'
import '../storage.css'
import BackupSettings from './BackupSettings.vue'
import { backupActive } from '../storage'

const emit = defineEmits<{ changed: [] }>()
const { state: readState, run: readPage } = useReadState()
const data = ref<any>({ current: {}, connections: [], migrations: [] })
const busy = ref(false), editing = ref(false), editId = ref<string | null>(null)
const stale = ref(false)
const confirmation = ref<{ kind: string; job?: Migration; target?: any } | null>(null)
const targetId = ref('')
const form = reactive<any>({})
const active = computed<Migration | undefined>(() => data.value.migrations.find(migrationActive))
const currentName = computed(() => connectionName(data.value.current.connection_id))
const targets = computed(() => [
  ...(data.value.current.connection_id ? [{ value: 'filesystem', label: tr('原有 NAS / 服务器目录') }] : []),
  ...data.value.connections.filter((item: any) => item.id !== data.value.current.connection_id && item.tested_version === item.version).map((item: any) => ({ value: item.id, label: item.name })),
])
watch(targets, options => { if (!options.some(item => item.value === targetId.value)) targetId.value = '' })
let timer: ReturnType<typeof setTimeout> | undefined, disposed = false, loading = false
const pending = new Map<string, string>()
function connectionName(id: string | null) { return id ? data.value.connections.find((item: any) => item.id === id)?.name || tr('对象存储') : tr('NAS / 服务器目录') }
async function mutation(path: string, body: any, method = 'POST') {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(path + method + JSON.stringify(body)))
  const fingerprint = Array.from(new Uint8Array(hash), x => x.toString(16).padStart(2, '0')).join('')
  const key = pending.get(fingerprint) || crypto.randomUUID(); pending.set(fingerprint, key)
  try { const result = await api('storage/' + path, { method, body: JSON.stringify(body), headers: { 'Idempotency-Key': key } }); pending.delete(fingerprint); return result }
  catch (error: any) { if (error.status && error.status < 500) pending.delete(fingerprint); throw error }
}
async function load(quiet = false) {
  if (loading) return
  loading = true
  try {
    if (quiet) {
      const previousVersion = data.value.current.version
      const previousBackup = data.value.backup?.jobs[0]?.state
      data.value = await api('storage'); stale.value = false
      if (data.value.current.version !== previousVersion || data.value.backup?.jobs[0]?.state !== previousBackup) emit('changed')
    }
    else await readPage(() => api('storage'), result => { data.value = result })
  } catch { if (quiet) stale.value = true }
  finally { loading = false }
}
let lastIdleRefresh = Date.now()
async function poll() {
  if (disposed) return
  const activeJob = active.value || data.value.backup?.jobs.some(backupActive)
  if ((activeJob || Date.now() - lastIdleRefresh >= 60000) && !editing.value && !confirmation.value && !busy.value) {
    await load(true)
    lastIdleRefresh = Date.now()
  }
  if (!disposed) timer = setTimeout(poll, 3000)
}
function edit(item?: any) {
  editId.value = item?.id || null
  Object.assign(form, { name: '', provider: 's3', endpoint: '', region: 'us-east-1', bucket: '', prefix: 'trovedeck', path_style: true, allow_private: false,
    ...item, access_key: '', secret_key: '', session_token: '', replace_credentials: !item })
  editing.value = true; ui.error = ''
}
function closeEdit() { if (busy.value) return; editing.value = false; form.access_key = form.secret_key = form.session_token = '' }
async function save() {
  busy.value = true
  await attempt(async () => {
    const body: any = Object.fromEntries(['name', 'provider', 'endpoint', 'region', 'bucket', 'prefix', 'path_style', 'allow_private'].map(key => [key, form[key]]))
    if (editId.value) body.expected_version = form.version
    if (form.replace_credentials) Object.assign(body, { access_key: form.access_key, secret_key: form.secret_key, session_token: form.session_token })
    await mutation('connections' + (editId.value ? '/' + editId.value : ''), body, editId.value ? 'PUT' : 'POST')
    editing.value = false; form.access_key = form.secret_key = form.session_token = ''
    await load(); ui.message = tr('连接已保存，请先测试，再选择用于原件或加密备份。')
  })
  busy.value = false
}
async function probe(item: any) {
  busy.value = true
  await attempt(async () => { await mutation('connections/' + item.id + '/test', { expected_version: item.version }); await load(); ui.message = tr('连接测试通过：写入、分片上传、读取、列举、删除及摘要校验均已完成。') })
  busy.value = false
}
function requestStart() {
  if (!targets.value.some(item => item.value === targetId.value)) return
  confirmation.value = { kind: 'start', target: { id: targetId.value === 'filesystem' ? null : targetId.value, name: connectionName(targetId.value === 'filesystem' ? null : targetId.value) } }
}
async function decide(kind: string, job: Migration) {
  if (kind === 'switch' || kind === 'cancel') { confirmation.value = { kind, job }; return }
  busy.value = true
  await attempt(async () => { await mutation('migrations/' + job.id, { action: kind, expected_version: job.version, confirmed: true }); await load() })
  busy.value = false
}
async function confirm() {
  const chosen = confirmation.value
  if (!chosen) return
  busy.value = true
  await attempt(async () => {
    if (chosen.kind === 'start') await mutation('migrations', { target_id: chosen.target.id, expected_version: data.value.current.version, confirmed: true })
    else await mutation('migrations/' + chosen.job!.id, { action: chosen.kind, expected_version: chosen.job!.version, confirmed: true })
    confirmation.value = null; await load(); emit('changed')
  })
  busy.value = false
}
onMounted(async () => { await load(); poll() })
onUnmounted(() => { disposed = true; clearTimeout(timer); form.access_key = form.secret_key = form.session_token = '' })
</script>

<template>
  <UiLoadState :state="readState" :loading-text="tr('正在读取存储配置…')" @retry="load()">
    <section id="storage-config" class="panel storage-settings">
      <div class="panel-head"><div><h2><HardDrive :size="18" aria-hidden="true"/>{{ tr('存储空间') }}</h2><p class="footnote">{{ tr('分别管理原件与加密备份，保留可核对的副本。') }}</p></div><UiButton class="icon-button" :aria-label="tr('刷新存储配置')" :disabled="busy" @click="load()"><RefreshCw :size="17"/></UiButton></div>
      <div class="panel-body">
        <p v-if="stale" class="inline-error" role="status">{{ tr('暂时无法刷新迁移进度，下面保留上次读取的状态。连接恢复后会自动更新。') }}</p>
        <div class="storage-current"><span class="storage-icon"><Cloud v-if="data.current.connection_id" :size="24"/><HardDrive v-else :size="24"/></span><div><small class="muted">{{ tr('当前原件存储') }}</small><h3>{{ currentName }}</h3><p class="footnote">{{ tr('文章、图片与历史版本使用同一个存储位置。') }}</p></div><span class="badge">{{ active ? tr('迁移中 · 写入暂停') : tr('使用中') }}</span></div>
        <div v-if="active" class="storage-migration" aria-live="polite">
          <div class="storage-section-heading"><h3><FolderSync :size="18"/>{{ migrationLabels[active.state] }}</h3><span class="muted">{{ migrationProgress(active) }}%</span></div>
          <div class="storage-route"><span>{{ connectionName(active.source.connection_id) }}</span><ArrowRight :size="16"/><strong>{{ connectionName(active.destination.connection_id) }}</strong></div>
          <progress :value="migrationProgress(active)" max="100" :aria-label="tr('原件迁移进度')"/>
          <p class="footnote">{{ tr('{0} 个文件 · {1} · 已复制 {2} · 已校验 {3}', active.total_files, storageBytes(active.total_bytes), active.copied_files, active.verified_files) }}</p>
          <p v-if="active.state === 'ready'">{{ tr('副本已校验完成。确认切换后将再次复核，并启用新存储。') }}</p>
          <p v-else-if="active.state === 'failed'" class="inline-error">{{ tr('迁移已停止，当前原件仍保留。请检查连接或源文件后继续；源内容已变化时请取消并重新迁移。') }}<small>{{ tr('错误：{0}', active.error_code) }}</small></p>
          <p v-else class="footnote">{{ tr('原件上传、编辑与删除暂时暂停，已有索引仍可检索。请同时暂停从 NAS 或云控制台直接修改这些文件。') }}</p>
          <div class="storage-actions"><UiButton v-if="active.state === 'ready'" class="primary" :disabled="busy" @click="decide('switch', active)"><Check :size="16"/>{{ tr('确认切换') }}</UiButton><UiButton v-else-if="['paused','failed'].includes(active.state)" :disabled="busy" @click="decide('resume', active)"><Play :size="16"/>{{ tr('继续迁移') }}</UiButton><UiButton v-else :disabled="busy" @click="decide('pause', active)"><Pause :size="16"/>{{ tr('暂停') }}</UiButton><UiButton :disabled="busy" @click="decide('cancel', active)">{{ tr('取消迁移') }}</UiButton><small class="muted">{{ dateText(active.updated_at) }}</small></div>
        </div>
        <BackupSettings v-if="data.backup" :data="data.backup" :connections="data.connections" :disabled="busy" :mutate="mutation" :refresh="load" @changed="emit('changed')"/>
        <div class="storage-section-heading"><h3>{{ tr('对象存储连接') }}</h3><UiButton :disabled="busy" @click="edit()"><Plus :size="16"/>{{ tr('添加连接') }}</UiButton></div>
        <div v-if="!data.connections.length" class="storage-empty"><Cloud :size="27"/><p>{{ tr('连接阿里云 OSS 或 S3 兼容存储') }}</p><small>{{ tr('连接可供原件和备份分别选择。保存并测试后，再选择用途。') }}</small></div>
        <div v-else class="storage-connections"><article v-for="item in data.connections" :key="item.id" class="storage-connection"><div class="storage-section-heading"><h3>{{ item.name }}</h3><span class="badge">{{ item.provider === 'oss' ? tr('阿里云 OSS') : tr('S3 兼容') }}</span></div><p class="storage-location">{{ item.bucket }} / {{ item.prefix }}</p><p class="footnote" v-if="item.id === data.current.connection_id || item.id === data.backup?.current.connection_id">{{ tr('用于：{0}', [item.id === data.current.connection_id ? tr('原件') : '', item.id === data.backup?.current.connection_id ? tr('加密备份') : ''].filter(Boolean).join('、')) }}</p><small class="muted">{{ item.region }} · {{ item.tested_version === item.version ? tr('连接测试通过') : tr('等待测试当前配置') }}</small><div class="storage-actions"><UiButton :disabled="busy" @click="probe(item)"><ShieldCheck :size="15"/>{{ tr('测试连接') }}</UiButton><UiButton :disabled="busy" @click="edit(item)"><Settings2 :size="15"/>{{ tr('配置') }}</UiButton></div></article></div>
        <div v-if="!active" class="storage-start"><div><h3>{{ tr('迁移原件') }}</h3><p class="footnote">{{ tr('复制、校验，再确认切换。源数据会保留，不会自动清理。') }}</p></div><div v-if="targets.length" class="storage-start-controls"><UiSelect v-model="targetId" :options="[{ value: '', label: tr('选择已测试的目标') }, ...targets]" :aria-label="tr('迁移目标')"/><UiButton class="primary" :disabled="busy || !targetId" @click="requestStart"><FolderSync :size="16"/>{{ tr('开始迁移') }}</UiButton></div><p v-else class="footnote">{{ tr('添加并测试另一个连接后，即可迁移。') }}</p></div>
        <p class="storage-boundary"><Database :size="16"/>{{ tr('数据库和检索索引保留在服务器。原件与备份可使用不同存储位置。') }}</p>
        <details v-if="data.migrations.length" class="storage-history"><summary>{{ tr('迁移记录') }}</summary><div v-for="job in data.migrations" :key="job.id" class="storage-history-row"><div><strong>{{ connectionName(job.source.connection_id) }} → {{ connectionName(job.destination.connection_id) }}</strong><small>{{ tr('{0} · {1} 个文件', dateText(job.created_at), job.total_files) }}</small></div><span>{{ migrationLabels[job.state] }}</span></div></details>
      </div>
    </section>
  </UiLoadState>

  <div v-if="editing" class="modal-backdrop" @click.self="closeEdit">
    <UiDialog as="form" :aria-label="tr('对象存储配置')" @submit.prevent="save">
      <div class="modal-head"><h2>{{ editId ? tr('编辑存储连接') : tr('连接对象存储') }}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭配置')" :disabled="busy" @click="closeEdit"><X :size="20"/></UiButton></div>
      <div class="modal-body form-grid">
        <UiField><template #label>{{ tr('连接名称') }}</template><UiInput v-model="form.name" required maxlength="100" :placeholder="tr('例如：知识库云存储')"/></UiField>
        <UiField><template #label>{{ tr('服务协议') }}</template><UiSelect v-model="form.provider" :options="[{ value: 's3', label: tr('S3 兼容（AWS、MinIO 等）') }, { value: 'oss', label: tr('阿里云 OSS') }]"/></UiField>
        <UiField class="span-2"><template #label>Endpoint</template><UiInput v-model="form.endpoint" required type="url" :placeholder="form.provider === 'oss' ? 'https://oss-cn-hangzhou.aliyuncs.com' : 'https://s3.us-east-1.amazonaws.com'"/><small class="footnote">{{ tr('填写区域服务地址，不含 Bucket、文件路径或签名参数。') }}</small></UiField>
        <UiField><template #label>Bucket</template><UiInput v-model="form.bucket" required autocomplete="off" placeholder="trovedeck-private"/></UiField>
        <UiField><template #label>Region</template><UiInput v-model="form.region" required placeholder="cn-hangzhou / us-east-1"/></UiField>
        <UiField class="span-2"><template #label>{{ tr('专用目录前缀') }}</template><UiInput v-model="form.prefix" required maxlength="120" placeholder="trovedeck"/><small class="footnote">{{ tr('使用私有 Bucket 与项目专用前缀，每次迁移保存到独立目录。') }}</small></UiField>
        <div class="span-2 form-stack"><UiCheckbox v-if="form.provider === 's3'" v-model="form.path_style">{{ tr('使用 Path Style 地址（MinIO 常用）') }}</UiCheckbox><UiCheckbox v-model="form.allow_private">{{ tr('允许连接内网地址（仅内网可使用 HTTP）') }}</UiCheckbox><UiCheckbox v-if="editId" v-model="form.replace_credentials">{{ tr('更新访问凭据') }}</UiCheckbox></div>
        <template v-if="form.replace_credentials"><UiField><template #label>Access Key ID</template><UiInput v-model="form.access_key" required autocomplete="off" spellcheck="false"/></UiField><UiField><template #label>Secret Access Key</template><UiInput v-model="form.secret_key" required type="password" autocomplete="new-password"/></UiField><UiField class="span-2"><template #label>{{ tr('Session Token（可选，临时凭据使用）') }}</template><UiInput v-model="form.session_token" type="password" autocomplete="new-password"/></UiField></template>
        <p class="footnote span-2">{{ tr('凭据加密保存在服务器，不返回浏览器。请授予专用前缀内的读取、写入、列举、删除和分片上传/中止权限。测试仅清理它自己创建的随机测试文件。') }}</p>
      </div>
      <div class="modal-foot"><UiButton type="button" :disabled="busy" @click="closeEdit">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy">{{ busy ? tr('正在保存…') : tr('保存连接') }}</UiButton></div>
    </UiDialog>
  </div>
  <div v-if="confirmation" class="modal-backdrop" @click.self="!busy && (confirmation = null)">
    <UiDialog :aria-label="tr('确认存储迁移操作')"><div class="modal-head"><h2>{{ confirmation.kind === 'start' ? tr('开始迁移原件') : confirmation.kind === 'switch' ? tr('切换原件存储') : tr('取消此次迁移') }}</h2></div><div class="modal-body"><template v-if="confirmation.kind === 'start'"><p>{{ tr('将原件、文章图片与历史版本复制到') }} <strong>{{ confirmation.target.name }}</strong>。</p><p>{{ tr('迁移期间原件写入暂停。请先暂停 NAS 或云控制台中的外部修改；完成后还需要在这里确认切换。') }}</p></template><template v-else-if="confirmation.kind === 'switch'"><p>{{ tr('切换到') }} <strong>{{ connectionName(confirmation.job!.destination.connection_id) }}</strong>{{ tr('，今后的读取和写入将使用新存储。') }}</p><p>{{ tr('系统会再次复核副本。旧存储保留当时的内容；需要返回时，请重新迁移新增内容。') }}</p></template><template v-else><p>{{ tr('取消后继续使用原来的存储，并恢复原件写入。') }}</p><p>{{ tr('已经复制到目标的内容会保留，不会在取消时删除。') }}</p></template></div><div class="modal-foot"><UiButton :disabled="busy" autofocus @click="confirmation = null">{{ tr('返回') }}</UiButton><UiButton class="primary" :disabled="busy" @click="confirm">{{ busy ? tr('正在处理…') : confirmation.kind === 'start' ? tr('确认开始迁移') : confirmation.kind === 'switch' ? tr('确认切换') : tr('确认取消迁移') }}</UiButton></div></UiDialog>
  </div>
</template>
