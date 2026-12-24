<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, ref, watch } from 'vue'
import { amountText, chartPalette } from '../../analytics'
const props = defineProps<{ items: { name: string; amount: string }[]; total: string; currency: string; label: string }>()
const active = ref(-1), circumference = 2 * Math.PI * 78
watch(() => props.items, () => { active.value = -1 })
const slices = computed(() => {
  const denominator = Number(props.total); let offset = 0
  return props.items.filter(r => Number(r.amount) > 0).map((r, i) => {
    const ratio = denominator > 0 ? Number(r.amount) / denominator : 0
    const item = { ...r, ratio, offset, color: chartPalette[i % chartPalette.length] }; offset += ratio
    return item
  })
})
</script>
<template>
  <div class="donut-layout">
    <div class="donut-visual"><svg viewBox="0 0 210 210" role="img" :aria-label="label + tr('，各项数值见下方图例')"><title>{{ label }}</title><circle cx="105" cy="105" r="78" fill="none" class="donut-track" stroke-width="23"/><circle v-for="(s, i) in slices" :key="s.name" cx="105" cy="105" r="78" fill="none" stroke-width="23" :stroke="s.color" :stroke-dasharray="`${s.ratio * circumference} ${circumference}`" :stroke-dashoffset="-s.offset * circumference" transform="rotate(-90 105 105)" :opacity="active === -1 || active === i ? 1 : .3" @pointerenter="active = i" @pointerleave="active = -1"/></svg><div class="donut-center"><small>{{ active < 0 ? label : slices[active]?.name }}</small><strong>{{ amountText(active < 0 ? total : slices[active]?.amount || '0') }}</strong><span>{{ currency }}</span></div></div>
    <div class="donut-legend"><button v-for="(s, i) in slices" :key="s.name" type="button" :class="{ 'is-active': active === i }" @pointerenter="active = i" @pointerleave="active = -1" @focus="active = i" @blur="active = -1" @click="active = i"><i :style="{ background: s.color }"/><span>{{ s.name }}</span><small>{{ (s.ratio * 100).toFixed(1) }}%</small><b>{{ amountText(s.amount) }}</b></button><p v-if="!slices.length" class="chart-empty">{{ tr('本期没有正向发生额') }}</p></div>
  </div>
</template>
