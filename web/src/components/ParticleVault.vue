<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, Layers2, Pause, Play, RotateCcw } from '@lucide/vue'
import type { VaultModule } from '../publicHome/motion'
import type { VaultScene } from '../publicHome/particleScene'

const props = defineProps<{ selected: VaultModule | null; suspended?: boolean }>()
const stage = ref<HTMLElement>(), mount = ref<HTMLElement>()
const status = ref<'loading' | 'ready' | 'error'>('loading'), paused = ref(false), reduced = ref(false)
const playing = computed(() => !paused.value && !reduced.value && !props.suspended)
const label = computed(() => reduced.value ? tr('已减少动态效果') : paused.value ? tr('动画已暂停') : tr('自动展演'))
let scene: VaultScene | undefined, generation = 0, media: MediaQueryList | undefined
function syncMotion() { scene?.setMotion(playing.value, reduced.value) }
function syncPreference() { reduced.value = media?.matches || false; syncMotion() }
function failed() { status.value = 'error'; scene?.dispose(); scene = undefined }
async function load() {
  const current = ++generation
  status.value = 'loading'
  scene?.dispose(); scene = undefined
  try {
    // The renderer is never requested by authenticated pages, and uses no external CDN.
    const { createVaultScene } = await import('../publicHome/particleScene')
    if (current !== generation || !mount.value || !stage.value) return
    scene = createVaultScene(mount.value, stage.value, failed)
    scene.selectModule(props.selected)
    syncMotion()
    status.value = 'ready'
  } catch { if (current === generation) failed() }
}
function keydown(event: KeyboardEvent) {
  if (status.value !== 'ready') return
  const directions: Record<string, [number, number]> = { ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
  if (directions[event.key]) { event.preventDefault(); scene?.rotate(...directions[event.key]) }
  if (event.key === 'Home') { event.preventDefault(); scene?.resetView() }
}
function explore() {
  scene?.explore()
  stage.value?.scrollIntoView({behavior: reduced.value ? 'instant' : 'smooth', block: 'nearest'})
  stage.value?.focus({preventScroll: true})
}
defineExpose({ explore, resetView: () => scene?.resetView() })
watch(playing, syncMotion)
watch(() => props.selected, value => scene?.selectModule(value))
onMounted(() => {
  media = window.matchMedia('(prefers-reduced-motion: reduce)')
  syncPreference()
  media.addEventListener('change', syncPreference)
  void load()
})
onUnmounted(() => { generation++; media?.removeEventListener('change', syncPreference); scene?.dispose() })
</script>

<template>
  <section class="public-product" :aria-label="tr('交互式三维粒子保险库')">
    <div ref="stage" class="public-scene" :data-state="status" :data-motion="playing ? 'playing' : 'paused'" tabindex="0" role="group" :aria-label="tr('粒子保险库，自动展开知识、数据和财务内容')" aria-describedby="vault-interaction-help" @keydown="keydown">
      <div ref="mount" class="public-canvas"/>
      <div v-if="status !== 'ready'" class="public-scene-status" role="status">
        <Layers2 :size="34" :stroke-width="1" aria-hidden="true"/>
        <span>{{ status === 'loading' ? tr('正在准备你的空间') : tr('此设备暂时无法呈现三维场景') }}</span>
        <template v-if="status === 'error'"><small>{{ tr('你仍可登录并使用全部功能。') }}</small><UiButton type="button" class="public-quiet" @click="load">{{ tr('重试场景') }}</UiButton></template>
      </div>
      <p v-if="status === 'ready'" class="public-drag-hint" aria-hidden="true">{{ tr('拖动旋转') }}<span>·</span>{{ tr('滚轮缩放') }}</p>
      <span id="vault-interaction-help" class="sr-only">{{ tr('可拖动或使用方向键旋转，Home 键复位。下方按钮可控制视角及暂停动画。') }}</span>
    </div>
    <div class="public-scene-controls">
      <span class="public-motion-state">{{ status === 'ready' ? label : tr('你的私密空间') }}</span>
      <div class="public-view-controls" role="group" :aria-label="tr('视角与动画')">
        <UiButton type="button" :disabled="status !== 'ready'" :aria-label="tr('向左旋转')" :title="tr('向左旋转')" @click="scene?.rotate(1)"><ChevronLeft :size="15" aria-hidden="true"/></UiButton>
        <UiButton type="button" :disabled="status !== 'ready'" :aria-label="tr('向右旋转')" :title="tr('向右旋转')" @click="scene?.rotate(-1)"><ChevronRight :size="15" aria-hidden="true"/></UiButton>
        <UiButton type="button" :disabled="status !== 'ready'" :aria-label="tr('复位视角')" :title="tr('复位视角')" @click="scene?.resetView()"><RotateCcw :size="15" aria-hidden="true"/></UiButton>
        <UiButton v-if="!reduced" type="button" :disabled="status !== 'ready'" :aria-label="paused ? tr('继续自动展演') : tr('暂停自动展演')" :title="paused ? tr('继续自动展演') : tr('暂停自动展演')" :aria-pressed="paused" @click="paused = !paused"><component :is="paused ? Play : Pause" :size="15" aria-hidden="true"/></UiButton>
      </div>
    </div>
  </section>
</template>
