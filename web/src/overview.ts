import { computed, onMounted, onUnmounted, ref, shallowRef, watch, type Ref } from 'vue'
import { api, attempt, command, query, today } from './api'
import { tr } from './i18n'
import type { DocumentItem } from './documentWorkspace'
import { useReadState } from './readState'

export type TaskView = 'today' | 'overdue' | 'week' | 'completed'
export interface OverviewTask {
  id: string; title: string; status: string; priority: number; version: number
  assignee_type: string; current_run_id?: string | null; due_date?: string | null; due_at?: string | null
}
interface Page<T> { items: T[]; total: number }
interface LibraryStatus {
  counts: Record<string, number>
  libraries: { id: string; name: string; online: boolean }[]
  storage_mode: string
}
interface History {
  items: { id: string; title: string; updated_at: string }[]
  active_run?: { conversation_id: string; state: string } | null
}
interface Month {
  from: string; until: string
  totals: { currency: string; income: string; expense: string; net: string }[]
  record_count: number
}

export function monthRange(date: string) {
  const [year, month] = date.split('-').map(Number)
  const from = date.slice(0, 7) + '-01'
  const until = new Date(Date.UTC(year, month, 1)).toISOString().slice(0, 10)
  return { from, until }
}

async function readMonth(): Promise<Month> {
  // Keep the drill-down on the exact same [from, until) interval as the displayed totals.
  const { from, until } = monthRange(today())
  const { totals, record_count } = await query('finance_summarize', { start_date: from, end_date: until })
  return { from, until, totals, record_count }
}

function resource<T>(read: () => Promise<T>) {
  const { state, run } = useReadState()
  const data = shallowRef<T>()
  const reload = () => run(read, result => { data.value = result }, true)
  function load() {
    if (!state.pending) return reload()
  }
  return { state, load, reload, get data() { return data.value } }
}

export function canComplete(item: OverviewTask) {
  return item.assignee_type === 'human' && !item.current_run_id && !['done', 'canceled'].includes(item.status)
}

export function useOverview(section: Readonly<Ref<string>>) {
  const day = ref(today())
  const summary = resource<Record<TaskView, number>>(() => query('todo_summary'))
  const month = resource(readMonth)
  const documents = resource<Page<DocumentItem>>(() => query('kb_list_documents', { limit: 4 }))
  const libraries = resource<LibraryStatus>(() => query('kb_status'))
  const history = resource<History>(() => api('assistant/conversations'))
  const selected = ref<TaskView>('today')
  const taskView = computed(() => section.value === 'tasks' ? selected.value : 'today')
  // Separate states prevent an older filter response from replacing the selected list.
  const taskPage = (view: TaskView) => resource<Page<OverviewTask>>(() => query('todo_list_items', { view, limit: 5 }))
  const lists = { today: taskPage('today'), overdue: taskPage('overdue'), week: taskPage('week'), completed: taskPage('completed') }
  const tasks = computed(() => lists[taskView.value])
  const visible = computed<ReturnType<typeof resource>[]>(() => {
    switch (section.value) {
      case 'tasks': return [summary, tasks.value]
      case 'documents': return [documents, libraries]
      case 'conversations': return [history]
      case 'finance': return [month]
      default: return [summary, tasks.value, documents, month, history]
    }
  })
  const updating = ref('')
  const refreshing = computed(() => !!updating.value || visible.value.some(item => item.state.pending))
  function refresh() {
    if (document.hidden || updating.value) return
    day.value = today()
    for (const item of visible.value) void item.load()
  }
  watch(visible, (current, previous) => {
    if (document.hidden) return
    day.value = today()
    for (const item of current) if (!previous?.includes(item)) void item.load()
  }, { immediate: true })

  let timer: ReturnType<typeof setInterval>
  let disposed = false
  onMounted(() => {
    timer = setInterval(refresh, 15000)
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', refresh)
  })
  onUnmounted(() => {
    disposed = true
    clearInterval(timer)
    window.removeEventListener('focus', refresh)
    document.removeEventListener('visibilitychange', refresh)
  })

  async function complete(item: OverviewTask) {
    if (updating.value || tasks.value.state.pending || !canComplete(item)) return
    updating.value = item.id
    await attempt(() => command('todo_set_status', {
      item_id: item.id, status: 'done', expected_version: item.version, result: '', take_over: false, complete_children: false,
    }), tr('待办已完成'))
    updating.value = ''
    if (!disposed && !document.hidden && visible.value.includes(summary)) {
      // A summary started before the write may still be in flight.
      void summary.reload()
      void tasks.value.reload()
    }
  }

  return { day, summary, month, documents, libraries, history, selected, taskView, tasks, updating, complete, refreshing, refresh }
}
