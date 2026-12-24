<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, BookOpen, CalendarDays, ChevronRight, CircleCheck, FileText,
  KeyRound, LockKeyhole, Search, ShieldCheck, Sparkles } from '@lucide/vue'
import UiCheckbox from '../src/components/ui/UiCheckbox.vue'
import { days, sources, type Scenario, type Section, type Source } from './scenarios'
import Itinerary from './Itinerary.vue'
import LedgerResult from './LedgerResult.vue'

const props = defineProps<{
  section: Exclude<Section, 'assistant'>
  tasks: { title: string; due: string; list: string; done: boolean }[]
  hasItinerary: boolean
  pending: boolean
}>()
defineEmits<{
  chat: [id?: Scenario]
  change: [id: Section]
  itinerary: []
  source: [item: Source]
  toggle: [title: string]
}>()
const titles = { home: '我的一天', calendar: '旅行日历', todos: '我的待办',
  knowledge: '旅行资料库', finance: '订阅账本', secrets: '凭据目录' }
const filter = ref('全部')
const query = ref('')
const openEntry = ref('')
const selectedDay = ref(0)
const filtered = computed(() => props.section === 'home'
  ? props.tasks.filter(t => !t.done).sort((a, b) => a.due.localeCompare(b.due))
  : props.tasks.filter(t => filter.value === '全部' || (filter.value === '已完成') === t.done))
const notes = computed(() => sources.filter(s => [s.title, s.excerpt].join(' ').includes(query.value.trim())))
const directory = [
  { name: '旅行预订平台', tag: '旅行', date: '2026-12-19' },
  { name: '项目资料库', tag: '工作', date: '2026-12-08' },
]
const agenda = [
  { time: '中午', title: '抵达京都', type: '日历 · 已确认' },
  { time: '全天', title: '没有已确认的日程', type: '留白' },
  { time: '下午', title: '京都站返程', type: '日历 · 已确认' },
]
</script>

<template>
  <main class="work-scroll">
    <div class="work-inner">
      <header class="work-head"><p class="subtle">个人空间 · 本地预览</p><h1>{{ titles[section] }}</h1></header>
      <button v-if="section === 'home'" class="resume" @click="$emit('chat')">
        <Sparkles :size="20"/>{{ pending ? '助手正在等待你的确认' : '继续和助手对话' }}
        <ArrowRight class="end" :size="16"/>
      </button>
      <section v-if="section === 'todos' || section === 'home'" class="work-group">
        <div class="group-head" v-if="section === 'home'">
          <h2>接下来</h2><button class="quiet-btn" @click="$emit('change', 'todos')">所有待办<ArrowRight :size="14"/></button>
        </div>
        <div v-else class="filter-bar">
          <button v-for="item in ['全部', '未完成', '已完成']" :key="item" :aria-pressed="filter === item"
            @click="filter = item">{{ item }}</button>
        </div>
        <div class="row-list">
          <div class="list-row todo" v-for="task in filtered" :key="task.title">
            <UiCheckbox :model-value="task.done" @update:model-value="$emit('toggle', task.title)">
              <span :class="{ checked: task.done }">{{ task.title }}</span>
              <small>{{ task.list }}</small>
            </UiCheckbox>
            <time>{{ task.due }}</time>
          </div>
          <div v-if="!filtered.length" class="empty-row"><CircleCheck :size="18"/>
            {{ section === 'home' ? '待办已全部完成' : '没有符合条件的待办' }}
          </div>
        </div>
      </section>
      <section v-if="section === 'knowledge' || section === 'home'" class="work-group">
        <div class="group-head" v-if="section === 'home'">
          <h2>最近的资料</h2>
          <button class="quiet-btn" @click="$emit('change', 'knowledge')">知识库<ArrowRight :size="14"/></button>
        </div>
        <label v-else class="search-field"><Search :size="16"/>
          <input v-model="query" placeholder="搜索标题或引用片段" aria-label="搜索资料"/>
        </label>
        <div class="row-list">
          <button v-for="item in notes" class="list-row" :key="item.id" @click="$emit('source', item)">
            <span class="row-icon"><FileText :size="17"/></span>
            <span>{{ item.title }}<small>{{ item.heading }} · {{ item.revision }}</small></span>
            <ChevronRight :size="15" class="end"/>
          </button>
          <div v-if="!notes.length" class="empty-row"><BookOpen :size="18"/>没有匹配的笔记</div>
        </div>
        <template v-if="hasItinerary && !query">
          <h2 class="generated-title">对话中的草稿</h2>
          <Itinerary compact @open="$emit('itinerary')"/>
        </template>
        <button class="ask" @click="$emit('chat', 'kyoto')"><Sparkles :size="16"/>用这些笔记安排行程</button>
      </section>
      <section v-if="section === 'calendar'" class="work-group">
        <div class="dates">
          <button v-for="(day, i) in days" :key="day.date" :aria-pressed="selectedDay === i" @click="selectedDay = i">
            <span>{{ ['周五', '周六', '周日'][i] }}</span><strong>{{ day.date.slice(-2) }}</strong>
          </button>
        </div>
        <h2 class="date-title"><CalendarDays :size="17"/>{{ days[selectedDay]!.date }}</h2>
        <div class="row-list">
          <div class="list-row"><time>{{ agenda[selectedDay]!.time }}</time>
            <span>{{ agenda[selectedDay]!.title }}<small>{{ agenda[selectedDay]!.type }}</small></span>
          </div>
          <button class="list-row" v-if="hasItinerary" @click="$emit('itinerary')">
            <Sparkles :size="18"/><span>{{ days[selectedDay]!.title }}<small>助手建议 · 未写入日历</small></span>
            <ChevronRight :size="15" class="end"/>
          </button>
        </div>
        <button class="ask" @click="$emit('chat', 'share')"><Sparkles :size="16"/>试用外部日历同步</button>
      </section>
      <section v-if="section === 'finance'" class="work-group">
        <LedgerResult/>
        <button class="ask" @click="$emit('chat', 'ledger')"><Sparkles :size="16"/>让助手分析订阅</button>
      </section>
      <section v-if="section === 'secrets'" class="work-group">
        <p class="security-note"><ShieldCheck :size="18"/>仅显示示例目录。凭据明文不会提供给助手。</p>
        <div class="row-list">
          <div v-for="item in directory" :key="item.name">
            <button class="list-row" :aria-expanded="openEntry === item.name"
              @click="openEntry = openEntry === item.name ? '' : item.name">
              <span class="row-icon"><KeyRound :size="17"/></span>
              <span>{{ item.name }}<small>{{ item.tag }}</small></span>
              <LockKeyhole class="end" :size="15"/>
            </button>
            <p v-if="openEntry === item.name" class="security-note">更新于 {{ item.date }} · 仅目录预览，不含账号或密码。</p>
          </div>
        </div>
      </section>
    </div>
  </main>
</template>
