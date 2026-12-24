import { shallowRef, watch } from 'vue'
import { language, normalizeLanguage, registerWebCopy, type Language } from './i18n.ts'

const preference = 'trove.interface.language'
export const loadingLanguage = shallowRef(false)
export const languageLoadFailed = shallowRef(false)
let loaded = false
let change = 0

async function apply(value: Language, persist: boolean) {
  // A newer choice (including another tab's) wins over a slow first load.
  const ticket = ++change
  loadingLanguage.value = value === 'en' && !loaded
  languageLoadFailed.value = false
  if (loadingLanguage.value) {
    // A stalled chunk must not leave a returning visitor on an empty page at startup.
    let timer: number | undefined
    try {
      const { messages, notices } = await Promise.race([
        import('./locales/english.ts'),
        new Promise<never>((_, reject) => {
          timer = window.setTimeout(() => reject(new Error('English catalog timeout')), 8000)
        }),
      ])
      registerWebCopy(messages, notices)
      loaded = true
    } catch {
      if (ticket === change) languageLoadFailed.value = true
      return
    } finally {
      window.clearTimeout(timer)
      if (ticket === change) loadingLanguage.value = false
    }
  }
  if (ticket !== change) return
  language.value = value
  if (persist) {
    try { window.localStorage.setItem(preference, value) }
    catch { /* Storage can be blocked. The selection still works in this tab. */ }
  }
}

export const selectLanguage = (value: Language) => apply(value, true)

export async function installLanguage() {
  let saved: Language = 'zh-CN'
  try { saved = normalizeLanguage(window.localStorage.getItem(preference)) }
  catch { /* The default needs no storage access. */ }
  const stop = watch(language, code => {
    document.documentElement.lang = code
  }, { immediate: true, flush: 'sync' })
  function sync(event: StorageEvent) {
    if (event.key === null || event.key === preference) void apply(normalizeLanguage(event.newValue), false)
  }
  window.addEventListener('storage', sync)
  await apply(saved, false)
  return () => { change++; stop(); window.removeEventListener('storage', sync) }
}
