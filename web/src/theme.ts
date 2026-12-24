import { tr } from './i18n.ts'
/** Pure color conversion and semantic palette generation. No CSS is accepted from the API. */
export const defaultThemeColor = '#2d624c'
export type ThemeMode = 'light' | 'dark' | 'system'
export function normalizeThemeMode(value: unknown): ThemeMode {
  return value === 'dark' || value === 'system' ? value : 'light'
}
export function resolvedThemeMode(value: unknown, systemDark: boolean): 'light' | 'dark' {
  const mode = normalizeThemeMode(value)
  return mode === 'system' ? systemDark ? 'dark' : 'light' : mode
}
export function watchSystemTheme(update: (dark: boolean) => void, media = window.matchMedia('(prefers-color-scheme: dark)')) {
  const changed = () => update(media.matches)
  media.addEventListener('change', changed)
  changed()
  return () => media.removeEventListener('change', changed)
}
export const themePresets = [
  { value: defaultThemeColor, get label() { return tr('松绿') } }, { value: '#3b5ccc', get label() { return tr('靛蓝') } },
  { value: '#256b9a', get label() { return tr('海蓝') } }, { value: '#087e8b', get label() { return tr('青碧') } },
  { value: '#7656a6', get label() { return tr('暮紫') } }, { value: '#b04f70', get label() { return tr('玫瑰') } },
  { value: '#b16038', get label() { return tr('陶土') } }, { value: '#5b6472', get label() { return tr('岩灰') } },
]
export function normalizeThemeColor(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const text = value.trim()
  return /^#[\da-f]{6}$/i.test(text) ? text.toLowerCase() : null
}
function rgb(hex: string) { return [1, 3, 5].map(offset => parseInt(hex.slice(offset, offset + 2), 16)) }
function hex(values: number[]) { return '#' + values.map(value => Math.max(0, Math.min(255, Math.round(value))).toString(16).padStart(2, '0')).join('') }
function mix(color: string, other: string, amount: number) {
  const end = rgb(other)
  return hex(rgb(color).map((channel, index) => channel * (1 - amount) + end[index] * amount))
}
function luminance(color: string) {
  const linear = rgb(color).map(channel => { const s = channel / 255; return s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4 })
  return linear[0] * .2126 + linear[1] * .7152 + linear[2] * .0722
}
export function contrastRatio(a: string, b: string) {
  const x = luminance(a), y = luminance(b)
  return (Math.max(x, y) + .05) / (Math.min(x, y) + .05)
}
export function accessibleAccent(value: string) {
  const color = normalizeThemeColor(value) || defaultThemeColor
  // Leave headroom for links on subtly tinted surfaces as well as white button labels.
  for (let step = 0; step <= 100; step++) {
    const candidate = mix(color, '#000000', step / 100)
    if (contrastRatio(candidate, '#ffffff') >= 5.2 && contrastRatio(candidate, mix(candidate, '#ffffff', .91)) >= 4.5) return candidate
  }
  return '#000000'
}
export function hexToHsl(color: string) {
  const [r, g, b] = rgb(normalizeThemeColor(color) || defaultThemeColor).map(x => x / 255)
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min, l = (max + min) / 2
  const h = !d ? 0 : max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4
  return { h: Math.round(h * 60) % 360, s: Math.round((d ? d / (1 - Math.abs(2 * l - 1)) : 0) * 100), l: Math.round(l * 100) }
}
export function hslToHex(h: number, s: number, l: number) {
  h = ((h % 360) + 360) % 360; s = Math.max(0, Math.min(100, s)) / 100; l = Math.max(0, Math.min(100, l)) / 100
  const a = s * Math.min(l, 1 - l)
  return hex([0, 8, 4].map(n => { const k = (n + h / 30) % 12; return 255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))) }))
}
function darkThemeTokens(value: unknown): Record<string, string> {
  const color = normalizeThemeColor(value) || defaultThemeColor
  // Tinted neutral surfaces keep arbitrary user colors from overwhelming the workspace.
  const base = mix(color, '#15181d', .96)
  const surface = mix(color, '#1d2127', .96)
  const selected = mix(color, '#2b3038', .9)
  let accent = color
  for (let step = 0; step <= 100; step++) {
    accent = mix(color, '#ffffff', step / 100)
    if (contrastRatio(accent, selected) >= 5.2) break
  }
  const light = (amount: number) => mix(accent, '#ffffff', amount)
  return {
    '--canvas': base, '--surface': surface, '--surface-soft': mix(color, '#191d23', .96),
    '--surface-hover': mix(color, '#252a32', .94), '--surface-selected': selected,
    '--text': '#e9edf2', '--text-secondary': '#c2c9d2', '--muted': '#adb7c4', '--placeholder': '#919dab',
    '--border': mix(color, '#343b45', .94), '--control-border': mix(accent, '#414b58', .9),
    '--control-hover': mix(accent, '#8a97a8', .6), '--control-focus': light(.25),
    '--accent': accent, '--accent-hover': light(.14), '--accent-pressed': light(.27), '--on-accent': '#111820',
    '--sidebar': mix(color, '#101419', .95), '--sidebar-text': '#c7cfd9', '--sidebar-muted': '#a0acba',
    '--sidebar-hover': mix(color, '#222a32', .92), '--sidebar-selected': selected,
    '--sidebar-border': mix(color, '#424e5c', .92), '--sidebar-on': '#edf2f8', '--sidebar-accent': light(.2),
    '--positive': '#9bd4ae', '--positive-soft': '#21372b', '--warning': '#e9c183', '--warning-soft': '#3c3020',
    '--danger': '#f1aaa2', '--danger-soft': '#3d292b', '--danger-border': '#885650', '--danger-hover': '#d79489',
    '--calendar-blue': '#a6c9e8', '--calendar-blue-soft': '#243343', '--calendar-rose': '#e4b2c3', '--calendar-rose-soft': '#3d2b36',
    '--avatar-violet': '#c8b5eb', '--avatar-violet-soft': '#332b44', '--avatar-slate': '#bdcbd7', '--avatar-slate-soft': '#2c3540',
    '--chart-sage': '#8cc7a3', '--chart-amber': '#d8b276', '--chart-blue': '#8bb8cf',
    '--chart-rose': '#d5a1b1', '--chart-violet': '#b6a4d6', '--chart-slate': '#a0b2ae',
    '--heat-1': '#26382e', '--heat-2': '#385740', '--heat-3': '#779e7a', '--heat-3-ink':'#111820', '--heat-4': '#83b58a',
    '--assistant-user-surface': selected, '--overlay': '#05090db3',
    '--shadow-composer': '0 3px 16px #0000001f', '--shadow-panel': '0 2px 4px #0000000f',
    '--shadow-popover': '0 12px 36px #00000040, 0 2px 8px #00000026', '--shadow-modal': '0 24px 96px #00000066',
  }
}
export function themeTokens(value: unknown, mode: 'light' | 'dark' = 'light'): Record<string, string> {
  if (mode === 'dark') return darkThemeTokens(value)
  const color = normalizeThemeColor(value)
  // The original preset value remains the server-side identifier for the default palette.
  if (!color || color === defaultThemeColor) return {}
  const accent = accessibleAccent(color)
  const light = (amount: number) => mix(accent, '#ffffff', amount)
  const dark = (amount: number) => mix(accent, '#000000', amount)
  return {
    '--canvas': light(.97), '--surface-soft': light(.982), '--surface-hover': light(.95), '--surface-selected': light(.91),
    '--text': mix(accent, '#171b22', .85), '--text-secondary': mix(accent, '#4b5563', .8),
    '--muted': mix(accent, '#59616b', .85), '--placeholder': mix(accent, '#67717d', .85),
    '--border': light(.86), '--control-border': light(.72), '--control-hover': light(.28), '--control-focus': dark(.12),
    '--accent': accent, '--accent-hover': dark(.12), '--accent-pressed': dark(.24),
    '--sidebar': light(.979), '--sidebar-text': mix(accent, '#39414b', .8), '--sidebar-muted': mix(accent, '#555e66', .9),
    '--sidebar-hover': light(.945), '--sidebar-selected': light(.91), '--sidebar-border': light(.86),
    '--sidebar-on': mix(accent, '#171b22', .85), '--sidebar-accent': accent,
    '--assistant-user-surface': light(.97), '--overlay': dark(.55) + '4f',
    '--shadow-composer': `0 3px 16px ${dark(.55)}08`, '--shadow-panel': `0 2px 4px ${dark(.55)}03`,
    '--shadow-popover': `0 12px 36px ${dark(.55)}18, 0 2px 8px ${dark(.55)}0a`, '--shadow-modal': `0 24px 96px ${dark(.55)}29`,
  }
}
const managedTokens = [...new Set([...Object.keys(themeTokens('#3b5ccc')), ...Object.keys(themeTokens(defaultThemeColor, 'dark'))])]
export function applyThemeColor(value: unknown, root: HTMLElement = document.documentElement) {
  applyAppearance(value, 'light', false, root)
}
export function applyAppearance(value: unknown, mode: unknown, systemDark: boolean, root: HTMLElement = document.documentElement) {
  const resolved = resolvedThemeMode(mode, systemDark)
  const tokens = themeTokens(value, resolved)
  root.dataset.theme = resolved
  root.style.colorScheme = resolved
  for (const name of managedTokens) {
    if (tokens[name]) root.style.setProperty(name, tokens[name])
    else root.style.removeProperty(name)
  }
}
export function retainNewerAppearance(current: any, incoming: any) {
  if (current?.user_id === incoming.user_id && Number(current?.theme_version) > Number(incoming.theme_version)) {
    return { ...incoming, theme_color:current.theme_color, theme_mode:current.theme_mode, theme_version:current.theme_version }
  }
  return incoming
}
