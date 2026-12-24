<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ArrowRight, BookOpen, CalendarDays, ChevronRight, CircleCheck, Clock3, FileText, ListChecks, Sparkles, Wallet } from '@lucide/vue'
import { api, attempt, command, dateText, moneyText, query, today, ui } from '../api'
import { documentStatus } from '../documentWorkspace'
import { useReadState } from '../readState'
import { profileName } from '../profile'

const { state: readState, run: readPage } = useReadState()
const tasks = ref<any>({}), finance = ref<any>({ totals: [] }), kb = ref<any>({ counts: {}, libraries: [] })
const recent = ref<any[]>([]), todos = ref<any[]>([]), updating = ref('')
const resume = ref<{id?: string; state?: string}>({})
let timer: ReturnType<typeof setInterval>
const monthEnd = () => {
  const [year, month] = today().split('-').map(Number)
  return year + Number(month === 12) + '-' + String(month === 12 ? 1 : month + 1).padStart(2, '0') + '-01'
}
const resumeLabel = computed(() => resume.value.state === 'awaiting_approval' ? tr('助手正在等待你的确认')
  : resume.value.state ? tr('查看助手正在处理的任务') : resume.value.id ? tr('继续和助手对话') : tr('和助手开始对话'))
const spending = computed(() => {
  const { totals } = finance.value
  return totals.length === 1 ? moneyText(totals[0].expense, totals[0].currency)
    : totals.length ? tr('{0} 个币种', totals.length) : '—'
})

async function load() {
  if (readState.pending || updating.value || document.hidden) return
  const date = today()
  await readPage(() => Promise.all([
    query('todo_summary'), query('finance_summarize', { start_date: date.slice(0, 7) + '-01', end_date: monthEnd() }),
    query('kb_status'), query('kb_list_documents', { limit: 4 }), query('todo_list_items', { view: 'today', limit: 5 }),
    api('assistant/conversations').catch(() => null),
  ]), ([a, b, c, d, e, history]) => {
    tasks.value = a
    finance.value = b
    kb.value = c
    recent.value = d.items
    todos.value = e.items
    resume.value = { id: history?.active_run?.conversation_id || history?.items[0]?.id, state: history?.active_run?.state }
  }, true)
}
async function complete(item: any) {
  if (updating.value || readState.pending || item.current_run_id || item.assignee_type !== 'human') return
  updating.value = item.id
  await attempt(() => command('todo_set_status', {
    item_id: item.id, status: 'done', expected_version: item.version, result: '', take_over: false, complete_children: false,
  }), tr('待办已完成'))
  updating.value = ''
  await load()
}
onMounted(() => {
  void load()
  timer = setInterval(load, 15000)
  window.addEventListener('focus', load)
  document.addEventListener('visibilitychange', load)
})
onUnmounted(() => {
  clearInterval(timer)
  window.removeEventListener('focus', load)
  document.removeEventListener('visibilitychange', load)
})
</script>

<template>
  <div class="day-view">
    <header class="page-heading">
      <div><span class="day-owner">{{ tr('{0} · 个人空间', profileName(ui.user)) }}</span><h1>{{ tr('我的一天') }}</h1></div>
      <RouterLink to="/calendar" class="button-link"><CalendarDays :size="16"/>{{ tr('日历') }}</RouterLink>
    </header>
    <RouterLink class="day-resume" :to="{ path: '/assistant', query: { conversation: resume.id } }">
      <Sparkles :size="20"/>{{ resumeLabel }}<ArrowRight :size="16"/>
    </RouterLink>
    <UiLoadState :state="readState" :loading-text="tr('正在整理工作台…')" @retry="load">
      <section class="day-section">
        <div class="section-label">
          <h2>{{ tr('接下来') }} <RouterLink class="count" to="/todos?view=today" :aria-label="tr('查看今日待办')">{{ tr('{0} 项', tasks.today || 0) }}</RouterLink></h2>
          <RouterLink to="/todos">{{ tr('所有待办') }}<ArrowRight :size="14"/></RouterLink>
        </div>
        <div v-if="!todos.length" class="day-empty"><CircleCheck :size="18"/>{{ tr('今天没有待处理的事项') }}</div>
        <div v-for="item in todos" :key="item.id" class="day-task">
          <UiCheckbox v-if="item.assignee_type === 'human' && !item.current_run_id" :model-value="updating === item.id"
            :disabled="!!updating || readState.pending" :aria-label="tr('完成待办 ') + item.title" @update:model-value="complete(item)"/>
          <ListChecks v-else :size="18"/>
          <RouterLink :to="{ path: '/todos', query: { id: item.id } }" class="day-row">
            <span>{{ item.title }}<small>{{ item.assignee_type === 'ai' ? tr('AI 协作') : tr('由我处理') }}{{ item.priority === 3 ? tr(' · 紧急') : '' }}</small></span>
            <time>{{ item.due_date || dateText(item.due_at) }}</time>
          </RouterLink>
        </div>
        <RouterLink v-if="tasks.today > todos.length" to="/todos?view=today" class="day-row">{{ tr('还有 {0} 项今日待办', tasks.today - todos.length) }}<ChevronRight :size="15"/></RouterLink>
        <RouterLink v-if="tasks.overdue" to="/todos?view=overdue" class="day-overdue"><Clock3 :size="15"/>{{ tr('{0} 项已逾期', tasks.overdue) }}<ChevronRight :size="15"/></RouterLink>
      </section>
      <section class="day-section">
        <div class="section-label"><h2>{{ tr('最近的资料') }}</h2><RouterLink to="/knowledge">{{ tr('知识库') }}<ArrowRight :size="14"/></RouterLink></div>
        <div v-if="!recent.length" class="day-empty"><FileText :size="18"/>{{ tr('还没有资料') }}</div>
        <RouterLink v-for="doc in recent" :key="doc.id" :to="{ path: '/knowledge', query: { id: doc.id } }" class="day-row">
          <span class="file-icon"><FileText :size="17"/></span>
          <span>{{ doc.title }}<small>{{ documentStatus(doc) }} · {{ dateText(doc.updated_at) }}</small></span>
          <ChevronRight :size="15"/>
        </RouterLink>
      </section>
      <section class="day-section">
        <div class="section-label"><h2>{{ tr('本月收支与资料库') }}</h2></div>
        <RouterLink :to="{path:'/finance',query:{book:'all',from:today().slice(0,7)+'-01',until:monthEnd()}}" class="day-row">
          <span class="file-icon"><Wallet :size="17"/></span>
          <span>{{ tr('本月支出') }}<small>{{ tr('全部账本 · 已扣除退款') }}</small></span><strong>{{ spending }}</strong><ChevronRight :size="15"/>
        </RouterLink>
        <RouterLink to="/knowledge" class="day-row">
          <span class="file-icon"><BookOpen :size="17"/></span>
          <span>{{ tr('可检索资料') }}<small>{{ tr('{0} 份资料正在整理', (kb.counts.queued || 0) + (kb.counts.processing || 0)) }}</small></span>
          <strong>{{ tr('{0} 份', kb.counts.ready || 0) }}</strong><ChevronRight :size="15"/>
        </RouterLink>
        <details v-if="kb.libraries.length" class="day-libraries">
          <summary>{{ tr('我的资料库 · {0}', kb.libraries.length) }}<ChevronRight :size="14"/></summary>
          <RouterLink v-for="library in kb.libraries" :key="library.id" :to="{path:'/knowledge',query:{space:library.id}}" class="day-row">
            <BookOpen :size="17"/><span>{{ library.name }}</span><small>{{ library.online ? tr('来源在线') : tr('等待来源扫描') }}</small>
          </RouterLink>
        </details>
        <p v-if="kb.storage_mode === 'local-pilot'" class="footnote">{{ tr('原件保存在服务器本地目录。') }}</p>
      </section>
    </UiLoadState>
  </div>
</template>
