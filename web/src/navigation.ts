import { tr } from './i18n.ts'
import { BookOpen, CalendarDays, CircleCheck, House, KeyRound, Sparkles, Wallet } from '@lucide/vue'

export const navigation = [
  { path: 'assistant', get label() { return tr('智能助手') }, icon: Sparkles },
  { path: '', get label() { return tr('总览') }, icon: House },
  { path: 'calendar', get label() { return tr('日历') }, icon: CalendarDays },
  { path: 'todos', get label() { return tr('待办') }, icon: CircleCheck },
  { path: 'knowledge', get label() { return tr('知识库') }, icon: BookOpen },
  { path: 'finance', get label() { return tr('账本') }, icon: Wallet },
  { path: 'secrets', get label() { return tr('凭据') }, icon: KeyRound },
] as const

export type RecentConversation = { id: string; title: string }
