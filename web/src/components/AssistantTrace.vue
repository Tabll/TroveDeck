<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref, useId } from 'vue'
import { ArrowUpRight, BookOpen, CalendarDays, ChartColumn, Check, ChevronDown, CircleAlert, FileText,
  Globe, KeyRound, ListChecks, Pause, ReceiptText, Search, Sparkles, Wallet, Wrench, X } from '@lucide/vue'
import type { TraceItem } from '../assistantActivity'
import type { Layout, Mark } from '../assistantAppearance'
import { stateLabel } from '../assistant'
import AssistantMark from './AssistantMark.vue'

const props = defineProps<{
  layout: Layout
  mark: Mark
  running: boolean
  paused?: boolean
  summary: string
  rows: TraceItem[]
  warn?: boolean
}>()
const expanded = defineModel<boolean>('expanded', { required: true })
const emit = defineEmits<{ inspect: [] }>()
const icons = { reasoning: Sparkles, text: FileText, article: BookOpen, search: Search, stat: ChartColumn,
  calendar: CalendarDays, transactions: ReceiptText, task: ListChecks, book: Wallet, share: ArrowUpRight,
  tool: Wrench, secret: KeyRound, web: Globe }
const id = useId()
const selected = ref<string>()
const opened = computed(() => {
  if (selected.value !== undefined) return selected.value
  if (!props.running || props.layout !== 'flow') return ''
  return [...props.rows].reverse().find(row => row.icon === 'reasoning')?.key ?? ''
})
function inspect(key: string) {
  selected.value = opened.value === key ? '' : key
  emit('inspect')
}
</script>

<template>
  <section class="activity" :class="[layout, { 'is-live': running && !paused, 'is-paused': paused, warn }]" :aria-label="tr('执行过程')">
    <div class="agent-line">
      <AssistantMark v-if="running" :kind="mark" active :size="26"/>
      <Sparkles v-else :size="23" class="assistant-signature" aria-hidden="true"/>
      <strong>Trove</strong>
      <button v-if="rows.length" type="button" class="summary" :aria-expanded="expanded" :aria-controls="id" @click="expanded = !expanded">
        <Pause v-if="paused" :size="13"/>
        <span :key="summary" class="summary-text">{{ summary }}</span>
        <ChevronDown :size="14" class="twist"/>
      </button>
      <span v-else class="summary"><span :key="summary" class="summary-text">{{ summary }}</span></span>
    </div>
    <div :id="id" class="unfold" :class="{ open: expanded }" :inert="!expanded" :aria-hidden="!expanded">
      <div>
        <div v-if="rows.length" class="trace">
          <div v-for="(row, index) in rows" :key="row.key" class="trace-row" :class="[row.state, row.icon]">
            <button type="button" :aria-expanded="opened === row.key" :aria-controls="id + '-' + index" @click="inspect(row.key)">
              <component :is="icons[row.icon]" :size="16" aria-hidden="true"/>
              <span class="trace-label">{{ row.label }}</span>
              <span v-if="row.detail && (row.icon !== 'reasoning' || opened !== row.key)" class="trace-detail" :title="row.detail">{{ row.detail }}</span>
              <span v-if="row.state" :key="row.state" class="trace-state">
                <Check v-if="row.state === 'completed'" :size="14" class="draw-check"/>
                <CircleAlert v-else-if="row.state === 'failed'" :size="14"/>
                <X v-else-if="['denied', 'expired', 'canceled'].includes(row.state)" :size="14"/>
                <span :class="{ 'visually-hidden': row.state === 'completed' && layout !== 'desk' }">
                  {{ row.state === 'executing' ? tr('进行中') : stateLabel[row.state] || row.state }}
                </span>
              </span>
              <ChevronDown :size="14" class="twist"/>
            </button>
            <div :id="id + '-' + index" class="unfold" :class="{ open: opened === row.key }" :inert="opened !== row.key" :aria-hidden="opened !== row.key">
              <div>
                <div v-if="expanded && opened === row.key" class="trace-message">
                  <slot :row="row" :index="index"/>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.activity { min-width: 0; display: block; color: var(--text); container: trace / inline-size }
.activity button { background: transparent; box-shadow: none; border: 1px solid transparent; border-radius: 8px; font-weight: 400 }
.activity button:hover { background: var(--surface-hover); color: var(--text); border-color: transparent }
.activity button:focus-visible { border-color: var(--control-focus) }
.activity svg { flex: none }
.activity .twist { transition: transform 220ms var(--out); color: var(--muted) }
[aria-expanded=true] .twist { transform: rotate(180deg) }
.unfold { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 260ms var(--out), opacity 180ms var(--out); opacity: 0 }
.unfold > div { overflow: hidden; min-width: 0 }
.unfold.open { grid-template-rows: 1fr; opacity: 1 }
@keyframes trace-fade { from { opacity: 0 } }
@keyframes trace-rise { from { opacity: 0; transform: translateY(6px) } }
.agent-line { display: flex; align-items: center; gap: 10px; min-height: 32px }
.assistant-signature { width: 26px; color: var(--accent); animation: reveal-mark .26s var(--out) }
@keyframes reveal-mark { from { opacity: 0; transform: rotate(-22deg) scale(.8) } }
.agent-line > strong { font-size: 16px; font-weight: 650; letter-spacing: -.4px }
.summary {
  padding: 4px 7px; min-width: 0; gap: 5px; color: var(--muted); font-size: 13px; font-weight: 450; min-height: 30px;
}
.summary-text { animation: trace-fade .17s ease }
.is-live .summary-text { color: var(--accent) }
@supports (background-clip: text) {
  .is-live .summary-text {
    background-image: linear-gradient(100deg,var(--accent) 34%,color-mix(in srgb,var(--accent) 87%,var(--surface)) 49%,var(--accent) 64%);
    background-size: 290% 100%; background-clip: text; color: transparent; animation: glint 2.2s linear infinite;
  }
}
:global([data-motion=off] .activity.is-live .summary-text) { background: none; color: var(--accent) }
@media (forced-colors: active), (prefers-reduced-motion: reduce) {
  .is-live .summary-text { background: none; color: var(--accent) }
}
@keyframes glint { from { background-position: 112% 0 } to { background-position: -12% 0 } }
.trace { margin: 6px 0 5px 4px; padding-left: 25px; position: relative; max-width: 540px }
.trace::before { content: ''; position: absolute; left: 9px; top: 0; bottom: 5px; border-left: 1px solid var(--control-border) }
.trace-row { padding: 1px 0; animation: trace-rise .22s var(--out) }
.trace-row > button, .trace-empty {
  display: flex; gap: 10px; justify-content: flex-start; align-items: center; width: fit-content; max-width: 100%;
  min-height: 32px; padding: 3px 8px; color: var(--text-secondary); font-size: 13px; text-align: left;
}
.trace-label { min-width: 0; overflow-wrap: anywhere }
.trace-row > button > svg, .trace-empty { color: var(--muted) }
.trace-detail { color: var(--muted); text-overflow: ellipsis; overflow: hidden; white-space: nowrap; min-width: 0; font-size: 12px }
.trace-state { display: flex; align-items: center; color: var(--positive); animation: trace-fade .22s ease; gap: 4px; flex: none }
.state-text, .working-text { font-size: 12px; font-weight: 500 }
.draw-check :deep(path) { stroke-dasharray: 24; animation: check-in .32s var(--out) }
@keyframes check-in { from { stroke-dashoffset: 24 } to { stroke-dashoffset: 0 } }
.trace-row.executing > button { background-color: color-mix(in srgb, var(--accent) 6%, transparent); color: var(--accent) }
.trace-row.executing > button svg:first-child { color: var(--accent) }
.failed .trace-state,.failed .trace-detail { color: var(--danger) }
.executing :is(.trace-detail, .trace-state) { color: var(--accent) }
.executing .trace-state { animation: trace-fade .16s ease }
.trace-row .twist { opacity: .6 }
.trace-message { margin: 3px 8px 8px; padding: 11px 15px; border-radius: 10px; background: var(--surface-soft); font-size: 13px; color: var(--text-secondary); line-height: 1.8 }
.desk .trace { border: 1px solid var(--border); border-radius: 11px; padding: 3px 9px; margin: 7px 0 8px; max-width: unset }
.desk .trace::before, .quiet .trace::before { display: none }
.desk .trace-row + .trace-row { border-top: 1px solid var(--border) }
.desk .trace-row > button { width: 100%; min-height: 36px; padding-inline: 4px; gap: 8px }
.desk .trace-row .trace-state,.desk .reasoning .trace-detail { margin-left: auto }
.desk .trace-row .trace-message { margin-inline: 2px }
.quiet .trace { display: flex; flex-wrap: wrap; gap: 6px; padding: 2px 0; margin: 6px 0; max-width: none }
.quiet .trace-row { display: contents }
.quiet .trace-row > button { border: 1px solid var(--control-border); padding: 4px 10px; border-radius: 20px; gap: 6px; font-size: 12px }
.quiet .trace-row > button[aria-expanded=true] { color: var(--accent); border-color: var(--accent) }
.quiet .trace-detail { display: none }
.quiet .trace-row > .unfold { flex: 0 0 100%; max-width: 100%; order: 1 }
.quiet .trace-row > .unfold:not(.open) { display: none }
.quiet .trace-message { margin: 4px 0; padding: 14px 16px }
.agent-line .summary { display: inline-flex; align-items: center; text-align: left; color: var(--muted); overflow-wrap: anywhere }
.warn .summary { color: var(--warning) }
.trace-state { font-size: 12px; font-weight: 500 }
.trace-row:is(.denied,.canceled,.expired,.proposed) .trace-state { color: var(--muted) }
.trace-message { overflow-wrap: anywhere }
.trace-message :deep(pre) { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 18rem; overflow: auto }
.visually-hidden { position: absolute; width: 1px; height: 1px; clip-path: inset(50%); overflow: hidden; white-space: nowrap }
@container trace (max-width: 540px) {
  .agent-line { gap: 6px }
  .trace { padding-left: 13px; margin-left: 1px }
  .trace-row > button, .desk .trace-row > button { gap: 6px; min-height: 44px; padding-right: 3px }
  .agent-line .summary { min-height: 44px }
  .trace-detail { font-size: 11.5px; max-width: 109px }
  .trace::before { left: 3px }
}
@container trace (max-width: 370px) {
  .trace-row.executing .trace-detail { display: none }
  .trace-message { padding: 10px; margin-inline: 0 }
}
</style>
