import { onScopeDispose, ref } from 'vue'

export function useCopy() {
  const copied = ref(false)
  const failed = ref(false)
  let timer: number | undefined
  onScopeDispose(() => window.clearTimeout(timer))
  async function copy(text: string) {
    window.clearTimeout(timer)
    try {
      await navigator.clipboard.writeText(text)
      copied.value = true
      failed.value = false
    } catch {
      failed.value = true
      copied.value = false
    }
    timer = window.setTimeout(() => { copied.value = false; failed.value = false }, 2400)
  }
  return { copy, copied, failed }
}
