import { tr, language } from './i18n.ts'
import { dateValue, parseDate } from './calendar.ts'

export interface FlowTotals { income: string; expense: string; net: string; spending: string; credits: string }
export interface FlowPoint extends FlowTotals { date: string; net_worth: string; count?: number }
export interface Category { kind: 'expense' | 'income'; name: string; amount: string; gross: string; credits: string }
export interface Balance { id: string; name: string; book_id: string; kind: 'asset' | 'liability'; benefit_kind: string | null; balance: string; archived: boolean }
export interface Statistics {
  book_id: string | null; currency: string; start_date: string; end_date_exclusive: string; days: number
  previous_start_date: string; previous_end_date_exclusive: string; totals: FlowTotals; previous: FlowTotals
  saving_rate: string | null; daily_average: string; record_count: number; active_days: number
  assets: { total: string; liabilities: string; net_worth: string; opening_net_worth: string; benefits: string }
  accounts: Balance[]; daily: FlowPoint[]; monthly: FlowPoint[]; categories: Category[]
  composition: Record<'expense' | 'income', { total: string; items: { name: string; amount: string }[] }>
  merchants: { name: string; amount: string; count: number }[]
  salary: { count: number; pending_count: number; gross_amount: string; allowances: string; deductions: string; tax: string; employee_amount: string; employer_amount: string; net_amount: string; adjustment: string; credited_amount: string; ledger_income: string; contributions: { kind: string; employee: string; employer: string; credited: string }[] }
}
export interface ChartPoint { label: string; values: string[] }
export interface ChartSeries { label: string; color: string }
export const chartPalette = ['var(--chart-sage)', 'var(--chart-amber)', 'var(--chart-blue)', 'var(--chart-rose)', 'var(--chart-violet)', 'var(--chart-slate)']

// Keep API decimal strings intact for labels. Floating point is only used for chart geometry.
export function amountText(value: string, currency = '') {
  const [whole, fraction] = value.split('.')
  return `${currency === 'CNY' ? '¥ ' : currency ? currency + ' ' : ''}${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${fraction === undefined ? '' : '.' + fraction}`
}
export function axisText(value: number) {
  if (language.value === 'en') return new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
  if (Math.abs(value) >= 1e8) return `${+(value / 1e8).toFixed(1)}亿`
  if (Math.abs(value) >= 1e4) return `${+(value / 1e4).toFixed(1)}万`
  return String(+value.toFixed(2))
}
export function chartScale(values: number[], includeZero = true) {
  const smallest = Math.min(...values), largest = Math.max(...values)
  const padding = (largest - smallest || Math.abs(largest) * .1 || 1) * .1
  const low = includeZero || !values.length ? Math.min(0, ...values) : smallest - padding
  const high = includeZero || !values.length ? Math.max(0, ...values) : largest + padding
  const raw = (high - low || 1) / 4, power = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].find(x => x * power >= raw)! * power
  const min = Math.floor(low / step) * step, max = Math.ceil((high || (low === 0 ? 1 : 0)) / step) * step
  return { min, max, ticks: Array.from({ length: Math.round((max - min) / step) + 1 }, (_, i) => min + i * step) }
}
export function heatLevel(value: number, positives: number[]) {
  if (value <= 0) return 0
  return Math.min(4, 1 + Math.floor(positives.filter(n => n < value).length / Math.max(1, positives.length) * 4))
}
export function comparison(current: string, previous: string) {
  const a = Number(current), b = Number(previous)
  if (b <= 0) return b === 0 && a === 0 ? tr('与上期持平') : tr('上期为零或负值，不计算增幅')
  const percent = (a - b) / b * 100
  return Math.abs(percent) < 0.05 ? tr('与上期持平') : `${percent > 0 ? tr('较上期增加') : tr('较上期减少')} ${Math.abs(percent).toFixed(1)}%`
}
export function shiftDate(value: string, days: number) {
  const d = parseDate(value)
  if (!d) return ''
  d.setDate(d.getDate() + days)
  return dateValue(d)
}
export function rangeDays(from: string, through: string) {
  if (!parseDate(from) || !parseDate(through)) return 0
  // Civil dates, independent of device DST and time zone.
  return Math.round((Date.parse(through + 'T12:00:00Z') - Date.parse(from + 'T12:00:00Z')) / 86400000) + 1
}
export function periodRange(preset: string, today: string) {
  const date = parseDate(today)!
  const first = new Date(date); first.setDate(1)
  if (preset === 'previous') {
    const through = shiftDate(dateValue(first), -1)
    return { from: through.slice(0, 7) + '-01', through }
  }
  if (preset === 'quarter') first.setMonth(first.getMonth() - 2)
  if (preset === 'year') first.setMonth(0)
  if (preset === 'lastyear') return { from: `${date.getFullYear() - 1}-01-01`, through: `${date.getFullYear() - 1}-12-31` }
  return { from: dateValue(first), through: today }
}
export function waterfallSteps(items: { label: string; value: string; total?: boolean }[]) {
  let running = 0
  return items.map(item => {
    const from = item.total ? 0 : running, to = item.total ? Number(item.value) : running + Number(item.value)
    running = to
    return { ...item, from, to }
  })
}
