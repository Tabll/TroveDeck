import { ref } from 'vue'
import { api } from './api'
import { useReadState } from './readState'

type Filters = Partial<Record<'operation' | 'state' | 'start' | 'end', string>>

// History pages use the filters that produced the visible rows. Editing a collapsed
// form must not silently change the results when refreshing or turning a page.
export function useUsageHistory(endpoint: () => string, ownerId?: () => string | undefined) {
  const { state, run } = useReadState()
  const data = ref<any>(null)
  const heading = ref<HTMLElement | null>(null)
  const offset = ref(0)
  const applied = ref(0)
  let active: Filters = {}
  let requested = { offset: 0, filters: active }

  function load(next = offset.value, filters = active) {
    const query = new URLSearchParams({ offset: String(next) })
    const owner = ownerId?.()
    if (owner) query.set('owner_id', owner)
    const selected = Object.entries(filters).filter(([, value]) => value)
    for (const [key, value] of selected) query.set(key, value)
    requested = { offset: next, filters }
    return run(() => api(endpoint() + '?' + query), result => {
      data.value = result
      offset.value = next
      active = filters
      applied.value = selected.length
    })
  }

  function retry() { return load(requested.offset, requested.filters) }
  function page(next: number) {
    heading.value?.focus({ preventScroll: true })
    heading.value?.scrollIntoView({ block: 'start' })
    return load(next)
  }
  return { state, data, offset, applied, heading, load, retry, page }
}
