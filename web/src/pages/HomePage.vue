<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import {
  ArrowRight, BookOpen, CalendarDays, ChevronRight, CircleCheck, Clock3, FileText,
  Library, ListChecks, MessageCircle, RefreshCw, Sparkles, Sun, Wallet,
} from '@lucide/vue'
import { dateText, moneyText, ui } from '../api'
import SettingsLayout from '../components/SettingsLayout.vue'
import { documentStatus } from '../documentWorkspace'
import { language, tr } from '../i18n'
import { canComplete, monthRange, useOverview, type OverviewTask, type TaskView } from '../overview'
import { profileName } from '../profile'
import type { ReadState } from '../readState'
import '../overview.css'

const route = useRoute()
const sections = computed(() => [
  { id: 'today', label: tr('我的一天'), icon: Sun },
  { id: 'tasks', label: tr('待办进度'), icon: ListChecks, divider: true },
  { id: 'conversations', label: tr('最近对话'), icon: MessageCircle },
  { id: 'documents', label: tr('资料动态'), icon: BookOpen },
  { id: 'finance', label: tr('本月收支'), icon: Wallet },
])
const section = computed(() => sections.value.find(item => item.id === route.hash.slice(1))?.id ?? 'today')
const daily = computed(() => section.value === 'today')
const { day, summary, month, documents, libraries, history, selected, taskView, tasks, updating, complete, refreshing, refresh } = useOverview(section)
const dayLabel = computed(() => new Intl.DateTimeFormat(language.value, {
  weekday: language.value === 'en' ? 'short' : 'long', month: 'short', day: 'numeric', timeZone: 'UTC',
}).formatToParts(new Date(day.value + 'T00:00:00Z')).map(part =>
  language.value === 'zh-CN' && part.type === 'weekday' ? ' ' + part.value : part.value).join(''))
function labeledState(state: ReadState, label: string) {
  return state.error ? { ...state, error: tr('{0}：{1}', label, state.error) } : state
}
function dueLabel(item: OverviewTask) {
  const label = item.due_at ? dateText(item.due_at) : item.due_date
  if (taskView.value !== 'today' || !label?.startsWith(day.value)) return label
  return label.slice(day.value.length).trim()
}
const filters = computed<{ id: TaskView; label: string }[]>(() => [
  { id: 'today', label: tr('今天') }, { id: 'overdue', label: tr('已逾期') },
  { id: 'week', label: tr('未来七天') }, { id: 'completed', label: tr('已完成') },
])
const taskLabel = computed(() => filters.value.find(item => item.id === taskView.value)?.label)
const allDocuments = { path: '/knowledge', query: { space: '*', view: 'all' } }
const resume = computed(() => {
  const active = history.data?.active_run
  const id = active?.conversation_id || history.data?.items[0]?.id
  return {
    id, title: history.data?.items.find(item => item.id === id)?.title,
    label: active?.state === 'awaiting_approval' ? tr('助手正在等待你的确认')
      : active ? tr('查看助手正在处理的任务') : id ? tr('继续和助手对话') : tr('和助手开始对话'),
  }
})
const conversations = computed(() => history.data?.items.filter(item => item.id !== resume.value.id).slice(0, 8))
const spending = computed(() => {
  const totals = month.data?.totals
  if (!totals) return '—'
  return totals.length === 1 ? moneyText(totals[0].expense, totals[0].currency)
    : totals.length ? tr('{0} 个币种', totals.length) : tr('暂无收支')
})
const wideBalances = computed(() => month.data?.totals.some(total =>
  [total.income, total.expense, total.net].some(value => moneyText(value, total.currency).length > 16)))
function ledger(currency?: string) {
  const { from, until } = month.data ?? monthRange(day.value)
  return { path: '/finance', query: { book: 'all', from, until, currency } }
}
</script>

<template>
  <SettingsLayout class="overview-workspace" :title="tr('总览')" :navigation-label="tr('总览分类')"
    :sections="sections" :section="section">
    <template #actions>
      <UiButton type="button" :disabled="refreshing" @click="refresh"><RefreshCw :size="16"/>{{ tr('刷新') }}</UiButton>
    </template>
    <template #mobile-actions>
      <UiButton class="icon-button" type="button" :aria-label="tr('刷新')" :disabled="refreshing" @click="refresh"><RefreshCw :size="17"/></UiButton>
    </template>

    <section v-if="daily || section === 'conversations'" class="panel">
      <div v-if="daily" class="panel-head">
        <div>
          <h2><CalendarDays :size="18"/><time :datetime="day">{{ dayLabel }}</time></h2>
          <p class="footnote">{{ tr('{0} · 个人空间', profileName(ui.user)) }}</p>
        </div>
        <RouterLink class="overview-link" to="/calendar">{{ tr('日历') }}<ArrowRight :size="15"/></RouterLink>
      </div>
      <div v-else class="panel-head">
        <h2><MessageCircle :size="18"/>{{ tr('最近对话') }}</h2>
        <RouterLink class="overview-link" to="/assistant">{{ tr('智能助手') }}<ArrowRight :size="15"/></RouterLink>
      </div>
      <template v-if="daily">
        <div class="overview-metrics">
          <RouterLink to="/todos?view=today">
            <span><ListChecks :size="16"/>{{ tr('今日待办') }}</span><strong>{{ summary.data?.today ?? '—' }}</strong>
          </RouterLink>
          <RouterLink to="/todos?view=overdue" :class="{ 'overview-warning': summary.data?.overdue }">
            <span><Clock3 :size="16"/>{{ tr('已逾期') }}</span><strong>{{ summary.data?.overdue ?? '—' }}</strong>
          </RouterLink>
          <RouterLink :to="allDocuments">
            <span><BookOpen :size="16"/>{{ tr('全部资料') }}</span><strong>{{ documents.data?.total ?? '—' }}</strong>
          </RouterLink>
          <RouterLink :to="ledger()" :class="{ 'overview-wide': month.data?.totals.length === 1 && spending.length > 13 }">
            <span><Wallet :size="16"/>{{ tr('本月支出') }}</span><strong>{{ spending }}</strong>
          </RouterLink>
        </div>
        <UiLoadState v-if="summary.state.error" :state="labeledState(summary.state, tr('待办进度'))" @retry="summary.load"/>
        <UiLoadState v-if="month.state.error" :state="labeledState(month.state, tr('本月支出'))" @retry="month.load"/>
      </template>
      <UiLoadState :state="labeledState(history.state, tr('最近对话'))" @retry="history.load">
        <RouterLink class="overview-resume" :to="{ path: '/assistant', query: { conversation: resume.id } }">
          <Sparkles :size="19"/>
          <span>{{ resume.label }}<small v-if="resume.title">{{ resume.title }}</small></span>
          <ArrowRight :size="17"/>
        </RouterLink>
        <div v-if="!daily" class="overview-list">
          <RouterLink v-for="chat in conversations" :key="chat.id" class="overview-row" :to="{ path: '/assistant', query: { conversation: chat.id } }">
            <MessageCircle :size="17"/><span><span class="overview-title" :title="chat.title || tr('新对话')">{{ chat.title || tr('新对话') }}</span><small>{{ dateText(chat.updated_at) }}</small></span>
            <ChevronRight :size="16"/>
          </RouterLink>
        </div>
      </UiLoadState>
    </section>

    <section v-if="daily || section === 'tasks'" class="panel">
      <div class="panel-head">
        <h2><ListChecks :size="18"/>{{ daily ? tr('今日待办') : tr('待办进度') }}</h2>
        <RouterLink class="overview-link" to="/todos">{{ tr('所有待办') }}<ArrowRight :size="15"/></RouterLink>
      </div>
      <template v-if="!daily">
        <div class="overview-metrics overview-filters" role="group" :aria-label="tr('待办筛选')">
          <UiButton v-for="filter in filters" :key="filter.id" type="button"
            :aria-pressed="taskView === filter.id" @click="selected = filter.id">
            <span>{{ filter.label }}</span><strong>{{ summary.data?.[filter.id] ?? '—' }}</strong>
          </UiButton>
        </div>
        <UiLoadState v-if="summary.state.error" :state="labeledState(summary.state, tr('待办进度'))" @retry="summary.load"/>
        <h3 class="overview-subhead">{{ taskLabel }}</h3>
      </template>
      <UiLoadState :state="tasks.state" @retry="tasks.load">
        <div v-if="tasks.data" class="overview-list">
          <div v-if="!tasks.data.items.length" class="overview-blank">
            <CircleCheck :size="19"/>{{ taskView === 'today' ? tr('今天没有待处理的事项') : tr('该分类下暂无待办') }}
          </div>
          <div v-for="item in tasks.data.items" :key="item.id" class="overview-task">
            <UiCheckbox v-if="canComplete(item)" :model-value="updating === item.id" :disabled="!!updating || tasks.state.pending"
              :aria-label="tr('完成待办 ') + item.title" @update:model-value="complete(item)"/>
            <CircleCheck v-else-if="item.status === 'done'" :size="18"/>
            <ListChecks v-else :size="18"/>
            <RouterLink class="overview-row" :to="{ path: '/todos', query: { id: item.id } }">
              <span><span class="overview-title" :title="item.title">{{ item.title }}</span><small>{{ item.assignee_type === 'ai' ? tr('AI 协作') : tr('由我处理') }}<b v-if="item.priority === 3">{{ tr(' · 紧急') }}</b></small></span>
              <time v-if="dueLabel(item)" :datetime="item.due_at || item.due_date || undefined">{{ dueLabel(item) }}</time>
              <ChevronRight :size="16"/>
            </RouterLink>
          </div>
          <RouterLink v-if="tasks.data.total > tasks.data.items.length" :to="{ path: '/todos', query: { view: taskView } }" class="overview-link overview-more">
            {{ tr('查看全部 {0} 项', tasks.data.total) }}<ArrowRight :size="15"/>
          </RouterLink>
        </div>
      </UiLoadState>
    </section>

    <section v-if="section === 'documents'" class="panel">
      <div class="panel-head">
        <h2><Library :size="18"/>{{ tr('资料库状态') }}</h2>
        <RouterLink class="overview-link" :to="allDocuments">{{ tr('全部资料') }}<ArrowRight :size="15"/></RouterLink>
      </div>
      <UiLoadState :state="libraries.state" @retry="libraries.load">
        <template v-if="libraries.data">
          <div class="overview-stats">
            <span>{{ tr('我的资料库 · {0}', libraries.data.libraries.length) }}</span>
            <span>{{ tr('{0} 份资料已就绪', libraries.data.counts.ready ?? 0) }}</span>
            <span>{{ tr('{0} 份资料正在整理', (libraries.data.counts.queued ?? 0) + (libraries.data.counts.processing ?? 0)) }}</span>
          </div>
          <div class="overview-list">
            <RouterLink v-for="library in libraries.data.libraries" :key="library.id" class="overview-row"
              :to="{ path: '/knowledge', query: { space: library.id } }">
              <BookOpen :size="18"/>
              <span><span class="overview-title" :title="library.name">{{ library.name }}</span><small>{{ library.online ? tr('来源在线') : tr('等待来源扫描') }}</small></span>
              <ChevronRight :size="16"/>
            </RouterLink>
            <div v-if="!libraries.data.libraries.length" class="overview-blank"><BookOpen :size="18"/>{{ tr('还没有资料库') }}</div>
            <p v-if="libraries.data.storage_mode === 'local-pilot'" class="footnote">{{ tr('原件保存在服务器本地目录。') }}</p>
          </div>
        </template>
      </UiLoadState>
    </section>
    <section v-if="daily || section === 'documents'" class="panel">
      <div class="panel-head">
        <h2><BookOpen :size="18"/>{{ tr('最近的资料') }}</h2>
        <RouterLink class="overview-link" to="/knowledge">{{ tr('知识库') }}<ArrowRight :size="15"/></RouterLink>
      </div>
      <UiLoadState :state="documents.state" @retry="documents.load">
        <div v-if="documents.data" class="overview-list">
          <div v-if="!documents.data.items.length" class="overview-blank"><FileText :size="18"/>{{ tr('还没有资料') }}</div>
          <RouterLink v-for="doc in documents.data.items" :key="doc.id" class="overview-row" :to="{ path: '/knowledge', query: { id: doc.id } }">
            <FileText :size="18"/><span><span class="overview-title" :title="doc.title">{{ doc.title }}</span><small>{{ documentStatus(doc) }} · {{ dateText(doc.updated_at) }}</small></span>
            <ChevronRight :size="16"/>
          </RouterLink>
        </div>
      </UiLoadState>
    </section>

    <section v-if="section === 'finance'" class="panel">
      <div class="panel-head">
        <div>
          <h2><Wallet :size="18"/>{{ tr('本月收支') }}</h2>
          <p class="footnote">{{ tr('全部账本 · 已扣除退款') }}</p>
        </div>
        <RouterLink v-if="month.data" class="overview-link" :to="ledger()">{{ tr('查看明细') }}<ArrowRight :size="15"/></RouterLink>
      </div>
      <UiLoadState :state="month.state" @retry="month.load">
        <template v-if="month.data">
          <div class="overview-stats">
            <span>{{ month.data.from.slice(0, 7) }}</span>
            <span>{{ tr('{0} 笔已入账记录', month.data.record_count) }}</span>
          </div>
          <div class="overview-list">
            <div v-if="!month.data.totals.length" class="overview-blank"><Wallet :size="18"/>{{ tr('本月暂无收入或支出') }}</div>
            <RouterLink v-for="total in month.data.totals" :key="total.currency" class="overview-balance" :to="ledger(total.currency)">
              <span>{{ total.currency }}<ChevronRight :size="16"/></span>
              <dl :class="{ 'overview-wide': wideBalances }">
                <div><dt>{{ tr('本月收入') }}</dt><dd>{{ moneyText(total.income, total.currency) }}</dd></div>
                <div><dt>{{ tr('本月支出') }}</dt><dd>{{ moneyText(total.expense, total.currency) }}</dd></div>
                <div><dt>{{ tr('本月结余') }}</dt><dd>{{ moneyText(total.net, total.currency) }}</dd></div>
              </dl>
            </RouterLink>
          </div>
        </template>
      </UiLoadState>
    </section>
  </SettingsLayout>
</template>
