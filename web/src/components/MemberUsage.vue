<script setup lang="ts">
import { computed, type Component } from 'vue'
import { ChevronRight, Database, FileText, Mic, Paperclip, Search, Sparkles } from '@lucide/vue'
import { dateText } from '../api'
import { tr } from '../i18n'
import { bytes, quantity, quotaPercent } from '../membership'
import { durationText } from '../speech'

const props = defineProps<{ value: any; overview?: boolean }>()
type Meter = {
  label: string; name: string; icon: Component
  used: number; limit: number | null; amount: string; allowance: string
  details: string; note?: string; warning?: boolean
  history?: { id: string; label: string }
}

const meters = computed(() => {
  const { entitlement, tokens, web, speech, storage, attachments } = props.value
  const limits = entitlement.limits
  const items: Meter[] = [{
    label: tr('本周期 Token'), name: tr('Token 用量'), icon: Sparkles,
    used: tokens.used, limit: limits.token_limit, amount: quantity(tokens.used), allowance: quantity(limits.token_limit),
    details: tr('已确认 {0}', quantity(tokens.confirmed)) + (tokens.held ? ' ' + tr('· 预占 {0}', quantity(tokens.held)) : ''),
    history: { id: 'models', label: tr('模型调用记录') },
  }]
  if (speech) items.push({
    label: tr('本周期语音识别'), name: tr('语音识别用量（秒）'), icon: Mic,
    used: speech.used, limit: limits.asr_seconds_limit, amount: durationText(speech.used),
    allowance: limits.asr_seconds_limit === null ? tr('不限') : durationText(limits.asr_seconds_limit || 0),
    details: tr('已确认 {0} · 预占 {1}', durationText(speech.confirmed), durationText(speech.held)),
    history: { id: 'speech', label: tr('语音识别记录') },
  })
  if (web) for (const op of ['search', 'fetch']) {
    const label = op === 'search' ? tr('网页搜索') : tr('网页抓取')
    const limit = limits['web_' + op + '_limit']
    items.push({
      label: tr('本周期{0}', label), name: tr('{0}用量', label), icon: op === 'search' ? Search : FileText,
      used: web[op].used, limit, amount: quantity(web[op].used), allowance: limit === null ? tr('不限') : tr('{0} 次', quantity(limit)),
      details: tr('已确认 {0} · 预占 {1}', web[op].confirmed, web[op].held),
      history: { id: 'web', label: tr('联网调用记录') },
    })
  }
  items.push({
    label: tr('文档空间'), name: tr('文档空间用量'), icon: Database,
    used: storage.bytes, limit: limits.storage_bytes, amount: bytes(storage.bytes), allowance: bytes(limits.storage_bytes),
    details: tr('{0} / {1} 篇文档 · {2} / {3} 个资料库', quantity(storage.documents), quantity(limits.document_limit), storage.libraries, quantity(limits.library_limit)),
    warning: !!storage.unknown_versions,
    note: storage.unknown_versions
      ? tr('另有 {0} 个历史版本待校准，尚未计入上述空间。', storage.unknown_versions)
      : tr('含草稿 {0}、历史版本和回收站 · 单文件 {1}', bytes(storage.draft_bytes || 0), bytes(limits.file_bytes)),
  })
  if (attachments) items.push({
    label: tr('助手附件空间'), name: tr('助手附件空间用量'), icon: Paperclip,
    used: attachments.bytes, limit: limits.assistant_storage_bytes, amount: bytes(attachments.bytes),
    allowance: bytes(limits.assistant_storage_bytes),
    details: tr('{0} 张图片 · {1} 张未发送草稿', attachments.count, attachments.drafts),
    note: tr('与文档空间独立，归档对话仍计入'),
  })
  return items
})
</script>

<template>
  <div class="membership-meters">
    <section v-for="meter in meters" :key="meter.name" class="membership-meter">
      <div class="meter-label">
        <component :is="meter.icon" :size="17" aria-hidden="true"/>
        <RouterLink v-if="overview && meter.history" :to="{ path: '/membership', query: $route.query, hash: '#' + meter.history.id }"
          :aria-label="meter.label + ' · ' + meter.history.label">
          {{ meter.label }}<ChevronRight :size="16" aria-hidden="true"/>
        </RouterLink>
        <span v-else>{{ meter.label }}</span>
        <span v-if="!overview && meter.history?.id === 'models'" class="badge">{{ tr('每 {0} 天', value.entitlement.limits.cycle_days) }}</span>
      </div>
      <div class="meter-value" :class="{ 'over-limit': meter.limit != null && meter.used > meter.limit }">{{ meter.amount }} <small>/ {{ meter.allowance }}</small></div>
      <div v-if="meter.limit != null && meter.limit > 0" class="quota-track" role="meter" :aria-label="meter.name"
        :aria-valuenow="Math.min(meter.used, meter.limit)" :aria-valuemax="meter.limit" aria-valuemin="0"
        :aria-valuetext="meter.amount + ' / ' + meter.allowance">
        <span :class="{ 'quota-high': meter.used >= meter.limit }" :style="{ width: quotaPercent(meter.used, meter.limit) + '%' }"/>
      </div>
      <p>{{ meter.details }}</p>
      <small v-if="meter.note" :class="meter.warning ? 'inline-error' : 'muted'">{{ meter.note }}</small>
      <small v-else-if="!overview" class="muted">{{ tr('下次重置 {0}', dateText(value.entitlement.period_end)) }}</small>
    </section>
  </div>
</template>
