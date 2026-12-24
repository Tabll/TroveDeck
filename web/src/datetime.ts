import { tr } from './i18n.ts'
// The custom wall-time editor uses the device zone, including the target instant's DST offset.
export function deviceDateTime(value: string, seconds = false) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) throw new Error(tr('截止时刻无效'))
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, seconds ? 19 : 16)
}

export function deviceDateTimeToISO(value: string, original?: string | null) {
  const seconds = value.length === 19
  // A repeated fall-back wall time has two instants. Editing another field keeps the original one.
  if (original && deviceDateTime(original, seconds) === value) return new Date(original).toISOString()
  const date = new Date(value)
  if (Number.isNaN(date.getTime()) || deviceDateTime(date.toISOString(), seconds) !== value) {
    throw new Error(tr('这个当地时刻无效，可能处于夏令时跳过的时段，请选择另一个时刻。'))
  }
  return date.toISOString()
}

export function formatTimestamp(value: string | null | undefined, timeZone = 'Asia/Shanghai') {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).formatToParts(date)
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find(part => part.type === type)?.value || ''
  return `${get('year').padStart(4, '0')}-${get('month')}-${get('day')} ${get('hour')}:${get('minute')}:${get('second')}`
}
