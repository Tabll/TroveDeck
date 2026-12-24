<script setup lang="ts">
import { computed } from 'vue'
import { CodeXml } from '@lucide/vue'
import type { TraceItem } from '../src/assistantActivity'
import AssistantTrace from '../src/components/AssistantTrace.vue'
import { activityLabel, type Frame } from './replay'
import type { Story, Layout, Mark } from './scenarios'

const props = defineProps<{
  story: Story
  layout: Layout
  frame: Frame
  paused: boolean
  running: boolean
  elapsed: number
  mark: Mark
}>()
const expanded = defineModel<boolean>('expanded', { required: true })
const emit = defineEmits<{ inspect: [] }>()
const rows = computed(() => props.frame.tools.filter(b => !(b.preview.approval && b.state === 'executing')).map(block => ({
  block,
  spec: [...props.story.calls, props.story.proposal].find(item => item?.name === block.name)!,
})))
const summary = computed(() => {
  if (props.paused) return '已暂停 · ' + activityLabel(props.frame).replace(/^正在/, '')
  if (props.frame.phase === 'tools' && expanded.value && props.frame.tools.filter(b => b.state === 'executing').length === 1)
    return '正在查阅资料'
  if (props.running) return activityLabel(props.frame)
  const count = props.frame.tools.filter(b => ['completed', 'failed'].includes(b.state)).length
    + Number(props.frame.attention?.state === 'unknown')
  const seconds = Math.round(props.elapsed / 1000)
  return [count ? count + ' 次工具调用' : '执行过程', seconds ? seconds + ' 秒' : ''].filter(Boolean).join(' · ')
})
const trace = computed<TraceItem[]>(() => {
  const entries: TraceItem[] = []
  if (props.frame.summary) entries.push({ key: 'thought', label: '思考摘要', icon: 'reasoning',
    detail: props.layout === 'desk' ? props.story.scope : '' })
  for (const { block, spec } of rows.value) {
    entries.push({ key: block.key, icon: spec.kind, label: spec.label, state: block.state,
      detail: block.state === 'executing' ? spec.subject : block.state === 'completed' ? spec.detail : '' })
  }
  return entries
})
</script>

<template>
  <AssistantTrace v-model:expanded="expanded" :layout="layout" :mark="mark" :running="running"
    :paused="paused" :summary="summary" :rows="trace" @inspect="emit('inspect')">
    <template #default="{ row }">
      <p v-if="row.key === 'thought'">{{ frame.summary }}</p>
      <template v-for="{ block, spec } in rows" :key="block.key">
        <template v-if="row.key === block.key">
          <p v-if="block.result">{{ block.result.message }}</p>
          <p v-else-if="block.state === 'executing'">{{ spec.subject }}</p>
          <p v-else-if="block.state === 'failed'">没有收到数据，无法完成本轮核对。</p>
          <div class="tool-name"><CodeXml :size="14"/><code>{{ block.name }}</code></div>
          <pre>{{ JSON.stringify(block.arguments, null, 2) }}</pre>
        </template>
      </template>
    </template>
  </AssistantTrace>
</template>
