import { computed, ref } from 'vue'

export interface DocumentChoice {
  id: string
  title: string
  library_id: string
  lifecycle_version: number
  content_hash: string
  trashed_at?: string | null
  purge_requested_at?: string | null
}

export const canSelectDocument = (document: DocumentChoice) => !document.purge_requested_at
export const lifecyclePayload = (document: DocumentChoice) => ({
  document_id: document.id,
  expected_version: document.lifecycle_version,
  expected_hash: document.content_hash,
})

export function useDocumentSelection() {
  const choices = ref<DocumentChoice[]>([])
  const ids = computed(() => new Set(choices.value.map(item => item.id)))
  function clear() { choices.value = [] }
  function toggle(document: DocumentChoice, checked: boolean) {
    choices.value = choices.value.filter(item => item.id !== document.id)
    if (checked && canSelectDocument(document)) choices.value.push({...document})
  }
  function selectPage(documents: DocumentChoice[], checked: boolean) {
    choices.value = checked ? documents.filter(canSelectDocument).map(item => ({...item})) : []
  }
  function reconcile(documents: DocumentChoice[]) {
    const current = new Map(documents.map(item => [item.id, item]))
    const previousCount = choices.value.length
    choices.value = choices.value.filter(chosen => {
      const next = current.get(chosen.id)
      // Never silently advance a selected item's version/hash after an external edit.
      return next && canSelectDocument(next) && next.library_id === chosen.library_id && next.title === chosen.title &&
        next.lifecycle_version === chosen.lifecycle_version && next.content_hash === chosen.content_hash &&
        Boolean(next.trashed_at) === Boolean(chosen.trashed_at)
    })
    return previousCount - choices.value.length
  }
  return { choices, ids, clear, toggle, selectPage, reconcile }
}
