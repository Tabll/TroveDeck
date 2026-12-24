import { tr } from './i18n.ts'
export type Layout = 'flow' | 'desk' | 'quiet'
export const marks = [
  { id: 'bloom', get name() { return tr('绽放') } }, { id: 'orbit', get name() { return tr('星轨') } }, { id: 'wave', get name() { return tr('声波') } },
] as const
export type Mark = (typeof marks)[number]['id']
export const layouts: { id: Layout; name: string; hint: string }[] = [
  { id: 'flow', get name() { return tr('对话') }, get hint() { return tr('松绿 · 时间线与行内确认') } },
  { id: 'desk', get name() { return tr('分栏') }, get hint() { return tr('靛蓝 · 工具列表与成果对照') } },
  { id: 'quiet', get name() { return tr('专注') }, get hint() { return tr('陶土 · 正文优先，按需查看工具') } },
]

export type Appearance = {
  layout: Layout
  mark: Mark
  reduced: boolean
  collapsed: boolean
}

export function appearanceFrom(value: unknown): Appearance {
  const input = (value ?? {}) as Partial<Appearance>
  return {
    layout: layouts.find(item => item.id === input.layout)?.id ?? 'flow',
    mark: marks.find(item => item.id === input.mark)?.id ?? 'bloom',
    reduced: input.reduced === true,
    collapsed: input.collapsed === true,
  }
}

// Only visual choices live on this device. Conversation data stays in the account.
export function readAppearance(owner: string): Appearance {
  try {
    return appearanceFrom(JSON.parse(localStorage.getItem('trovedeck.ui.' + owner) ?? '{}'))
  } catch { return appearanceFrom(null) }
}

export function saveAppearance(owner: string, appearance: Appearance) {
  try { localStorage.setItem('trovedeck.ui.' + owner, JSON.stringify(appearanceFrom(appearance))) }
  catch { /* In private browsing, retain the current in-memory choices. */ }
}
