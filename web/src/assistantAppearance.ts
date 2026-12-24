export type Layout = 'flow' | 'desk' | 'quiet'
export const marks = [
  { id: 'bloom', name: '绽放' }, { id: 'orbit', name: '星轨' }, { id: 'wave', name: '声波' },
] as const
export type Mark = (typeof marks)[number]['id']
export const layouts: { id: Layout; name: string; hint: string }[] = [
  { id: 'flow', name: '对话', hint: '松绿 · 时间线与行内确认' },
  { id: 'desk', name: '分栏', hint: '靛蓝 · 工具列表与成果对照' },
  { id: 'quiet', name: '专注', hint: '陶土 · 正文优先，按需查看工具' },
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
