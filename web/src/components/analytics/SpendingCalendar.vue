<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import { ArrowUpRight, ChevronLeft, ChevronRight } from '@lucide/vue'
import { monthDays } from '../../calendar'
import { amountText, axisText, heatLevel, shiftDate, type FlowPoint } from '../../analytics'
const props = defineProps<{ days: FlowPoint[]; currency: string }>()
defineEmits<{ select: [date: string] }>()
const month = ref(''), selected = ref(''), id = useId()
const months = computed(() => [...new Set(props.days.map(d => d.date.slice(0, 7)))])
const rows = computed(() => new Map(props.days.map(d => [d.date, d])))
watch(() => props.days, () => {
  if (!months.value.includes(month.value)) month.value = months.value.at(-1) || ''
  selected.value = props.days.filter(d => d.date.startsWith(month.value)).at(-1)?.date || ''
}, { immediate: true })
const cells = computed(() => month.value ? monthDays(Number(month.value.slice(0, 4)), Number(month.value.slice(5)) - 1) : [])
const positives = computed(() => props.days.map(d => Number(d.spending)).filter(n => n > 0))
const level = (day: string) => heatLevel(Number(rows.value.get(day)?.spending || 0), positives.value)
function navigate(delta: number) { month.value = months.value[months.value.indexOf(month.value) + delta]; selected.value = props.days.find(d => d.date.startsWith(month.value))?.date || '' }
async function key(event: KeyboardEvent, date: string) {
  const delta = ({ ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 } as Record<string, number>)[event.key]
  if (delta === undefined) return
  event.preventDefault()
  const next = shiftDate(date, delta)
  if (!rows.value.has(next)) return
  selected.value = next; month.value = next.slice(0, 7)
  await nextTick(); document.getElementById(`${id}-${next}`)?.focus()
}
const current = computed(() => rows.value.get(selected.value))
</script>
<template>
  <div class="spending-calendar">
    <div class="spending-month"><UiButton class="icon-button" aria-label="查看上个月消费" :disabled="months.indexOf(month) <= 0" @click="navigate(-1)"><ChevronLeft :size="17"/></UiButton><UiSelect v-model="month" aria-label="消费日历月份" :options="months.map(m => ({ value: m, label: m }))" @change="selected = days.find(d => d.date.startsWith(month))?.date || ''"/><UiButton class="icon-button" aria-label="查看下个月消费" :disabled="months.indexOf(month) >= months.length - 1" @click="navigate(1)"><ChevronRight :size="17"/></UiButton></div>
    <div class="spending-weekdays" aria-hidden="true"><span v-for="d in ['一','二','三','四','五','六','日']" :key="d">{{ d }}</span></div>
    <div class="spending-grid" role="group" aria-label="每日支出发生额，方向键选择日期"><button v-for="d in cells" :key="d.value" :id="`${id}-${d.value}`" type="button" :disabled="d.outside || !rows.has(d.value)" :tabindex="selected === d.value ? 0 : -1" :class="['heat-' + (d.outside ? 0 : level(d.value)), { 'is-outside': d.outside || !rows.has(d.value) }]" :aria-pressed="selected === d.value" :aria-label="`${d.value}，支出发生额 ${amountText(rows.get(d.value)?.spending || '0', currency)}`" @click="selected = d.value" @focus="selected = d.value" @keydown="key($event, d.value)"><span>{{ d.day }}</span><small>{{ !d.outside && rows.has(d.value) && Number(rows.get(d.value)!.spending) > 0 ? axisText(Number(rows.get(d.value)!.spending)) : '·' }}</small></button></div>
    <div class="heat-legend"><span>少</span><i v-for="n in 5" :key="n" :class="'heat-' + (n - 1)"/><span>多</span><small>按所选期间相对金额</small></div>
    <div v-if="current" class="calendar-readout"><div><strong>{{ current.date }}</strong><p>发生 {{ amountText(current.spending, currency) }} · 抵减 {{ amountText(current.credits, currency) }}</p></div><UiButton class="icon-button" :aria-label="`查看 ${current.date} 的记录`" @click="$emit('select', current.date)"><ArrowUpRight :size="18"/></UiButton></div>
  </div>
</template>
