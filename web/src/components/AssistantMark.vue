<script setup lang="ts">
import { AudioLines, LayoutGrid, Orbit } from '@lucide/vue'
import type { Mark } from '../assistantAppearance'

withDefaults(defineProps<{ kind: Mark; active?: boolean; size?: number }>(),
  { size: 28 })
</script>

<template>
  <span class="agent-mark" :class="[kind, { active }]" aria-hidden="true">
    <component :is="{ bloom: LayoutGrid, orbit: Orbit, wave: AudioLines }[kind]" :size="size" />
  </span>
</template>

<style>
.agent-mark { display:inline-flex; color:var(--accent); align-items:center; justify-content:center; flex:none }
.agent-mark svg { overflow:visible }
.agent-mark svg > * { transform-origin: center; transform-box:fill-box }
.agent-mark.bloom svg > * { fill: currentColor; fill-opacity: .13 }
.agent-mark.bloom svg > :nth-child(2) { fill-opacity: .68 }
.agent-mark.bloom.active svg { animation: assistant-quarter-turn 2.8s var(--out) infinite }
.agent-mark.bloom.active svg > * { animation: assistant-petal 2.8s ease-in-out infinite }
.agent-mark.bloom.active svg > :nth-child(2) { animation-delay: .2s }
.agent-mark.bloom.active svg > :nth-child(3) { animation-delay: .4s }
.agent-mark.bloom.active svg > :nth-child(4) { animation-delay: .6s }
.agent-mark.orbit.active svg { animation: assistant-turn 2.8s linear infinite }
.agent-mark.orbit.active circle:first-of-type { animation: assistant-bloom 1.4s ease-in-out infinite }
.agent-mark.wave.active svg > * { animation: assistant-wave .95s ease-in-out infinite }
.agent-mark.wave.active svg > :nth-child(2) { animation-delay:-.17s }
.agent-mark.wave.active svg > :nth-child(3) { animation-delay:-.34s }
.agent-mark.wave.active svg > :nth-child(4) { animation-delay:-.51s }
.agent-mark.wave.active svg > :nth-child(5) { animation-delay:-.68s }
.agent-mark.wave.active svg > :nth-child(6) { animation-delay:-.85s }
@keyframes assistant-quarter-turn {
  0%, 57% { transform: rotate(0) scale(1) }
  68% { transform: rotate(8deg) scale(.83) }
  94%,100% { transform: rotate(90deg) scale(1) }
}
@keyframes assistant-petal {
  0%, 38%, 100% { transform: scale(.94); fill-opacity: .12; opacity: .75 }
  15% { transform: scale(1.07); fill-opacity: .95; opacity: 1 }
}
@keyframes assistant-turn { to { transform:rotate(360deg) } }
@keyframes assistant-bloom { 0%,100% { opacity:.42; transform:scale(.68) } 42% { opacity:1; transform:scale(1.17) } }
@keyframes assistant-wave { 0%,100% { transform:scaleY(.5) } 47% { transform:scaleY(1.23) } }
@media (prefers-reduced-motion: reduce) {
  .agent-mark svg, .agent-mark svg > * { animation: none !important }
}
</style>
