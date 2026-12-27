<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref } from 'vue'
import { Archive, FolderSync, Settings2, ShieldCheck } from '@lucide/vue'
import { attempt, dateText, ui } from '../api'
import BackupHealth from './BackupHealth.vue'
import { backupLabels, backupKind, backupActive, storageBytes } from '../storage'

const props = defineProps<{ data: any; connections: any[]; disabled: boolean; mutate: (path: string, body: any, method?: string) => Promise<any>; refresh: () => Promise<void> }>()
const emit = defineEmits<{ changed: [] }>()
const busy = ref(false), choosing = ref(false), target = ref('')
const confirmation = ref<{ kind: string; version: number; target?: string } | null>(null)
const current = computed(() => props.data.current)
const active = computed(() => props.data.jobs.find(backupActive))
const latest = computed(() => props.data.jobs[0])
const locked = computed(() => busy.value || props.disabled)
const name = (item: any) => item.mode === 'object' ? item.name || props.connections.find(c => c.id === item.connection_id)?.name || tr('对象存储') : item.mode === 'nas' ? tr('NAS 备份共享') : tr('仅服务器本地')
const options = computed(() => [
  { value: 'local', label: tr('仅服务器本地'), disabled: false },
  { value: 'nas', label: tr('NAS 备份共享'), disabled: !props.data.nas_available },
  ...props.connections.map(c => ({ value: c.id, label: c.name + (c.backup_tested_version === c.version ? '' : tr(' · 待测试')), disabled: c.backup_tested_version !== c.version })),
])
const targetValue = computed(() => current.value.mode === 'object' ? current.value.connection_id : current.value.mode)
const selected = computed(() => options.value.find(item => item.value === target.value))
function choose() { target.value = targetValue.value; choosing.value = true }
function request(kind: string) { confirmation.value = { kind, version: current.value.version, target: kind === 'configure' ? target.value : undefined } }
async function confirm() {
  const decision = confirmation.value
  if (!decision) return
  busy.value = true
  await attempt(async () => {
    if (decision.kind === 'configure') {
      const mode = ['local', 'nas'].includes(decision.target!) ? decision.target : 'object'
      await props.mutate('backup', { mode, connection_id: mode === 'object' ? decision.target : null, expected_version: decision.version, confirmed: true }, 'PUT')
      choosing.value = false; ui.message = tr('备份位置已更新，旧位置的副本仍保留。')
    } else {
      await props.mutate('backup/jobs', { kind: decision.kind, expected_version: decision.version, confirmed: true })
      ui.message = tr('备份任务已排队，宿主作业通常会在一分钟内开始处理。')
    }
    confirmation.value = null; await props.refresh(); emit('changed')
  })
  busy.value = false
}
async function cancel(job: any) {
  busy.value = true
  await attempt(async () => { await props.mutate(`backup/jobs/${job.id}/cancel`, { expected_version: job.version }); await props.refresh(); ui.message = tr('排队任务已取消。') })
  busy.value = false
}
</script>

<template>
  <section class="backup-settings" :aria-label="tr('加密备份存储')">
    <div class="storage-current">
      <span class="storage-icon"><ShieldCheck :size="24"/></span>
      <div><small class="muted">{{ tr('加密备份位置') }}</small><h3>{{ name(current) }}</h3><p class="footnote">{{ tr('与原件独立配置，服务器始终保留近期加密检查点。') }}</p></div>
      <UiButton class="backup-configure" :disabled="locked || !!active" @click="choose"><Settings2 :size="15"/>{{ tr('更改位置') }}</UiButton>
    </div>
    <div v-if="choosing" class="backup-picker">
      <UiField><template #label>{{ tr('备份保存到') }}</template><UiSelect v-model="target" :options="options" :disabled="locked"/></UiField>
      <p class="footnote">{{ tr('可与原件共用一个连接，也可选择不同的 Bucket。对象存储使用独立备份目录，需先测试连接。') }}</p>
      <div class="storage-actions"><UiButton class="primary" :disabled="locked || !selected || selected.disabled || target === targetValue" @click="request('configure')">{{ tr('保存备份位置') }}</UiButton><UiButton :disabled="locked" @click="choosing = false">{{ tr('取消') }}</UiButton></div>
    </div>
    <div class="storage-actions backup-actions">
      <UiButton :disabled="locked || !!active" @click="request('full')"><Archive :size="16"/>{{ tr('立即完整备份') }}</UiButton>
      <UiButton :disabled="locked || !!active || current.mode === 'local'" @click="request('sync')"><FolderSync :size="16"/>{{ tr('同步现有副本') }}</UiButton>
      <small class="muted">{{ tr('每小时数据库备份 · 每日完整备份') }}</small>
    </div>
    <BackupHealth v-if="data.health" :health="data.health" :mode="current.mode"/>
    <div v-if="latest" class="backup-result" :class="{ 'has-error': ['failed', 'interrupted'].includes(latest.state) }" aria-live="polite">
      <div class="storage-section-heading"><h3>{{ backupKind(latest.kind) }} · {{ backupLabels[latest.state] }}</h3><UiButton v-if="latest.state === 'queued'" :disabled="locked" @click="cancel(latest)">{{ tr('取消排队') }}</UiButton></div>
      <p class="footnote">{{ name(latest.destination) }} · {{ dateText(latest.finished_at || latest.started_at || latest.created_at) }}</p>
      <p v-if="latest.state === 'queued'" class="footnote">{{ tr('等待宿主作业领取。若长时间未开始，请检查服务器的备份定时器。') }}</p>
      <p v-else-if="latest.state === 'running'" class="footnote">{{ tr('正在处理。完整备份期间页面可能短暂断开，服务恢复后将继续显示结果。') }}</p>
      <p v-else-if="latest.state === 'success'" class="footnote">{{ latest.result.copy?.status === 'local_only' ? tr('加密检查点已保存在服务器。') : tr('副本已读回校验：新增 {0}，已有 {1}。', latest.result.copy?.copied || 0, latest.result.copy?.verified || 0) }}<span v-if="latest.result.bytes"> · {{ storageBytes(latest.result.bytes) }}</span></p>
      <p v-else-if="['failed', 'interrupted'].includes(latest.state)" class="inline-error">{{ tr('任务未确认完成，已停止操作。请检查连接与服务器后手动重试；本机已完成的检查点会保留。') }}<small>{{ latest.error_code }}</small></p>
      <p v-if="latest.result.retained_unverified" class="footnote">{{ tr('另有 {0} 个旧包尚未同步，已额外保留在服务器。请同步现有副本，完成后下次备份会恢复正常保留数量。', latest.result.retained_unverified) }}</p>
    </div>
    <details v-if="data.jobs.length > 1" class="storage-history"><summary>{{ tr('备份任务记录') }}</summary><div v-for="job in data.jobs.slice(1)" :key="job.id" class="storage-history-row"><div><strong>{{ backupKind(job.kind) }} · {{ name(job.destination) }}</strong><small>{{ dateText(job.created_at) }}</small><small v-if="job.error_code">{{ job.error_code }}</small></div><span>{{ backupLabels[job.state] }}</span></div></details>
  </section>
  <div v-if="confirmation" class="modal-backdrop" @click.self="!busy && (confirmation = null)">
    <UiDialog :aria-label="tr('确认备份操作')"><div class="modal-head"><h2>{{ confirmation.kind === 'configure' ? tr('更改备份位置') : confirmation.kind === 'full' ? tr('立即创建完整备份') : tr('同步现有加密副本') }}</h2></div>
      <div class="modal-body">
        <template v-if="confirmation.kind === 'configure'"><p>{{ tr('后续加密备份将保存到') }} <strong>{{ options.find(o => o.value === confirmation!.target)?.label }}</strong>。</p><p>{{ tr('服务器近期副本和旧位置的文件会保留。需要复制已有备份时，请保存后点击“同步现有副本”。原件位置不受影响。') }}</p><p v-if="confirmation.target === 'local'">{{ tr('此选项只保留服务器副本，服务器损坏时需要另行保管的副本才能恢复。') }}</p></template>
        <template v-else-if="confirmation.kind === 'full'"><p>{{ tr('创建数据库、全部原件与检索索引的一致检查点，加密后保存到') }} <strong>{{ name(current) }}</strong>。</p><p>{{ tr('主服务、Worker 与索引会短暂停止，期间页面可能断开；备份完成后会恢复。上传副本时服务正常运行。') }}</p></template>
        <template v-else><p>{{ tr('将服务器目前保留的加密检查点复制到') }} <strong>{{ name(current) }}</strong>{{ tr('，逐个读回核对摘要。') }}</p><p>{{ tr('不会创建新的快照，也不会删除旧位置的文件。更早的远端历史包需要另行保管。') }}</p></template>
      </div><div class="modal-foot"><UiButton :disabled="busy" autofocus @click="confirmation = null">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy" @click="confirm">{{ busy ? tr('正在提交…') : tr('确认') }}</UiButton></div>
    </UiDialog>
  </div>
</template>
