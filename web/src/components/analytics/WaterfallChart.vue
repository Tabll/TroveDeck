<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed } from 'vue'
import { amountText, chartScale, waterfallSteps } from '../../analytics'
const props = defineProps<{ items: { label: string; value: string; total?: boolean }[]; currency: string }>()
const steps = computed(() => waterfallSteps(props.items))
const scale = computed(() => chartScale(steps.value.flatMap(s => [s.from, s.to])))
const position = (v: number) => (v - scale.value.min) / (scale.value.max - scale.value.min) * 100
</script>
<template>
  <div class="waterfall-chart" role="img" :aria-label="tr('工资从应发到实发的分配，减项由右向左抵减，明细如下')"><div v-for="s in steps" :key="s.label" class="waterfall-row"><span>{{ s.label }}</span><div class="waterfall-track" aria-hidden="true"><i :class="{ 'waterfall-total': s.total, 'waterfall-negative': Number(s.value) < 0 }" :style="{ left: Math.min(position(s.from), position(s.to)) + '%', width: Math.abs(position(s.to) - position(s.from)) + '%' }"/><em :style="{ left: position(s.to) + '%' }"/></div><strong>{{ amountText(s.value, currency) }}</strong></div></div>
</template>
