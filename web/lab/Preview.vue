<script setup lang="ts">
import { computed, nextTick, onMounted, onScopeDispose, reactive, ref, watch } from 'vue'
import { ArrowLeft, BookOpen, Check, ChevronRight, Columns2, Menu, MessageCircle, Monitor,
  Moon, PanelLeftOpen, Pause, Play, RotateCcw, ScanLine, Search, Settings2, SkipForward, Smartphone, Sun } from '@lucide/vue'
import { installDialogs } from '../src/dialogs'
import { themeTokens } from '../src/theme'
import { layouts, scenarios, sources, travelTask,
  type Layout, type Mark, type Scenario, type Section, type Source } from './scenarios'
import { useReplay } from './useReplay'
import Navigation from './Navigation.vue'
import Conversation from './Conversation.vue'
import Workspace from './Workspace.vue'
import ReviewDialog from './ReviewDialog.vue'
import MotionReview from '../src/components/AssistantMotionPicker.vue'
import Itinerary from './Itinerary.vue'
import LedgerResult from './LedgerResult.vue'

installDialogs()
const params = new URLSearchParams(location.search)
const initial = scenarios.find(s => s.id === params.get('case'))?.id || 'kyoto'
const player = reactive(useReplay(initial))
const layout = ref<Layout>(layouts.find(l => l.id === params.get('view'))?.id || 'flow')
const layoutIcons = { flow: MessageCircle, desk: Columns2, quiet: ScanLine }
const mark = ref<Mark>('bloom')
const fresh = ref(false)
const draft = ref('')
const dark = ref(params.get('theme') === 'dark')
const reduced = ref(params.get('motion') === 'off')
const phoneWidths = [320, 390, 430]
const presetWidth = Number(params.get('phone'))
const phoneWidth = ref(phoneWidths.includes(presetWidth) ? presetWidth : 390)
const phone = ref(presetWidth === 1 || phoneWidths.includes(presetWidth))
const shell = ref<HTMLElement>()
const chat = ref<InstanceType<typeof Conversation>>()
const width = ref(window.innerWidth)
const height = ref(window.innerHeight)
const compact = computed(() => width.value < 840)
const showRail = ref(true)
const drawer = ref(false)
const rail = computed(() => !compact.value && layout.value !== 'quiet' && showRail.value)
const overlay = computed(() => !rail.value && drawer.value)
const canSplit = computed(() => width.value >= (rail.value ? 1110 : 900))
const modal = ref<'' | 'settings' | 'search' | 'itinerary' | 'ledger' | 'source' | 'layout' | 'motion'>('')
const prior = ref<typeof modal.value>('')
const selected = ref(sources[0]!)
const query = ref('')
const titles = { assistant: '智能助手', home: '总览', knowledge: '知识库', todos: '待办',
  finance: '账本', secrets: '凭据', calendar: '日历' }
const section = ref<Section>('assistant')
const title = computed(() => section.value !== 'assistant' ? titles[section.value]
  : fresh.value ? '新对话' : player.story.title)
const tasks = ref([
  { title: '确认冬季出行清单', due: '2026-12-28', list: '旅行准备', done: false },
  { title: '整理年度阅读笔记', due: '2026-12-31', list: '个人计划', done: false },
  { title: '核对往返车次', due: '2026-12-21', list: '旅行准备', done: true },
])
const hasItinerary = ref(false)
const count = computed(() => tasks.value.filter(t => !t.done).length)
const active = computed(() => section.value === 'assistant' && !fresh.value)
const results = computed(() => {
  const term = query.value.trim().toLowerCase()
  const items = [
    ...scenarios.map(s => ({ title: s.title, type: '示例对话', open: () => switchStory(s.id) })),
    ...sources.map(s => ({ title: s.title, type: '知识库', open: () => openSource(s) })),
    ...tasks.value.map(t => ({ title: t.title, type: '待办', open: () => change('todos') })),
  ]
  return items.filter(i => (i.title + i.type).toLowerCase().includes(term))
})

watch(() => player.phase, phase => {
  if (player.story.id !== 'kyoto') return
  if (phase === 'pending') hasItinerary.value = true
  if (phase === 'completed' && !tasks.value.some(t => t.title === travelTask.title))
    tasks.value.unshift({ ...travelTask, done: false })
}, { flush: 'sync' })
watch([dark, reduced, layout], ([night, still, view]) => {
  const root = document.documentElement
  root.dataset.theme = night ? 'dark' : 'light'
  root.dataset.motion = still ? 'off' : 'auto'
  root.dataset.view = view
  const colors = themeTokens({ flow: '#166953', desk: '#405bb5', quiet: '#9c4b29' }[view], night ? 'dark' : 'light')
  for (const name of ['--accent', '--on-accent', '--accent-hover', '--control-focus']) {
    if (colors[name]) root.style.setProperty(name, colors[name])
    else root.style.removeProperty(name)
  }
}, { immediate: true })
watch(compact, () => { drawer.value = false })
watch(rail, visible => { if (visible) drawer.value = false })
function closePanels() {
  drawer.value = false
  modal.value = ''
}
function change(target: Section) {
  closePanels()
  section.value = target
}
function toggleTask(title: string) {
  const task = tasks.value.find(t => t.title === title)
  if (task) task.done = !task.done
}
function run(id: Scenario, text?: string, fault = false) {
  change('assistant')
  fresh.value = false
  player.play(id, { text, fault })
}
function switchStory(id: Scenario) {
  if (player.story.id === id && !fresh.value) change('assistant')
  else run(id)
}
function create() {
  player.stop()
  change('assistant')
  fresh.value = true
  draft.value = ''
  nextTick(() => chat.value?.focus())
}
function toggleRail() {
  if (compact.value || layout.value === 'quiet') drawer.value = !drawer.value
  else showRail.value = !showRail.value
}
function chooseLayout(id: Layout) {
  layout.value = id
  if (modal.value === 'layout') modal.value = ''
}
function openSource(source: Source) {
  if (modal.value !== 'source') prior.value = modal.value
  selected.value = source
  modal.value = 'source'
}
function openSearch() {
  drawer.value = false
  query.value = ''
  modal.value = 'search'
}
function shortcut(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k' && !modal.value) {
    e.preventDefault()
    openSearch()
  }
}
function togglePhone() {
  closePanels()
  phone.value = !phone.value
}
const observer = new ResizeObserver(([entry]) => {
  width.value = entry!.contentRect.width
  height.value = entry!.contentRect.height
})
onMounted(() => {
  observer.observe(shell.value!)
  document.addEventListener('keydown', shortcut)
  if (params.get('demo') === 'motion') modal.value = 'motion'
})
onScopeDispose(() => {
  observer.disconnect()
  document.removeEventListener('keydown', shortcut)
})
player.play(initial, { ready: params.get('play') !== '1' })
</script>

<template>
  <div class="stage" :class="{ phone }">
    <div v-if="phone" class="device-controls">
      <button class="return-desktop" @click="togglePhone"><Monitor :size="16"/>返回桌面</button>
      <div class="filter-bar" role="group" aria-label="手机预览宽度">
        <button v-for="size of phoneWidths" :key="size" :aria-pressed="size === phoneWidth"
          @click="phoneWidth = size">{{ size }}</button>
      </div>
    </div>
    <div class="screen" ref="shell" :style="phone ? { maxWidth: phoneWidth + 'px' } : undefined">
      <div class="app-layout" :class="[layout, { rail, 'has-drawer': overlay, paused: player.paused }]">
        <div v-if="overlay" class="nav-backdrop" @click="drawer = false"/>
        <Navigation v-if="rail || overlay" :overlay="overlay" :section="section" :count="count"
          :current="fresh ? undefined : player.story.id" :pending="!fresh && player.reviewing" @close="toggleRail"
          @settings="drawer = false; modal = 'settings'" @search="openSearch" @create="create"
          @change="change" @switch="switchStory"/>
        <div class="main-view">
          <header class="topbar">
            <div class="top-title">
              <button v-if="!rail" class="icon-btn" aria-label="打开导航" @click="toggleRail">
                <Menu v-if="compact" :size="19"/><PanelLeftOpen v-else :size="18"/>
              </button>
              <h1>{{ title }}</h1>
            </div>
            <div class="layouts" v-if="section === 'assistant'" aria-label="预览布局" role="group">
              <button v-for="item in layouts" :key="item.id" :title="item.hint" :aria-pressed="layout === item.id"
                @click="chooseLayout(item.id)">
                <component :is="layoutIcons[item.id]" :size="14"/>{{ item.name }}
              </button>
            </div>
            <div class="top-actions">
              <button v-if="section === 'assistant'" class="icon-btn mobile-layout" aria-label="切换布局"
                @click="modal = 'layout'"><component :is="layoutIcons[layout]" :size="17"/></button>
              <template v-if="active && player.phase !== 'unknown'">
                <button v-if="player.running && player.phase !== 'executing'" class="replay" @click="player.togglePause()"
                  :aria-label="player.paused ? '继续回放' : '暂停回放'">
                  <Play v-if="player.paused" :size="15"/><Pause v-else :size="15"/><span>{{ player.paused ? '继续' : '暂停' }}</span>
                </button>
                <button v-else class="replay" :disabled="player.phase === 'executing'" title="从头回放本地示例"
                  aria-label="重播演示" @click="run(player.story.id)">
                  <RotateCcw :size="15"/><span>重播</span>
                </button>
                <button v-if="player.paused" class="icon-btn" aria-label="下一步" title="下一步" @click="player.step()">
                  <SkipForward :size="16"/>
                </button>
              </template>
              <button v-else-if="!active" class="icon-btn" aria-label="搜索" @click="openSearch"><Search :size="17"/></button>
              <button class="icon-btn theme" :aria-label="dark ? '切换浅色' : '切换深色'" :title="dark ? '切换浅色' : '切换深色'"
                @click="dark = !dark"><Sun v-if="dark" :size="17"/><Moon v-else :size="17"/></button>
              <button class="icon-btn" aria-label="演示选项" title="演示选项" @click="modal = 'settings'">
                <Settings2 :size="18"/>
              </button>
            </div>
          </header>
          <Conversation v-if="section === 'assistant'" ref="chat" v-model:mark="mark" v-model:draft="draft"
            :player="player" :fresh="fresh" :layout="layout" :tall="height > 887 && width > 970" :split="canSplit"
            @play="run" @replay="run(player.story.id)" @source="openSource" @itinerary="modal = 'itinerary'" @motion="modal = 'motion'"
            @result="modal = player.story.id === 'kyoto' ? 'itinerary' : 'ledger'" @todos="change('todos')"/>
          <Workspace v-else :key="section" :section="section" :tasks="tasks" :has-itinerary="hasItinerary"
            :pending="!fresh && player.reviewing" @change="change" @chat="id => id ? switchStory(id) : change('assistant')"
            @toggle="toggleTask" @itinerary="modal = 'itinerary'" @source="openSource"/>
        </div>

        <ReviewDialog v-if="modal === 'motion'" title="思考与工具动效" @close="closePanels">
          <MotionReview v-model:mark="mark" v-model:reduced="reduced" :layout="layout" @close="closePanels"/>
        </ReviewDialog>
        <ReviewDialog v-if="modal === 'settings' || modal === 'layout'" :title="modal === 'settings' ? '演示选项' : '切换布局'"
          @close="closePanels">
          <div class="settings">
            <div class="option-group">
              <button v-for="item in layouts" :key="item.id" @click="chooseLayout(item.id)" :aria-pressed="layout === item.id">
                <component :is="layoutIcons[item.id]" :size="18"/>
                <span>{{ item.name }}<small>{{ item.hint }}</small></span>
                <Check v-if="layout === item.id" class="end" :size="16"/>
              </button>
            </div>
            <template v-if="modal === 'settings'">
              <div class="option-group">
                <button @click="modal = 'motion'">思考与工具动效<ChevronRight class="end" :size="16"/></button>
                <div class="speed">
                  回放速度
                  <div class="filter-bar" role="group" aria-label="回放速度">
                    <button v-for="value in [0.5, 1, 2]" :key="value" :aria-pressed="player.rate === value"
                      @click="player.rate = value">{{ value }}×</button>
                  </div>
                </div>
                <button :aria-pressed="reduced" @click="reduced = !reduced">
                  减少动态效果<Check v-if="reduced" class="end" :size="16"/>
                </button>
                <button :aria-pressed="dark" @click="dark = !dark">
                  深色外观<Check v-if="dark" class="end" :size="16"/>
                </button>
                <button v-if="!compact || phone" @click="togglePhone">
                  <Monitor v-if="phone" :size="16"/><Smartphone v-else :size="16"/>
                  {{ phone ? '返回桌面' : '模拟手机宽度' }}
                </button>
              </div>
              <div class="option-group">
                <button @click="run(player.story.id, undefined, true)">模拟读取失败</button>
                <button v-if="player.reviewing && !fresh" @click="player.respond('expire'); change('assistant')">模拟确认过期</button>
              </div>
              <p>预览按关键词播放三个固定案例。数据仅留在当前页面，刷新后重置。所有写入均为模拟。</p>
            </template>
          </div>
        </ReviewDialog>
        <ReviewDialog v-if="modal === 'search'" title="搜索工作台" @close="closePanels">
          <div class="search-panel">
            <label class="search-field"><Search :size="17"/>
              <input autofocus v-model="query" aria-label="搜索示例" placeholder="对话、文档、待办"
                @keydown.enter="!$event.isComposing && results[0]?.open()"/>
            </label>
            <div class="row-list">
              <button class="list-row" v-for="item in results" :key="item.title" @click="item.open()">
                {{ item.title }}<small class="end">{{ item.type }}</small>
              </button>
              <p v-if="!results.length" class="empty-row">没有匹配的示例</p>
            </div>
          </div>
        </ReviewDialog>
        <ReviewDialog v-if="modal === 'itinerary'" side title="行程草稿" @close="closePanels">
          <Itinerary @source="openSource"/>
        </ReviewDialog>
        <ReviewDialog v-if="modal === 'ledger'" side title="支出明细" @close="closePanels"><LedgerResult/></ReviewDialog>
        <ReviewDialog v-if="modal === 'source'" side title="引用来源" @close="closePanels">
          <article class="source-sheet">
            <button v-if="prior" class="quiet-btn back" @click="modal = prior">
              <ArrowLeft :size="15"/>返回{{ prior === 'itinerary' ? '行程' : '搜索' }}
            </button>
            <div class="filter-bar" aria-label="来源文档" role="group">
              <button v-for="(item, i) of sources" :key="item.id" :aria-pressed="item.id === selected.id"
                @click="selected = item">来源 {{ i + 1 }}</button>
            </div>
            <h2>{{ selected.title }}</h2>
            <small><BookOpen :size="14"/>旅行资料库 · {{ selected.revision }} · 第 {{ selected.chapter }} 段</small>
            <h3>{{ selected.heading }}</h3>
            <p>{{ selected.before }}</p>
            <blockquote>{{ selected.excerpt }}</blockquote>
            <p>{{ selected.after }}</p>
            <p class="subtle">高亮部分是本轮引用的原文片段。</p>
          </article>
        </ReviewDialog>
      </div>
    </div>
  </div>
</template>
