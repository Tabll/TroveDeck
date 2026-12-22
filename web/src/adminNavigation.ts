import type { RouteLocationNormalized, RouteLocationRaw } from 'vue-router'

export const adminSections = [
  { id: 'members', label: '用户与套餐', description: '账户、用量与注册' },
  { id: 'billing', label: '订阅与账单', description: '渠道、商品与支付记录' },
  { id: 'assistant-config', label: '智能助手', description: '聊天模型与 MCP 工具' },
  { id: 'web-tools', label: '联网服务', description: '搜索、抓取与次数记录' },
  { id: 'speech-settings', label: '语音识别', description: '音频转文字与时长记录' },
  { id: 'embedding-settings', label: '检索模型', description: '云端模型与索引迁移' },
  { id: 'storage-config', label: '存储与备份', description: '原件、备份与对象存储' },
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
