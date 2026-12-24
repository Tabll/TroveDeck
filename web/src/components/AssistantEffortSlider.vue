<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ options: { value: string; label: string }[] }>()
const value = defineModel<string>({ required: true })
const slider = ref<HTMLElement>()
const index = computed(() => Math.max(0, props.options.findIndex(option => option.value === value.value)))
const last = computed(() => Math.max(0, props.options.length - 1))
const dragging = ref<number | null>(null)
const progress = computed(() => dragging.value ?? (last.value ? index.value / last.value : 0))
const peak = computed(() => {
 if (!last.value) return 0
 const t = Math.max(0, Math.min(1, (progress.value - .82) / .18))
 return t * t * (3 - 2 * t)
})
let pointer: number | null = null

// Keep the same full-width layers mounted: changing the reveal never resets their clocks.
const layers = [
 { duration: 17, delay: -11, opacity: .3, points: [[8,24,1.5],[26,68,2],[44,38,1.5],[61,77,1.5],[77,20,2],[94,54,1.5]] },
 { duration: 11, delay: -6, opacity: .48, points: [[4,72,2],[20,35,2.5],[38,59,2],[55,19,2],[73,76,2.5],[89,37,2]] },
 { duration: 7, delay: -4, opacity: .65, points: [[11,59,3],[31,23,2.5],[50,78,3.5],[68,45,3],[87,70,2.5]] },
]

function select(next: number) {
 const option = props.options[Math.max(0, Math.min(last.value, next))]
 if (option && value.value !== option.value) value.value = option.value
}
function move(event: PointerEvent) {
 if (event.pointerId !== pointer || !slider.value) return
 const bounds = slider.value.getBoundingClientRect()
 // Thumb centres are 19px from either edge (18px radius + the fixed 1px rail border).
 const travel = bounds.width - 38
 if (travel <= 0) return
 dragging.value = Math.max(0, Math.min(1, (event.clientX - bounds.left - 19) / travel))
 select(Math.round(dragging.value * last.value))
}
function start(event: PointerEvent) {
 if (pointer !== null || event.isPrimary === false || event.button !== 0 || !last.value) return
 event.preventDefault()
 slider.value?.focus({ preventScroll: true })
 pointer = event.pointerId
 slider.value?.setPointerCapture(pointer)
 move(event)
}
function finish() {
 const previous = pointer
 pointer = null
 dragging.value = null
 if (previous !== null && slider.value?.hasPointerCapture(previous)) slider.value.releasePointerCapture(previous)
}
function end(event: PointerEvent) {
 if (event.pointerId !== pointer) return
 if (event.type === 'pointerup') move(event)
 finish()
}
function key(event: KeyboardEvent) {
 const next: Record<string, number> = { ArrowRight: index.value + 1, ArrowUp: index.value + 1, ArrowLeft: index.value - 1, ArrowDown: index.value - 1, Home: 0, End: last.value }
 if (!(event.key in next)) return
 event.preventDefault()
 event.stopPropagation()
 finish()
 select(next[event.key])
}
watch(() => props.options.map(option => option.value).join('\0'), finish)
onMounted(() => window.addEventListener('blur', finish))
onBeforeUnmount(() => { finish(); window.removeEventListener('blur', finish) })
defineExpose({ focus: () => slider.value?.focus() })
</script>

<template>
 <div ref="slider" class="assistant-effort-slider" :class="{'is-dragging':dragging!==null}" :style="{'--effort-progress':progress,'--effort-peak':peak}" role="slider" tabindex="0" data-initial-focus :aria-label="tr('思考级别')" aria-orientation="horizontal" :aria-valuemin="0" :aria-valuemax="last" :aria-valuenow="index" :aria-valuetext="options[index]?.label" :aria-disabled="!last" @pointerdown="start" @pointermove="move" @pointerup="end" @pointercancel="end" @lostpointercapture="end" @keydown="key" @dragstart.prevent>
  <div class="assistant-effort-rail" aria-hidden="true">
   <div class="assistant-effort-fill">
    <div class="assistant-effort-gradient"/>
    <div v-for="(layer,depth) in layers" :key="depth" class="assistant-effort-stream" :style="{'--flow-duration':layer.duration+'s','--flow-delay':layer.delay+'s',opacity:layer.opacity}">
     <div v-for="copy in 2" :key="copy" class="assistant-effort-particle-tile">
      <i v-for="([x,y,size],point) in layer.points" :key="point" :style="{left:x+'%',top:y+'%',width:size+'px',height:size+'px'}"/>
     </div>
    </div>
   </div>
  </div>
  <div class="assistant-effort-travel" aria-hidden="true">
   <span v-for="(option,position) in options" :key="option.value" class="assistant-effort-stop" :class="{'is-past':position<=index}" :style="{left:(last?position/last*100:0)+'%'}"/>
   <span class="assistant-effort-thumb"/>
  </div>
 </div>
</template>
