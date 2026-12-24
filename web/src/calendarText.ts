import { language, tr } from './i18n.ts'
import { pad } from './calendar.ts'

// Calendar labels only. Values sent to the API stay in ISO civil-date format.
const monthName = new Intl.DateTimeFormat('en', { month: 'short' })
const monthAndYear = new Intl.DateTimeFormat('en', { month: 'long', year: 'numeric' })

export function yearLabel(year: number) {
  const value = String(year).padStart(4, '0')
  return language.value === 'en' ? value : tr('{0} 年', value)
}

export function monthLabel(month: number) {
  return language.value === 'en' ? monthName.format(new Date(2000, month - 1, 1)) : tr('{0} 月', pad(month))
}

export function monthTitle(date: Date) {
  return language.value === 'en'
    ? monthAndYear.format(date)
    : tr('{0} 年 {1} 月', date.getFullYear(), pad(date.getMonth() + 1))
}

export function recurrenceLabel(repeat: string, interval: number) {
  switch (repeat) {
    case 'daily': return tr('每 {0} 天', interval)
    case 'weekly': return tr('每 {0} 周', interval)
    case 'monthly': return tr('每 {0} 个月', interval)
    default: return tr('仅一次')
  }
}
