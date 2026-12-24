import { shallowRef } from 'vue'
import shared from './locales/shared/interface.en.json' with { type: 'json' }

export const languages = [
  { code: 'zh-CN', name: '简体中文' },
  { code: 'en', name: 'English' },
] as const
export type Language = typeof languages[number]['code']
export const language = shallowRef<Language>('zh-CN')
export const normalizeLanguage = (value: unknown): Language => value === 'en' ? 'en' : 'zh-CN'

type Dictionary = Readonly<Record<string, string>>
// The bundled mobile editor needs only the shared keys. The web app adds its
// own catalog before displaying English. Neither client looks up arbitrary rendered text.
let english: Dictionary = shared
let service: Dictionary = {}
export function registerWebCopy(messages: Dictionary, notices: Dictionary) {
  english = { ...shared, ...messages }
  service = notices
}

// Exact matches only, for system notices, built-in tool descriptions and risks.
// Never pass message bodies, document titles, arguments or tool results here.
export function serviceText(source?: string | null): string {
  if (!source) return ''
  return language.value === 'en' && Object.hasOwn(service, source) ? service[source] : source
}

export function toolLabel(label?: string, name?: string): string {
  if (!label) return ''
  // Web tool labels append an administrator-defined connection name.
  if (name === 'web_search' || name === 'web_fetch') {
    const separator = label.indexOf(' · ')
    if (separator > 0) return serviceText(label.slice(0, separator)) + label.slice(separator)
  }
  return serviceText(label)
}

export function tr(source: string, ...values: unknown[]): string {
  let pattern = source
  if (language.value === 'en') {
    // Some counters have already been formatted with Intl.NumberFormat.
    const single = values[0] === 1 || values[0] === '1'
    const key = single && Object.hasOwn(english, source + '#one') ? source + '#one' : source
    if (Object.hasOwn(english, key)) pattern = english[key]
  }
  if (!values.length) return pattern
  // A single pass preserves literal braces and $ sequences in user content.
  return pattern.replace(/\{(\d+)\}/g, (token, index) => Number(index) < values.length ? String(values[index] ?? '') : token)
}

/** Keep stable API codes and translate labels on access, including in computed views. */
export function translatedLabels<K extends string>(sources: Record<K, string>): Record<K, string> {
  const labels = Object.create(null) as Record<K, string>
  for (const key of Object.keys(sources) as K[]) {
    Object.defineProperty(labels, key, { enumerable: true, get: () => tr(sources[key]) })
  }
  return labels
}
