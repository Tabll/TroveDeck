<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { amountText, axisText, chartScale, type ChartPoint, type ChartSeries } from '../../analytics'
const props = withDefaults(defineProps<{ points: ChartPoint[]; series: ChartSeries[]; label: string; currency: string; mode?: 'bar' | 'line'; height?: number }>(), { mode: 'bar', height: 240 })
const root = ref<HTMLElement>(), width = ref(640), active = ref(0)
const hidden = ref<number[]>([])
const visibleIndices = computed(() => props.series.map((_, i) => i).filter(i => !hidden.value.includes(i)))
function toggle(index: number) { hidden.value = hidden.value.includes(index) ? hidden.value.filter(i => i !== index) : visibleIndices.value.length > 1 ? [...hidden.value, index] : hidden.value }
let observer: ResizeObserver | undefined
onMounted(() => { observer = new ResizeObserver(entries => { width.value = Math.max(240, entries[0].contentRect.width) }); if (root.value) observer.observe(root.value) })
onBeforeUnmount(() => observer?.disconnect())
watch(() => props.points, () => { active.value = Math.max(0, props.points.length - 1) }, { immediate: true })
const scale = computed(() => chartScale(props.points.flatMap(p => p.values.filter((_, i) => visibleIndices.value.includes(i)).map(Number)), props.mode === 'bar'))
const left = 45, top = 14, bottom = 32
const plotWidth = computed(() => width.value - left - 12)
const plotHeight = computed(() => props.height - top - bottom)
const step = computed(() => plotWidth.value / Math.max(1, props.points.length))
const barWidth = computed(() => Math.min(27, step.value * .72 / visibleIndices.value.length))
const x = (i: number) => left + (i + .5) * step.value
const y = (v: number) => top + (scale.value.max - v) / (scale.value.max - scale.value.min) * plotHeight.value
const path = (index: number) => props.points.map((p, i) => `${i ? 'L' : 'M'}${x(i)},${y(Number(p.values[index]))}`).join(' ')
const area = (index: number) => `${path(index)} L${x(props.points.length - 1)},${y(scale.value.min)} L${x(0)},${y(scale.value.min)} Z`
const labelStep = computed(() => props.points.length <= 6 ? 1 : Math.max(1, Math.ceil(props.points.length / Math.max(2, Math.floor(plotWidth.value / 90)))))
function selectAt(event: PointerEvent) { const rect = root.value!.getBoundingClientRect(); active.value = Math.max(0, Math.min(props.points.length - 1, Math.floor((event.clientX - rect.left - left) / step.value))) }
function key(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  active.value = event.key === 'Home' ? 0 : event.key === 'End' ? props.points.length - 1 : Math.max(0, Math.min(props.points.length - 1, active.value + (event.key === 'ArrowRight' ? 1 : -1)))
}
</script>
<template>
  <div ref="root" class="cartesian-chart">
    <div class="chart-legend"><button v-for="(s, i) in series" :key="s.label" type="button" :aria-label="tr('{0}：显示{1}', label, s.label)" :aria-pressed="visibleIndices.includes(i)" :class="{ 'series-hidden': hidden.includes(i) }" @click="toggle(i)"><i :style="{ background: s.color }"/>{{ s.label }}</button><span class="chart-unit">{{ currency }}</span></div>
    <svg :viewBox="`0 0 ${width} ${height}`" :height="height" role="group" tabindex="0" :aria-label="label + tr('，左右方向键查看，Home 和 End 跳到首尾')" @pointermove="selectAt" @keydown="key">
      <title>{{ label }}</title>
      <g v-for="tick in scale.ticks" :key="tick" class="chart-axis"><line :x1="left" :x2="width - 12" :y1="y(tick)" :y2="y(tick)" :class="{ 'chart-zero': tick === 0 }"/><text :x="left - 8" :y="y(tick) + 4" text-anchor="end">{{ axisText(tick) }}</text></g>
      <template v-if="mode === 'bar'"><g v-for="(p, i) in points" :key="p.label"><rect v-for="j in visibleIndices" :key="j" :x="x(i) + (visibleIndices.indexOf(j) - visibleIndices.length / 2) * barWidth" :y="Math.min(y(0), y(Number(p.values[j])))" :width="Math.max(.5, barWidth - 2)" :height="Math.abs(y(Number(p.values[j])) - y(0))" rx="2" :fill="series[j].color" :opacity="i === active ? 1 : .82"/></g></template>
      <template v-else><g v-for="j in visibleIndices" :key="j"><path v-if="visibleIndices.length === 1 && points.length > 1" :d="area(j)" :fill="series[j].color" opacity=".08"/><path :d="path(j)" fill="none" :stroke="series[j].color" stroke-width="2.5" stroke-linejoin="round"/><circle v-if="points[active]" :cx="x(active)" :cy="y(Number(points[active].values[j]))" r="4" :fill="series[j].color"/></g></template>
      <line v-if="points.length" :x1="x(active)" :x2="x(active)" :y1="top" :y2="height - bottom" class="chart-crosshair"/>
      <g class="chart-axis"><template v-for="(p, i) in points" :key="p.label"><text v-if="i % labelStep === 0 || points.length === 1" :x="x(i)" :y="height - 9" text-anchor="middle">{{ p.label }}</text></template></g>
    </svg>
    <div v-if="points[active]" class="chart-readout" aria-live="polite" aria-atomic="true"><strong>{{ points[active].label }}</strong><span v-for="(s, j) in series" :key="s.label"><i :style="{ background: s.color }"/>{{ s.label }} <b>{{ amountText(points[active].values[j], currency) }}</b></span></div>
  </div>
</template>
