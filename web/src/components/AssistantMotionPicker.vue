<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref } from 'vue'
import { Check } from '@lucide/vue'
import { marks, type Layout, type Mark } from '../assistantAppearance'
import type { TraceItem } from '../assistantActivity'
import AssistantTrace from './AssistantTrace.vue'
import AgentMark from './AssistantMark.vue'

defineProps<{ layout: Layout }>()
const mark = defineModel<Mark>('mark', { required: true })
const reduced = defineModel<boolean>('reduced', { required: true })
defineEmits<{ close: [] }>()
const stages = computed(() => [
  { id: 'thinking', name: tr('思考中') }, { id: 'tools', name: tr('调用工具') }, { id: 'completed', name: tr('已完成') },
] as const)
type Stage = (typeof stages.value)[number]['id']
const stage = ref<Stage>('tools')
const expanded = ref(true)
// Static visual examples only. No event subscription or model request.
const messages = computed(() => [tr('按人民币账本的订阅分类查询本月支出，再核对每笔已入账的流水。'), tr('已选定本月账本。'), tr('按本月日期范围读取收支分类。')])
const sample = computed(() => {
  const rows: TraceItem[] = [{ key: 'summary', icon: 'reasoning', label: tr('思考摘要') }]
  if (stage.value !== 'thinking') {
    rows.push({ key: 'book', icon: 'book', label: tr('查看账本'), detail: tr('个人账本 · CNY'), state: 'completed' },
      { key: 'stat', icon: 'stat', label: tr('查询账本统计'), detail: tr('12 月 · 人民币'), state: stage.value === 'tools' ? 'executing' : 'completed' })
  }
  return { rows, summary: { thinking: tr('正在思考'), tools: tr('正在查阅资料'), completed: tr('2 次工具调用') }[stage.value] }
})
</script>
<template>
  <div class="motion-review">
    <div class="mark-grid" role="group" :aria-label="tr('对比思考动效')">
      <button type="button" v-for="item in marks" :key="item.id" :aria-pressed="mark === item.id" @click="mark = item.id">
        <AgentMark :kind="item.id" active :size="30"/>{{ item.name }}
        <Check v-if="mark === item.id" class="choice-check" :size="15"/>
      </button>
    </div>
    <div class="filter-bar" role="group" :aria-label="tr('预览阶段')">
      <button type="button" v-for="item in stages" :key="item.id" :aria-pressed="stage === item.id"
        @click="stage = item.id; expanded = true">{{ item.name }}</button>
    </div>
    <div class="motion-frame">
      <AssistantTrace :key="stage" v-model:expanded="expanded" :layout="layout" :mark="mark"
        v-bind="sample" :running="stage !== 'completed'">
        <template #default="{ index }"><p>{{ messages[index] }}</p></template>
      </AssistantTrace>
    </div>
    <div class="motion-foot">
      <button type="button" class="quiet-btn" :aria-pressed="reduced" @click="reduced = !reduced">
        <span class="still-check"><Check v-if="reduced" :size="13"/></span>{{ tr('减少动态效果') }} </button>
      <button type="button" class="primary" @click="$emit('close')">{{ tr('完成') }}</button>
    </div>
    <p class="system-motion">{{ tr('系统已启用减少动态效果，预览将保持静止。') }}</p>
  </div>
</template>

<style scoped>
.motion-review button { border: 1px solid transparent; background: transparent; color: var(--text-secondary); line-height: 1.45 }
.motion-review button:hover { background: var(--surface-hover) }
.motion-review button.primary { background: var(--accent); color: var(--on-accent); padding: 6px 14px; border-radius: 9px; min-height: 34px }
.motion-review button.primary:hover { background: var(--accent-hover) }
.motion-review .quiet-btn { font-size: 13px; padding: 4px; min-height: 34px; color: var(--muted) }
.motion-review .filter-bar { display: flex; background: var(--surface-soft); padding: 3px; gap: 3px; border-radius: 10px }
.motion-review .filter-bar button { padding: 0; font-size: 13px; border-radius: 7px; color: var(--muted) }
.motion-review .filter-bar button[aria-pressed=true] { background: var(--surface); box-shadow: 0 1px 3px #15241c16; color: var(--text); font-weight: 500 }
.motion-review p { margin: 0 }
@keyframes rise { from { opacity: 0; transform: translateY(6px) } }
.motion-review { padding: 20px 22px 15px; container: thread / inline-size }
.mark-grid { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 10px }
.motion-review .mark-grid button {
  position: relative; border-radius: 13px; border-color: var(--control-border);
  padding: 18px 0 12px; flex-direction: column; font-size: 13px; line-height: 1.55; gap: 12px;
}
.motion-review .mark-grid button[aria-pressed=true] {
  color: var(--accent); border-color: var(--accent); background: var(--surface-selected); font-weight: 600;
}
.choice-check { position: absolute; top: 6px; right: 6px }
.motion-review .filter-bar { width: 100%; margin-top: 19px }
.motion-review .filter-bar button { flex: 1; padding-inline: 2px; min-height: 33px }
.motion-frame { padding-block: 11px; min-height: 238px }
.motion-frame .activity { animation: rise .19s var(--out) }
.motion-foot {
  border-top: 1px solid var(--border); padding-top: 14px; display: flex; align-items: center; justify-content: space-between;
}
.motion-foot .quiet-btn { padding-left: 0 }
.still-check { display: grid; place-items: center; border-radius: 4px; border: 1px solid var(--control-hover); width: 16px; height: 16px }
.motion-foot [aria-pressed=true] .still-check { background: var(--accent); color: var(--on-accent); border-color: var(--accent) }
.system-motion { display: none; color: var(--muted); font-size: 12px; margin-top: 12px }
@media (prefers-reduced-motion: reduce) { .system-motion { display: block } }
@container review (max-width: 700px) {
  .motion-review { padding: 15px 14px 12px }
  .mark-grid { gap: 6px }
  .motion-review .filter-bar button,.motion-review .motion-foot button { min-height: 44px }
}
</style>
