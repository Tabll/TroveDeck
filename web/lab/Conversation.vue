<script setup lang="ts">
import { computed, nextTick, ref, watch, type UnwrapNestedRefs } from 'vue'
import { ArrowDown, ArrowRight, BookOpen, CalendarDays, ChartPie, Check,
  ChevronRight, Copy, FileText, RotateCcw, ShieldCheck } from '@lucide/vue'
import type { useReplay } from './useReplay'
import { activityLabel, type Decision } from './replay'
import { scenarios, sources, type Layout, type Mark, type Scenario, type Source } from './scenarios'
import { useCopy } from './useCopy'
import ActivityFeed from './ActivityFeed.vue'
import Attention from './Attention.vue'
import AgentMark from '../src/components/AssistantMark.vue'
import Composer from './Composer.vue'
import Itinerary from './Itinerary.vue'
import LedgerResult from './LedgerResult.vue'

const props = defineProps<{
  player: UnwrapNestedRefs<ReturnType<typeof useReplay>>
  fresh: boolean
  layout: Layout
  split: boolean
  tall: boolean
}>()
const emit = defineEmits<{
  play: [id: Scenario, text?: string]
  itinerary: []
  source: [source: Source]
  todos: []
  replay: []
  result: []
  motion: []
}>()
const mark = defineModel<Mark>('mark', { required: true })
const draft = defineModel<string>('draft', { required: true })
const expanded = ref(false)
const touched = ref(false)
const sticky = ref(true)
const feed = ref<HTMLElement>()
const attention = ref<HTMLElement>()
const composer = ref<InstanceType<typeof Composer>>()
const { copied, failed, copy } = useCopy()
const frame = computed(() => props.player.frame)
const story = computed(() => props.player.story)
const hasResult = computed(() => !!frame.value.answer && frame.value.answer === story.value.answer)
const splitResult = computed(() => props.split && props.layout === 'desk' && story.value.id !== 'share')
const resultTitle = computed(() => story.value.id === 'kyoto' ? '行程草稿' : '支出明细')
const icons = { kyoto: BookOpen, ledger: ChartPie, share: CalendarDays }
const follow = () => {
  if (feed.value) feed.value.scrollTop = feed.value.scrollHeight
}
function scroll() {
  const region = feed.value
  if (region) sticky.value = region.scrollHeight - region.clientHeight - region.scrollTop < 42
}
function review() {
  const target = attention.value
  if (!target) return
  const region = target.offsetHeight > (feed.value?.clientHeight ?? 0) ? target.querySelector('.choices') : target
  region?.scrollIntoView({ block: 'nearest' })
  target.querySelector<HTMLButtonElement>('button')?.focus({ preventScroll: true })
}
function respond(decision: Decision) {
  // Move focus before the focused control becomes disabled. The receipt inherits it
  // only if the user has stayed here while the example was running.
  attention.value?.focus({ preventScroll: true })
  props.player.respond(decision)
}
function setExpansion() {
  expanded.value = props.layout === 'desk' || (props.layout === 'flow' && (props.player.running || (props.tall && props.player.reviewing)))
  touched.value = false
}
watch([() => props.player.revision, () => props.layout], () => {
  setExpansion()
  sticky.value = true
  if (feed.value) feed.value.scrollTop = 0
}, { immediate: true })
watch(() => props.tall, () => {
  if (!touched.value && props.player.reviewing) setExpansion()
})
watch(() => props.player.running, running => {
  if (!running && props.layout !== 'desk' && !touched.value && (!props.tall || !props.player.reviewing))
    expanded.value = false
})
watch(() => props.player.phase, async (next, previous) => {
  if (!['pending', 'executing'].includes(previous)) return
  const target = attention.value
  if (!target?.contains(document.activeElement)) return
  await nextTick()
  if (!target.isConnected || (document.activeElement !== document.body && document.activeElement !== target)) return
  const button = next === 'completed' ? target.querySelector('button') : null
  ;(button ?? target).focus({ preventScroll: true })
})
watch(() => frame.value.run.event_seq, async () => {
  if (!sticky.value || props.fresh) return
  await nextTick()
  if (sticky.value) follow()
})
function focus() { composer.value?.focus() }
defineExpose({ focus })
</script>

<template>
  <main class="conversation" :class="{ split: splitResult && !fresh }">
    <div class="thread">
      <div class="feed-region">
        <div class="feed" ref="feed" tabindex="0" aria-label="对话内容" @scroll.passive="scroll">
          <div v-if="fresh" class="intro column">
            <AgentMark :kind="mark" active :size="42"/>
            <h1>今天想处理什么？</h1>
            <p>选择一个任务，看看助手如何使用你的资料。</p>
            <div class="suggestions">
              <button v-for="item in scenarios" :key="item.id" @click="emit('play', item.id)">
                <component :is="icons[item.id]" :size="19"/>
                <span>{{ item.title }}<small>{{ item.scope }}</small></span>
                <ArrowRight :size="16" class="end"/>
              </button>
            </div>
          </div>
          <article v-else class="column turn" :key="player.revision">
            <div class="question">{{ player.prompt }}</div>
            <div class="answer" :class="{ 'is-streaming': player.running }">
              <p class="sr" role="status" aria-atomic="true">{{ player.paused ? '回放已暂停' : activityLabel(frame) }}</p>
              <ActivityFeed :story="story" :layout="layout" :mark="mark" :frame="frame" :elapsed="player.elapsed"
                :paused="player.paused" :running="player.running" :expanded="expanded"
                @inspect="touched = true" @update:expanded="expanded = $event; touched = true"/>
              <div class="answer-body">
                <p v-if="frame.answer" class="answer-copy">
                  {{ frame.answer }}<span v-if="player.phase === 'writing'" class="caret" aria-hidden="true"/>
                  <template v-if="hasResult && story.id === 'kyoto'">
                    <button v-for="(source, index) in sources" :key="source.id" class="cite"
                      :aria-label="'查看引用 ' + (index + 1) + '，' + source.title" :title="source.title"
                      @click="emit('source', source)">{{ index + 1 }}</button>
                  </template>
                </p>
                <template v-if="hasResult && story.id !== 'share'">
                  <button v-if="layout === 'desk' && !splitResult" class="to-result" @click="emit('result')">
                    <FileText :size="17"/>查看{{ resultTitle }}
                    <ChevronRight :size="15" class="end"/>
                  </button>
                  <Itinerary v-else-if="story.id === 'kyoto' && !splitResult" :compact="layout !== 'quiet'"
                    @open="emit('itinerary')" @source="emit('source', $event)"/>
                  <LedgerResult v-else-if="!splitResult"/>
                </template>
                <div ref="attention" class="attention-slot" tabindex="-1">
                  <Attention :frame="frame" :story="story" :expires-at="player.expiresAt"
                    @decide="respond" @todos="emit('todos')" @retry="emit('replay')"/>
                </div>
                <div v-if="!player.running && !player.reviewing && hasResult" class="answer-foot">
                  <button class="icon-btn" title="复制回答" :aria-label="copied ? '已复制回答' : '复制回答'"
                    @click="copy(frame.answer)"><Check v-if="copied" :size="16"/><Copy v-else :size="16"/></button>
                  <button v-if="player.phase !== 'unknown'" class="icon-btn" title="重播示例" aria-label="重播示例"
                    @click="emit('replay')"><RotateCcw :size="15"/></button>
                  <small v-if="failed" role="status">请选中文字复制</small>
                  <button v-if="story.id === 'kyoto'" class="source-count" @click="emit('source', sources[0]!)">
                    <BookOpen :size="14"/>2 篇来源
                  </button>
                </div>
              </div>
            </div>
          </article>
        </div>
        <button v-if="!sticky && !fresh" class="jump icon-btn" aria-label="回到最新消息" @click="follow">
          <ArrowDown :size="16"/>
        </button>
      </div>
      <Composer ref="composer" v-model:mark="mark" v-model:draft="draft"
        :busy="!fresh && (player.running || player.reviewing)" :locked="!fresh && player.phase === 'executing'"
        :reviewing="!fresh && player.reviewing" @play="(id, text) => emit('play', id, text)"
        @stop="player.stop" @review="review" @motion="emit('motion')"/>
    </div>
    <aside class="reading" v-if="splitResult && !fresh" :aria-label="resultTitle" tabindex="0">
      <div class="reading-heading"><FileText :size="16"/>{{ resultTitle }}</div>
      <template v-if="hasResult">
        <Itinerary v-if="story.id === 'kyoto'" @source="emit('source', $event)"/>
        <LedgerResult v-else/>
      </template>
      <div v-else class="waiting-result">
        <ShieldCheck :size="22"/>
        <h3>本轮资料范围</h3><p>{{ story.scope }}</p>
        <p v-if="player.running">整理后将在这里显示{{ resultTitle }}。</p>
        <p v-else>本轮未生成完整成果。</p>
      </div>
    </aside>
  </main>
</template>
