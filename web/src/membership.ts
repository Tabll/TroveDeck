import { tr, translatedLabels, language } from './i18n.ts'
export function quantity(value:number|null|undefined) { return value == null ? tr('不限') : new Intl.NumberFormat(language.value).format(value) }
export function bytes(value:number|null|undefined) {
  if(value == null) return tr('不限')
  if(value < 1024) return `${value} B`
  const unit=value>=1024**3?'GiB':value>=1024**2?'MiB':'KiB', scale=unit==='GiB'?1024**3:unit==='MiB'?1024**2:1024
  return `${new Intl.NumberFormat(language.value,{maximumFractionDigits:2}).format(value/scale)} ${unit}`
}
export function quotaPercent(used:number,limit:number|null) { return limit == null ? 0 : limit===0 ? (used>0?100:0) : Math.min(100,Math.max(0,used/limit*100)) }
export const usageLabels:Record<string,string>=translatedLabels({reserved:'调用中 · 预占',unknown:'待核对',settled:'已结算',adjusted:'已核对'})
export const actionLabels:Record<string,string>=translatedLabels({registered:'自主注册',grant:'开通 / 切换套餐',renew:'续期',revoke:'恢复免费套餐',disable:'停用账户',enable:'启用账户',speech_usage_adjusted:'核对语音时长',web_usage_adjusted:'核对联网次数',usage_reconciled:'核对 Token 用量',storage_reconciled:'校准文档空间',plan_saved:'修改套餐',registration_settings:'修改注册设置'})

// Admin-edited plan names and descriptions remain account data.
type Plan = { kind?: string; name: string; description?: string }
export function planName(plan: Plan, kind = plan.kind) {
  if (kind === 'free' && plan.name === '免费套餐') return tr('免费套餐')
  if (kind === 'legacy' && plan.name === '历史账户') return tr('历史账户权益')
  return plan.name
}

export function planDescription(plan: Plan) {
  if (plan.kind === 'free' && plan.description === '开始整理你的知识与计划') return tr('开始整理你的知识与计划')
  return plan.description
}
