import { tr } from './i18n.ts'
import type { RouteLocationNormalized, RouteLocationRaw } from 'vue-router'

export const adminSections = [
  { id: 'members', get label() { return tr('用户与套餐') }, get description() { return tr('账户、用量与注册') } },
  { id: 'billing', get label() { return tr('订阅与账单') }, get description() { return tr('渠道、商品与支付记录') } },
  { id: 'assistant-config', get label() { return tr('智能助手') }, get description() { return tr('聊天模型与 MCP 工具') } },
  { id: 'web-tools', get label() { return tr('联网服务') }, get description() { return tr('搜索、抓取与次数记录') } },
  { id: 'speech-settings', get label() { return tr('语音识别') }, get description() { return tr('音频转文字与时长记录') } },
  { id: 'embedding-settings', get label() { return tr('检索模型') }, get description() { return tr('云端模型与索引迁移') } },
  { id: 'storage-config', get label() { return tr('存储与备份') }, get description() { return tr('原件、备份与对象存储') } },
] as const

export function activeAdminSection(hash: string) {
  return adminSections.find(item => '#' + item.id === hash)?.id || 'members'
}

// Preserve saved links to former administrator panels without redirecting
// personal preferences. The admin page and server endpoints enforce access.
export function redirectLegacyAdminSettings(to: Pick<RouteLocationNormalized, 'path' | 'hash' | 'query'>): RouteLocationRaw | undefined {
  if (to.path === '/settings' && adminSections.some(item => item.id !== 'members' && '#' + item.id === to.hash)) {
    return { path: '/admin', hash: to.hash, query: to.query, replace: true }
  }
}
