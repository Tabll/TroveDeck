import { tr, translatedLabels } from './i18n.ts'
import { dateValue, monthDays, parseDate } from './calendar.ts'

export type CalendarView = 'month' | 'week' | 'agenda'
export type EventSource = 'event' | 'todo' | 'finance' | 'salary'
export interface CalendarEvent {
  id: string; title: string; source: EventSource; day: string; start_at: string | null;
  original_start?: string; end_at?: string; all_day?: boolean; state: string; color: string;
  salary_id?: string; schedule_id?: string; source_id?: string; run_id?: string; amount?: string; currency?: string;
  kind?: string; location?: string;
}
export const sourceLabels: Record<EventSource, string> = translatedLabels({ event: '日程', todo: '待办', finance: '账本', salary: '工资' })
export const stateLabels: Record<string, string> = translatedLabels({ todo: '待处理', doing: '进行中', planned: '预计执行', event: '日程', success: '已执行', failed: '执行失败', skipped: '已跳过', reversed: '已冲销', posted: '已记账', done: '已完成', canceled: '已取消', pending: '待处理', confirmed: '已入账', in_progress: '进行中', blocked: '受阻' })
export function eventStateLabel(event: CalendarEvent) { return event.source === 'salary' && event.state === 'pending' ? tr('待确认') : stateLabels[event.state] || event.state }
export function addDays(value: string, count: number) { const d = parseDate(value)!; d.setDate(d.getDate() + count); return dateValue(d) }
export function viewDays(selected: string, view: CalendarView) {
  const d = parseDate(selected)!
  if (view !== 'week') return monthDays(d.getFullYear(), d.getMonth())
  const start = addDays(selected, -((d.getDay() + 6) % 7))
  return Array.from({ length: 7 }, (_, i) => { const value = addDays(start, i); return { value, day: parseDate(value)!.getDate(), outside: false } })
}
export function shiftSelection(value: string, delta: number, view: CalendarView) {
  if (view === 'week') return addDays(value, delta * 7)
  const d = parseDate(value)!, day = d.getDate()
  d.setDate(1); d.setMonth(d.getMonth() + delta)
  const last = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()
  d.setDate(Math.min(day, last)); return dateValue(d)
}
export function eventsOnDay(events: CalendarEvent[], day: string, timezone: string) {
  const civil = (instant: string) => new Intl.DateTimeFormat('en-CA', { timeZone: timezone }).format(new Date(instant))
  return events.filter(e => e.day === day || (e.source === 'event' && e.state === 'event' && !e.all_day && e.end_at && e.day < day && civil(new Date(Date.parse(e.end_at) - 1).toISOString()) >= day))
}

// Definitions cross the API as JSON; clone reactive proxies into an independent edit draft.
export function cloneDefinition<T>(value: T): T { return JSON.parse(JSON.stringify(value)) }
