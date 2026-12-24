<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { ArrowUp, BookOpen, CalendarDays, Check, ChevronDown, ChevronRight, CirclePlus,
  ChartPie, ListChecks, ShieldCheck, Square } from '@lucide/vue'
import UiPopover from '../src/components/ui/UiPopover.vue'
import { marks, matchStory, scenarios, type Mark, type Scenario } from './scenarios'
import AgentMark from '../src/components/AssistantMark.vue'

const props = defineProps<{
  busy: boolean
  locked: boolean
  reviewing: boolean
  mark: Mark
  draft: string
}>()
const emit = defineEmits<{
  play: [id: Scenario, text: string]
  stop: []
  review: []
  'update:draft': [value: string]
  'update:mark': [value: Mark]
  motion: []
}>()
const scenariosButton = ref<HTMLButtonElement>()
const marksButton = ref<HTMLButtonElement>()
const text = ref<HTMLTextAreaElement>()
const menu = ref<'tasks' | 'marks' | ''>('')
const error = ref('')
const icon = { kyoto: BookOpen, ledger: ChartPie, share: CalendarDays }

function fit() {
  const el = text.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = Math.min(el.scrollHeight, 115) + 'px'
}
function edit(value: string) {
  error.value = ''
  emit('update:draft', value)
  nextTick(fit)
}
function fill(prompt: string) {
  menu.value = ''
  edit(prompt)
  text.value?.focus()
}
function send() {
  if (props.busy || props.locked || !props.draft.trim()) return
  const match = matchStory(props.draft)
  if (!match) {
    error.value = '本地预览可试「京都」「订阅」或「同步日历」。也可点加号选一个示例。'
    return
  }
  emit('play', match, props.draft.trim())
  edit('')
}
function keydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229 || event.key !== 'Enter' || event.shiftKey) return
  event.preventDefault()
  send()
}
defineExpose({ focus: () => text.value?.focus(), fill })
</script>

<template>
  <div class="compose-area">
    <div class="composer">
      <textarea ref="text" rows="1" :value="draft" maxlength="600" @input="edit(($event.target as HTMLTextAreaElement).value)"
        @keydown="keydown" aria-label="示例消息" :placeholder="reviewing ? '确认后就能发送下一条…' : '输入关键词，或点加号选示例…'" />
      <p v-if="error" role="status" class="form-error">{{ error }}</p>
      <div class="compose-tools">
        <button ref="scenariosButton" class="icon-btn" title="选择示例任务" aria-label="选择示例任务"
          aria-haspopup="dialog" :aria-expanded="menu === 'tasks'" @click="menu = menu === 'tasks' ? '' : 'tasks'">
          <CirclePlus :size="20"/>
        </button>
        <button ref="marksButton" class="mark-choice" :aria-expanded="menu === 'marks'" aria-label="选择思考动效"
          aria-haspopup="dialog" @click="menu = menu === 'marks' ? '' : 'marks'">
          <AgentMark :kind="mark" :size="17"/>
          {{ marks.find(m => m.id === mark)?.name }}<ChevronDown :size="13"/>
        </button>
        <div class="spacer"/>
        <span v-if="locked" class="subtle">正在确认结果</span>
        <button v-else-if="reviewing" class="to-review" @click="emit('review')">
          <ShieldCheck :size="15"/>待确认
        </button>
        <button v-if="busy" class="send" :disabled="locked" aria-label="停止本轮" title="停止本轮" @click="emit('stop')">
          <Square :size="14" fill="currentColor"/>
        </button>
        <button v-else class="send" :disabled="!draft.trim()" aria-label="发送示例" title="发送示例" @click="send">
          <ArrowUp :size="19" :stroke-width="2.2"/>
        </button>
      </div>
    </div>
    <div class="disclaimer">本地交互预览 · 仅使用示例数据，操作不会提交</div>
  </div>
  <UiPopover :open="menu === 'tasks'" :anchor="scenariosButton" :width="284" side="top" focus-panel @close="menu = ''">
    <section class="menu" role="group" aria-label="选择示例任务">
      <h3>插入示例消息</h3>
      <button v-for="(item, i) in scenarios" :key="item.id" :data-initial-focus="i === 0 || undefined" @click="fill(item.prompt)">
        <component :is="icon[item.id]" :size="18"/><span>{{ item.title }}<small>{{ item.scope }}</small></span>
      </button>
      <p><ListChecks :size="15"/>演示按关键词匹配，回复为预设内容。</p>
    </section>
  </UiPopover>
  <UiPopover :open="menu === 'marks'" :anchor="marksButton" :width="226" side="top" focus-panel @close="menu = ''">
    <section class="menu" role="group" aria-label="思考动效">
      <h3>思考动效</h3>
      <button v-for="item in marks" :key="item.id" :aria-pressed="mark === item.id"
        :data-initial-focus="mark === item.id || undefined"
        @click="emit('update:mark', item.id); menu = ''; marksButton?.focus()">
        <AgentMark :kind="item.id" active :size="21"/>{{ item.name }}
        <Check v-if="mark === item.id" class="end" :size="16"/>
      </button>
      <button @click="menu = ''; marksButton?.focus(); emit('motion')">对比动效<ChevronRight class="end" :size="15"/></button>
    </section>
  </UiPopover>
</template>
