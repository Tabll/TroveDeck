// Calendar dates are civil dates, never UTC instants. Noon avoids midnight DST boundaries.
export const pad = (value: number) => String(value).padStart(2, '0')
export function dateValue(date: Date) { return `${String(date.getFullYear()).padStart(4, '0')}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` }
export function parseDate(value: string): Date | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null
  const [year, month, day] = value.split('-').map(Number)
  if (year < 1 || year > 9999) return null
  const date = new Date(2000, 0, 1, 12)
  date.setFullYear(year, month - 1, day)
  return dateValue(date) === value ? date : null
}
export function monthDays(year: number, month: number) {
  const first = new Date(2000, 0, 1, 12)
  first.setFullYear(year, month, 1)
  const start = new Date(first)
  start.setDate(1 - (first.getDay() + 6) % 7)
  return Array.from({ length: 42 }, (_, index) => { const date = new Date(start); date.setDate(start.getDate() + index); return { value: dateValue(date), day: date.getDate(), outside: date.getMonth() !== month } })
}
export function shiftMonth(year: number, month: number, delta: number) {
  const date = new Date(2000, 0, 1, 12)
  date.setFullYear(year, month + delta, 1)
  return { year: Math.max(1, Math.min(9999, date.getFullYear())), month: date.getMonth() }
}
export function normalizeDateInput(value: string, withTime = false): string | null {
  const parts = value.trim().split(/[T ]/)
  if (!parseDate(parts[0])) return null
  if (!withTime) return parts.length === 1 ? parts[0] : null
  if (parts.length !== 2 || !/^\d{2}:\d{2}(:\d{2})?$/.test(parts[1])) return null
  const [h, m, s = 0] = parts[1].split(':').map(Number)
  if (h > 23 || m > 59 || s > 59) return null
  return `${parts[0]}T${pad(h)}:${pad(m)}:${pad(s)}`
}
