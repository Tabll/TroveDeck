<script setup lang="ts">
import { nextTick, ref } from 'vue'
const props = defineProps<{ label: string; options: { value: string; label: string }[]; disabled?: boolean }>()
const model = defineModel<string>({ required: true })
const group = ref<HTMLElement>()
async function navigate(event: KeyboardEvent, index: number) {
  if (props.disabled) return
  const moves: Record<string, number> = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }
  if (!(event.key in moves) && event.key !== 'Home' && event.key !== 'End') return
  event.preventDefault()
  const count = props.options.length
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? count - 1 : (index + moves[event.key] + count) % count
  model.value = props.options[next].value
  await nextTick()
  group.value?.querySelectorAll<HTMLButtonElement>('button')[next]?.focus()
}
</script>
<template><div ref="group" class="ui-choice-grid" role="radiogroup" :aria-label="label">
  <button v-for="(option, index) in options" :key="option.value" type="button" role="radio" :aria-checked="model === option.value" :aria-label="option.label" :title="option.label" :tabindex="model === option.value || (!options.some(item => item.value === model) && index === 0) ? 0 : -1" :disabled="disabled" :class="{ 'is-selected': model === option.value }" @click="model = option.value" @keydown="navigate($event, index)"><slot :option="option" :selected="model === option.value">{{ option.label }}</slot></button>
</div></template>
