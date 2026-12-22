<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, provide, ref, useId, watch } from 'vue'
import { popoverKey } from './context'
const props = withDefaults(defineProps<{ open: boolean; anchor?: HTMLElement | null; width?: number; focusPanel?: boolean; side?: 'auto' | 'top'; align?: 'start' | 'end' }>(), { width: 280, side: 'auto', align: 'start' })
const emit = defineEmits<{ close: [] }>()
const id = useId(), chain = [...inject(popoverKey, []), id]
provide(popoverKey, chain)
const panel = ref<HTMLElement>(), target = ref<HTMLElement>(), style = ref<Record<string, string>>({ visibility: 'hidden' })
const resize = new ResizeObserver(() => position())
watch(panel, (current, previous) => { if (previous) resize.unobserve(previous); if (current) resize.observe(current) })
const parentChain = computed(() => chain.join(' '))
function position() {
  if (!props.anchor || !panel.value) return
  const a = props.anchor.getBoundingClientRect(), viewport = window.visualViewport
  const vw = viewport?.width || window.innerWidth, vh = viewport?.height || window.innerHeight
  const ox = viewport?.offsetLeft || 0, oy = viewport?.offsetTop || 0
  const width = Math.min(Math.max(props.width, a.width), vw - 24)
  const height = Math.min(panel.value.scrollHeight, vh - 24)
  const below = a.bottom + 8, above = a.top - height - 8
  const top = props.side === 'top' && above >= oy + 12 ? above : below + height <= oy + vh - 12 ? below : above >= oy + 12 ? above : Math.max(oy + 12, oy + (vh - height) / 2)
  const left = props.align === 'end' ? a.right - width : a.left
  style.value = { width: `${width}px`, left: `${Math.max(ox + 12, Math.min(left, ox + vw - width - 12))}px`, top: `${top}px`, maxHeight: `${vh - 24}px` }
}
function outside(event: PointerEvent) {
  if (!props.open || props.anchor?.contains(event.target as Node)) return
  if (event.composedPath().some(el => el instanceof HTMLElement && el.dataset.popoverChain?.split(' ').includes(id))) return
  emit('close')
}
function keys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.stopPropagation(); event.preventDefault(); emit('close'); props.anchor?.focus() }
  if (event.key === 'Tab' && props.focusPanel && panel.value) {
    const nodes = [...panel.value.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),[tabindex="0"]')].filter(el => el.getClientRects().length)
    if (event.shiftKey && document.activeElement === nodes[0]) { event.preventDefault(); nodes.at(-1)?.focus() }
    else if (!event.shiftKey && document.activeElement === nodes.at(-1)) { event.preventDefault(); nodes[0]?.focus() }
  }
}
watch(() => props.open, async open => {
  if (!open) return
  // Keeping popovers inside the active modal preserves its inert/focus boundary.
  target.value = props.anchor?.closest<HTMLElement>('[role="dialog"]') || document.body
  style.value = { visibility: 'hidden' }
  await nextTick(); position(); await nextTick()
  if (props.focusPanel) panel.value?.querySelector<HTMLElement>('[data-initial-focus]')?.focus()
})
document.addEventListener('pointerdown', outside, true)
window.addEventListener('resize', position)
window.addEventListener('scroll', position, true)
window.visualViewport?.addEventListener('resize', position)
window.visualViewport?.addEventListener('scroll', position)
onBeforeUnmount(() => {
  resize.disconnect()
  document.removeEventListener('pointerdown', outside, true)
  window.removeEventListener('resize', position); window.removeEventListener('scroll', position, true)
  window.visualViewport?.removeEventListener('resize', position)
  window.visualViewport?.removeEventListener('scroll', position)
})
</script>

<template>
  <Teleport v-if="open && target" :to="target">
    <div ref="panel" class="ui-popover" :style="style" :data-popover-chain="parentChain" @keydown="keys"><slot/></div>
  </Teleport>
</template>
