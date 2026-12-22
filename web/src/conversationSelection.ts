import { computed, ref } from 'vue'

export const MAX_CONVERSATION_SELECTION = 100
export type ConversationChoice = {id:string; title:string; archived:boolean; version:number; updated_at?:string}
export type ConversationOperation = 'archive'|'restore'|'delete'
export const conversationTarget = (item:ConversationChoice) => ({id:item.id, expected_version:item.version})

export function useConversationSelection() {
  const choices = ref<ConversationChoice[]>([])
  const ids = computed(() => new Set(choices.value.map(item => item.id)))
  function clear() { choices.value = [] }
  function toggle(item:ConversationChoice, checked:boolean, activeId?:string) {
    choices.value = choices.value.filter(chosen => chosen.id !== item.id)
    if (checked && item.id !== activeId && choices.value.length < MAX_CONVERSATION_SELECTION) choices.value.push({...item})
  }
  function selectLoaded(items:ConversationChoice[], checked:boolean, activeId?:string) {
    choices.value = checked ? items.filter(item => item.id !== activeId).slice(0, MAX_CONVERSATION_SELECTION).map(item => ({...item})) : []
  }
  function reconcile(items:ConversationChoice[], activeId?:string) {
    const current = new Map(items.map(item => [item.id,item]))
    const before = choices.value.length
    choices.value = choices.value.filter(chosen => {
      const next = current.get(chosen.id)
      return next && next.id !== activeId && next.version === chosen.version && next.title === chosen.title && next.archived === chosen.archived
    })
    return before - choices.value.length
  }
  return { choices, ids, clear, toggle, selectLoaded, reconcile }
}
