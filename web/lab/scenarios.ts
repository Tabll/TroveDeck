// Synthetic examples only. The strings in this file never leave the review document.
export type Scenario = 'kyoto' | 'ledger' | 'share'
export { layouts, marks, type Layout, type Mark } from '../src/assistantAppearance.ts'
export type Section = 'assistant' | 'home' | 'calendar' | 'todos' | 'knowledge' | 'finance' | 'secrets'
export type ToolKind = 'search' | 'calendar' | 'article' | 'stat' | 'book' | 'transactions' | 'task' | 'share'
export type Tool = {
  name: string
  kind: ToolKind
  label: string
  subject: string
  detail: string
  args: Record<string, unknown>
  result: string
}
export type Proposal = Tool & { risk: string; target: string; title: string }
export type Story = {
  id: Scenario
  title: string
  prompt: string
  scope: string
  summary: string
  calls: Tool[]
  answer: string
  proposal?: Proposal
}

export const sources = [
  { id: 'note', title: '京都散步笔记', revision: 'v3', heading: '东山与鸭川', chapter: 2,
    before: '这次住在河原町，第一天中午才能到酒店。',
    excerpt: '抵达后从八坂塔一路散步到祇园，傍晚去鸭川。岚山要留出完整的一天，回程当天只逛锦市场。',
    after: '尽量不要每天换区，想有一点时间随意走走。' },
  { id: 'tea', title: '岚山茶室预约须知', revision: 'v2', heading: '冬季场次', chapter: 4,
    before: '体验课选在渡月桥附近，步行可以到。',
    excerpt: '想订 1 月 16 日下午的双人茶道体验。出发前先联系茶室确认空位，最晚在 1 月 8 日处理。',
    after: '预约成功后再调整午餐时间。' },
]
export type Source = (typeof sources)[number]

export const days = [
  { date: '2027-01-15', title: '东山与祇园', route: '八坂塔 · 花见小路 · 鸭川',
    body: '中午抵达后先放好行李。沿着八坂塔外的小路慢慢走到祇园，日落前到鸭川边散步。', source: 0 },
  { date: '2027-01-16', title: '岚山一日', route: '竹林小径 · 渡月桥 · 茶道体验',
    body: '清晨先逛竹林，中午在桂川边用餐。下午为两人的茶道体验留出时间，场次还需向茶室确认。', source: 1 },
  { date: '2027-01-17', title: '市集与返程', route: '锦市场 · 河原町 · 京都站',
    body: '上午只安排锦市场。吃过午餐回酒店取行李，给去京都站的路程留足时间。', source: 0 },
]
export const travelTask = { title: '预约岚山双人茶道体验', due: '2027-01-08', list: '旅行准备' }
export const subscriptions = [
  { title: '云存储', date: '2026-12-04', amount: '68.00', share: 53, category: '效率工具' },
  { title: '设计素材库', date: '2026-12-10', amount: '42.00', share: 33, category: '设计工具' },
  { title: '音乐会员', date: '2026-12-16', amount: '18.00', share: 14, category: '影音娱乐' },
]
export const total = '128.00'
const search: Tool = {
  kind: 'search', name: 'kb_search', label: '检索知识库', subject: '京都 · 岚山 · 预约', detail: '找到 2 篇笔记',
  args: { query: '京都 冬季 岚山 预约', top_k: 6 },
  result: '匹配《京都散步笔记》和《岚山茶室预约须知》，已保留引用版本。',
}
const calendar: Tool = {
  kind: 'calendar', name: 'calendar_events', label: '核对日历', subject: '2027-01-15 至 2027-01-17', detail: '确认往返日期',
  args: { start_date: '2027-01-15', end_date: '2027-01-18', sources: ['event'] },
  result: '2027-01-15 中午抵达，2027-01-17 下午返程。中间一天没有其他日程。',
}
export const stories: Record<Scenario, Story> = {
  kyoto: {
    id: 'kyoto', title: '京都冬日旅行计划', scope: '知识库、日历与待办',
    prompt: '结合我的笔记和日历，安排京都三日游，把需要预约的事加到待办。',
    summary: '先查旅行笔记和往返日期，再把需要提前预约的项目单独列出来。',
    calls: [search, calendar, {
      kind: 'article', name: 'kb_read_document', label: '阅读文档', subject: '岚山茶室预约须知', detail: '岚山茶室预约须知',
      args: { document_id: 'demo-tea', revision: sources[1].revision }, result: sources[1].excerpt,
    }],
    answer: '东山、岚山、锦市场各留一天。只有茶道体验需要提前预约。',
    proposal: {
      name: 'todo_create_item', kind: 'task', label: '添加待办', title: travelTask.title,
      target: travelTask.list, subject: travelTask.title, detail: travelTask.due + ' 截止',
      args: { list_id: 'demo-travel', title: travelTask.title, due_date: travelTask.due },
      risk: '仅在「旅行准备」中新增 1 条待办，不会代你预约。',
      result: '已加入「旅行准备」清单。',
    },
  },
  ledger: {
    id: 'ledger', title: '12 月订阅支出', scope: '个人账本',
    prompt: '整理一下 12 月的订阅支出，哪一项花得最多？',
    summary: '按人民币账本的订阅分类查询本月支出，再核对每笔已入账的流水。',
    calls: [{
      kind: 'book', name: 'finance_list_books', label: '查看账本', subject: '个人空间', detail: '个人账本 · CNY',
      args: {}, result: '已定位示例个人账本，币种为人民币。',
    }, {
      kind: 'stat', name: 'finance_statistics', label: '查询账本统计', subject: '12 月 · 人民币', detail: '订阅支出 ¥128.00',
      args: { book_id: 'demo-personal', start_date: '2026-12-01', end_date: '2027-01-01', currency: 'CNY' },
      result: '本月已入账的订阅类支出为 ¥128.00，共 3 笔。统计期间不含结束日。',
    }, {
      kind: 'transactions', name: 'finance_list_transactions', label: '核对订阅明细', subject: '12 月 · 订阅', detail: '3 笔已入账',
      args: { book_id: 'demo-personal', start_date: '2026-12-01', end_date: '2027-01-01',
        category: '订阅', status: 'posted', currency: 'CNY' },
      result: '云存储 ¥68.00、设计素材库 ¥42.00、音乐会员 ¥18.00。',
    }],
    answer: '12 月已入账的订阅共 3 笔，合计 ¥128.00。云存储支出最高，占了约 53%。',
  },
  share: {
    id: 'share', title: '同步到同行日历', scope: '日历与外部 MCP',
    prompt: '把去岚山的时间同步到同行日历，只发日期和标题。',
    summary: '先确认出行日期，再展示将发送给共享日历的内容，等你确认后再继续。',
    calls: [calendar],
    answer: '岚山安排在 1 月 16 日。共享日历的成员将看到下面这条全天日程。',
    proposal: {
      name: 'mcp_calendar.create_event', kind: 'share', label: '写入外部日历',
      title: '岚山一日', detail: '2027-01-16 · 全天', target: '同行日历', subject: '同行日历',
      args: { calendar: '同行日历', date: '2027-01-16', title: '岚山一日' },
      risk: '标题与日期将发给外部 MCP，同行日历的所有成员可见。',
      result: '外部服务未返回确认。请先核对日历中是否已有这条记录。',
    },
  },
}
export const scenarios = Object.values(stories)
export function matchStory(text: string): Scenario | null {
  if (/同步|共享|同行|MCP|外部/i.test(text)) return 'share'
  if (/订阅|账本|支出|花费|账单/.test(text)) return 'ledger'
  if (/京都|行程|旅行|旅游|茶道|岚山|预约/.test(text)) return 'kyoto'
  return null
}
