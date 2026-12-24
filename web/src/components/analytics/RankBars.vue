<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed } from 'vue'
import { amountText, chartPalette } from '../../analytics'
const props = defineProps<{ items: { name: string; amount: string; detail?: string; id?: string }[]; currency: string; interactive?: boolean }>()
defineEmits<{ select: [id: string] }>()
const max = computed(() => Math.max(1, ...props.items.map(r => Math.abs(Number(r.amount)))))
const hasNegative = computed(() => props.items.some(r => Number(r.amount) < 0))
</script>
<template>
  <div class="rank-bars"><component :is="interactive ? 'button' : 'div'" v-for="(item, i) in items" :key="item.id || item.name" :type="interactive ? 'button' : undefined" class="rank-row" @click="interactive && item.id && $emit('select', item.id)"><span class="rank-index">{{ String(i + 1).padStart(2, '0') }}</span><div class="rank-main"><div class="rank-label"><span>{{ item.name }}<small v-if="item.detail">{{ item.detail }}</small></span><strong>{{ amountText(item.amount, currency) }}</strong></div><div class="rank-track" :class="{ 'rank-diverging': hasNegative }"><i :style="{ width: `${Math.abs(Number(item.amount)) / max * (hasNegative ? 50 : 100)}%`, left: hasNegative ? (Number(item.amount) < 0 ? 50 - Math.abs(Number(item.amount)) / max * 50 : 50) + '%' : '0', background: Number(item.amount) < 0 ? 'var(--chart-rose)' : chartPalette[i % chartPalette.length] }"/></div></div></component><p v-if="!items.length" class="chart-empty">{{ tr('本期暂无可展示的记录') }}</p></div>
</template>
