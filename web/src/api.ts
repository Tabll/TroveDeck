import { tr, serviceText, language } from './i18n.ts'
import { reactive } from 'vue'
import { formatTimestamp } from './datetime'
import { retainNewerAppearance, type ThemeMode } from './theme'
export const ui = reactive({ error: '', message: '', user: null as any, online: navigator.onLine, systemDark:false, themePreview:null as {userId:string;color:string;mode:ThemeMode}|null })
window.addEventListener('online', () => { ui.online = true })
window.addEventListener('offline', () => { ui.online = false })
const pending = new Map<string, string>()
export async function api(path: string, options: RequestInit = {}) {
  const csrf = document.cookie.split('; ').find(x => x.startsWith('kc_csrf='))?.split('=')[1] || ''
  const response = await fetch('/api/v1/' + path, {
    ...options, credentials: 'same-origin', cache: 'no-store',
    headers: { ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), 'X-CSRF-Token': csrf, ...options.headers },
  })
  const data = await response.json()
  if (!response.ok) {
    if (response.status === 401) ui.user = null
    const labels:Record<string,string> = {username:tr('登录用户名'),display_name:tr('显示名称'),avatar_icon:tr('头像图标'),avatar_color:tr('头像配色'),amount:tr('金额'),business_date:tr('日期'),currency:tr('币种'),account_id:tr('资金账户'),kind:tr('类型'),counter_account_id:tr('转入账户'),target_amount:tr('转入金额'),title:tr('标题'),name:tr('名称'),password:tr('密码'),new_password:tr('新密码')}
    const fields = data.error?.fields?.map((x:any)=>labels[x.field]).filter(Boolean).join(language.value === 'en' ? ', ' : '、')
    const message = serviceText(data.error?.message) || tr('请求未完成')
    const error = new Error(fields ? tr('{0}：{1}', message, fields) : message) as Error & { status: number; code?: string }
    error.status = response.status
    error.code = data.error?.code
    throw error
  }
  // A slower identity refresh must not roll back a theme that was just saved.
  return path === 'auth/me' ? retainNewerAppearance(ui.user, data) : data
}
export const query = (name: string, params: object = {}) => {
  if (name === 'kb_search' || (name === 'kb_list_documents' && 'query' in params && params.query)) {
    return previewQuery(name, params)
  }
  return api('query/' + name + '?params=' + encodeURIComponent(JSON.stringify(params)))
}
export const previewQuery = (name: string, params: object) => api('query/' + name, { method: 'POST', body: JSON.stringify(params) })
export async function command(name: string, payload: object) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(name + JSON.stringify(payload)))
  const fingerprint = Array.from(new Uint8Array(hash), x => x.toString(16).padStart(2, '0')).join('')
  let key = pending.get(fingerprint)
  if (!key) { key = crypto.randomUUID(); if (pending.size > 100) pending.clear(); pending.set(fingerprint, key) }
  try {
    const result = await api('commands/' + name, { method: 'POST', body: JSON.stringify(payload), headers: { 'Idempotency-Key': key } })
    pending.delete(fingerprint)
    return result
  } catch (error: any) {
    if (error.status && error.status < 500) pending.delete(fingerprint)
    throw error
  }
}
export async function attempt(fn: () => Promise<any>, success = '') {
  ui.error = ''; ui.message = ''
  try { const result = await fn(); if (success) ui.message = success; return result }
  catch (e: any) { ui.error = e.message === 'Failed to fetch' ? tr('网络未连接，操作尚未确认保存。恢复连接后可重试。') : e.message; return undefined }
}
export function dateText(value: string | null | undefined) { return formatTimestamp(value, ui.user?.timezone || 'Asia/Shanghai') }
export function today() { return new Intl.DateTimeFormat('en-CA', { timeZone: ui.user?.timezone || 'Asia/Shanghai' }).format(new Date()) }
export const moneyText = (value: string, currency = 'CNY') => `${currency === 'CNY' ? '¥' : currency} ${value}`
// Keep uncertain assistant configuration writes idempotent across a retry in this page.
export async function assistantMutation(path: string, payload: object, method = 'POST') {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(method + path + JSON.stringify(payload)))
  const signature = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('')
  let key = pending.get(signature)
  if (!key) { key = crypto.randomUUID(); pending.set(signature, key) }
  try {
    const result = await api('assistant/' + path, {method, body:JSON.stringify(payload), headers:{'Idempotency-Key':key}})
    pending.delete(signature)
    return result
  } catch (error:any) {
    if (error.status && error.status < 500) pending.delete(signature)
    throw error
  }
}
