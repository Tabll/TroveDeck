import { BookOpen, CalendarDays, CircleCheck, House, KeyRound, Sparkles, Wallet } from '@lucide/vue'

export const navigation = [
  { path: 'assistant', label: '智能助手', icon: Sparkles },
  { path: '', label: '总览', icon: House },
  { path: 'calendar', label: '日历', icon: CalendarDays },
  { path: 'todos', label: '待办', icon: CircleCheck },
  { path: 'knowledge', label: '知识库', icon: BookOpen },
  { path: 'finance', label: '账本', icon: Wallet },
  { path: 'secrets', label: '凭据', icon: KeyRound },
] as const

export type RecentConversation = { id: string; title: string }
