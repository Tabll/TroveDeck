<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, inject, nextTick, ref, useAttrs, useId, watch } from 'vue'
import { CalendarDays, Check, ChevronLeft, ChevronRight, Clock3, X } from '@lucide/vue'
import UiPopover from './UiPopover.vue'
import UiSelect from './UiSelect.vue'
import { fieldKey } from './context'
import { yearLabel, monthLabel } from '../../calendarText'
import { dateValue, monthDays, normalizeDateInput, pad, parseDate, shiftMonth } from '../../calendar'
defineOptions({ inheritAttrs: false })
const props = withDefaults(defineProps<{ withTime?: boolean; disabled?: boolean; required?: boolean; today?: string }>(), { withTime: false })
const model = defineModel<string | null>()
const emit = defineEmits<{ change: [value: string] }>()
const attrs = useAttrs(), field = inject(fieldKey, undefined), uid = useId()
const trigger = ref<HTMLButtonElement>(), opened = ref(false), error = ref(''), draft = ref(''), time = ref(['00', '00', '00'])
const year = ref(2026), month = ref(0), mode = ref<'days' | 'months' | 'years'>('days'), focused = ref('')
const calendar = computed(() => monthDays(year.value, month.value))
const currentDate = () => props.today || dateValue(new Date())
const controlId = computed(() => (attrs.id as string) || field?.controlId || uid)
const datePart = computed(() => draft.value.slice(0, 10))
watch(draft, value => {
  if (!props.withTime) return
  const normalized = normalizeDateInput(value, true)
  if (normalized) time.value = normalized.split('T')[1].split(':')
})
const yearStart = computed(() => Math.max(1, Math.min(9988, Math.floor(year.value / 12) * 12)))
const values = (count: number) => Array.from({ length: count }, (_, n) => ({ value: pad(n), label: pad(n) }))
const hours = values(24), minutes = values(60)
function open() {
  if (props.disabled) return
  draft.value = model.value?.replace('T', ' ') || ''
  time.value = (model.value?.split(/[T ]/)[1] || '00:00:00').split(':'); if (time.value.length < 3) time.value.push('00')
  const date = parseDate(datePart.value) || parseDate(currentDate()) || new Date()
  year.value = date.getFullYear(); month.value = date.getMonth(); focused.value = dateValue(date)
  error.value = ''; mode.value = 'days'; opened.value = true
}
function close() { opened.value = false }
function done(value: string) { model.value = value; error.value = ''; emit('change', value); close(); trigger.value?.focus() }
function commit() {
  const value = normalizeDateInput(draft.value, props.withTime)
  if (!value) { error.value = props.withTime ? tr('请输入有效的 YYYY-MM-DD HH:mm:ss') : tr('请输入有效的 YYYY-MM-DD'); return }
  done(value)
}
function pick(value: string) {
  if (!props.withTime) { done(value); return }
  draft.value = `${value} ${time.value.join(':')}`; focused.value = value; error.value = ''
}
function updateTime() { draft.value = `${parseDate(datePart.value) ? datePart.value : focused.value} ${time.value.join(':')}` }
function shift(delta: number) {
  if (mode.value === 'years') { year.value = Math.min(9999, Math.max(1, year.value + delta * 12)); return }
  if (mode.value === 'months') { year.value = Math.min(9999, Math.max(1, year.value + delta)); return }
  const next = shiftMonth(year.value, month.value, delta); year.value = next.year; month.value = next.month
}
async function moveDay(event: KeyboardEvent, value: string) {
  const amount = ({ ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 } as Record<string, number>)[event.key]
  const date = parseDate(value)
  if (!date) return
  if (amount !== undefined) date.setDate(date.getDate() + amount)
  else if (event.key === 'Home') date.setDate(date.getDate() - (date.getDay() + 6) % 7)
  else if (event.key === 'End') date.setDate(date.getDate() + 6 - (date.getDay() + 6) % 7)
  else if (event.key === 'PageUp' || event.key === 'PageDown') { date.setDate(1); date.setMonth(date.getMonth() + (event.key === 'PageUp' ? -1 : 1)) }
  else return
  event.preventDefault(); if (date.getFullYear() < 1 || date.getFullYear() > 9999) return
  focused.value = dateValue(date); year.value = date.getFullYear(); month.value = date.getMonth()
  await nextTick(); document.getElementById(`${uid}-${focused.value}`)?.focus()
}
function invalid(event: Event) { event.preventDefault(); error.value = tr('请选择有效日期'); trigger.value?.focus() }
function key(event: KeyboardEvent) {
  if (event.key === 'Escape' && opened.value) { event.stopPropagation(); event.preventDefault(); close() }
  if (event.key === 'ArrowDown') { event.preventDefault(); open() }
}
</script>

<template>
  <div class="ui-date-picker" :class="attrs.class" :style="attrs.style as any">
    <button ref="trigger" type="button" class="ui-control ui-date-trigger" :class="{ 'is-open': opened, 'is-placeholder': !model }" :id="controlId" :disabled="disabled" :aria-expanded="opened" :aria-controls="opened ? `${uid}-calendar` : undefined" :aria-label="attrs['aria-label'] as string" :aria-labelledby="attrs['aria-label'] ? undefined : field?.labelId" :aria-invalid="!!error || undefined" :aria-required="required || undefined" @click="opened ? close() : open()" @keydown="key"><span>{{ model ? model.replace('T', ' ').padEnd(withTime ? 19 : 10, ':00') : withTime ? tr('选择日期和时间') : tr('选择日期') }}</span><CalendarDays :size="16"/></button>
    <input v-if="required" class="validation-proxy" tabindex="-1" aria-hidden="true" :disabled="disabled" :value="model && normalizeDateInput(model, withTime) ? model : ''" required @invalid="invalid">
    <small v-if="error && !opened" class="field-error">{{ error }}</small>
    <UiPopover :open="opened" :anchor="trigger" :width="336" focus-panel @close="close">
      <section :id="`${uid}-calendar`" class="ui-calendar" :aria-label="withTime ? tr('日期与时间选择') : tr('日期选择')">
        <div class="calendar-input-row"><CalendarDays :size="15"/><input v-model="draft" class="ui-control" :aria-label="withTime ? tr('输入日期与时间') : tr('输入日期')" :placeholder="withTime ? 'YYYY-MM-DD HH:mm:ss' : 'YYYY-MM-DD'" @keydown.enter.prevent="commit"><button type="button" class="ui-button icon-button" data-dialog-close :aria-label="tr('关闭日期面板')" @click="close(); trigger?.focus()"><X :size="16"/></button></div>
        <div class="calendar-nav"><button type="button" class="ui-button icon-button" :aria-label="mode === 'days' ? tr('上个月') : tr('上一组年份')" @click="shift(-1)"><ChevronLeft :size="17"/></button><div class="calendar-title" aria-live="polite"><button type="button" class="ui-button" @click="mode = mode === 'years' ? 'days' : 'years'">{{ yearLabel(year) }}</button><button type="button" class="ui-button" @click="mode = mode === 'months' ? 'days' : 'months'">{{ monthLabel(month + 1) }}</button></div><button type="button" class="ui-button icon-button" :aria-label="mode === 'days' ? tr('下个月') : tr('下一组年份')" @click="shift(1)"><ChevronRight :size="17"/></button></div>
        <template v-if="mode === 'days'">
          <div class="calendar-weekdays" aria-hidden="true"><span v-for="day in [tr('一'),tr('二'),tr('三'),tr('四'),tr('五'),tr('六'),tr('日')]" :key="day">{{ day }}</span></div>
          <div class="calendar-grid" role="group" :aria-label="tr('选择日历日期')"><button v-for="day in calendar" :key="day.value" :id="`${uid}-${day.value}`" type="button" class="calendar-day" :class="{ 'is-outside': day.outside, 'is-selected': datePart === day.value, 'is-today': day.value === currentDate() }" :aria-label="day.value" :aria-pressed="datePart === day.value" :aria-current="day.value === currentDate() ? 'date' : undefined" :data-initial-focus="day.value === focused ? '' : undefined" :tabindex="day.value === focused ? 0 : -1" @focus="focused = day.value" @keydown="moveDay($event, day.value)" @click="pick(day.value)">{{ day.day }}</button></div>
        </template>
        <div v-else-if="mode === 'months'" class="calendar-periods"><button v-for="m in 12" :key="m" type="button" :class="{ 'is-selected': month === m - 1 }" @click="month = m - 1; mode = 'days'">{{ monthLabel(m) }}</button></div>
        <div v-else class="calendar-periods"><button v-for="y in 12" :key="y" type="button" :class="{ 'is-selected': year === yearStart + y - 1 }" @click="year = yearStart + y - 1; mode = 'months'">{{ String(yearStart + y - 1).padStart(4, '0') }}</button></div>
        <div v-if="withTime" class="calendar-time"><span><Clock3 :size="15"/>{{ tr('时间') }}</span><div class="calendar-time-controls"><UiSelect v-model="time[0]" :options="hours" :menu-width="72" :aria-label="tr('小时')" @change="updateTime"/><span>:</span><UiSelect v-model="time[1]" :options="minutes" :menu-width="72" :aria-label="tr('分钟')" @change="updateTime"/><span>:</span><UiSelect v-model="time[2]" :options="minutes" :menu-width="72" :aria-label="tr('秒')" @change="updateTime"/></div></div>
        <p v-if="error" class="field-error" role="alert">{{ error }}</p>
        <div class="calendar-footer"><button type="button" class="ui-button text-button" @click="done('')" :disabled="required">{{ tr('清空') }}</button><button type="button" class="ui-button" @click="pick(currentDate())">{{ tr('今天') }}</button><button type="button" class="ui-button primary" @click="commit"><Check :size="15"/>{{ tr('确定') }}</button></div>
      </section>
    </UiPopover>
  </div>
</template>
