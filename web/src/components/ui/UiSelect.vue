<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, inject, nextTick, ref, useAttrs, useId, watch } from 'vue'
import { Check, ChevronDown } from '@lucide/vue'
import UiPopover from './UiPopover.vue'
import { fieldKey } from './context'
defineOptions({ inheritAttrs: false })
type Value = string | number | null
type Option = { label: string; value: Value; disabled?: boolean }
const props = withDefaults(defineProps<{ options: Option[]; placeholder?: string; disabled?: boolean; required?: boolean; editable?: boolean; menuWidth?: number; listClass?: string }>(), { menuWidth: 220 })
const model = defineModel<Value>()
const emit = defineEmits<{ change: [value: Value] }>()
const attrs = useAttrs(), field = inject(fieldKey, undefined), uid = useId()
const trigger = ref<HTMLElement>(), opened = ref(false), active = ref(0), invalid = ref(false)
const controlId = computed(() => (attrs.id as string) || (!attrs['aria-label'] && field?.controlId) || uid)
const selected = computed(() => props.options.find(x => x.value === model.value))
const filtered = computed(() => props.editable && model.value ? props.options.filter(x => x.label.toLocaleLowerCase().includes(String(model.value).toLocaleLowerCase())) : props.options)
const listId = `${uid}-list`
let typed = '', typedAt = 0
function open() {
  if (props.disabled) return
  opened.value = true
  active.value = Math.max(0, filtered.value.findIndex(x => x.value === model.value))
  scrollActive()
}
function scrollActive() { nextTick(() => document.getElementById(`${uid}-option-${active.value}`)?.scrollIntoView({ block: 'nearest' })) }
function close() { opened.value = false }
function choose(option: Option) { if (option.disabled) return; model.value = option.value; invalid.value = false; close(); trigger.value?.focus(); emit('change', option.value) }
function keydown(event: KeyboardEvent) {
  const options = filtered.value
  if (event.key === 'Escape' && opened.value) { event.preventDefault(); event.stopPropagation(); close(); return }
  if (event.key === 'Tab') { close(); return }
  if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    if (props.editable && ['Home', 'End'].includes(event.key)) return
    event.preventDefault()
    if (!opened.value) { open(); return }
    if (!options.length) return
    let next = event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : (active.value + (event.key === 'ArrowUp' ? -1 : 1) + options.length) % options.length
    for (let i = 0; i < options.length && options[next]?.disabled; i++) next = (next + (event.key === 'ArrowUp' ? -1 : 1) + options.length) % options.length
    active.value = next; scrollActive(); return
  }
  if (event.key === 'Enter' || (!props.editable && event.key === ' ')) {
    if (props.editable && !opened.value) return
    event.preventDefault()
    if (opened.value && options[active.value]) choose(options[active.value]); else if (opened.value) close(); else open()
    return
  }
  if (!props.editable && event.key.length === 1 && !event.metaKey && !event.ctrlKey) {
    event.preventDefault(); if (!opened.value) open()
    typed = Date.now() - typedAt > 700 ? event.key : typed + event.key; typedAt = Date.now()
    const index = options.findIndex(x => !x.disabled && x.label.toLocaleLowerCase().startsWith(typed.toLocaleLowerCase()))
    if (index >= 0) { active.value = index; scrollActive() }
  }
}
function validate(event: Event) { event.preventDefault(); invalid.value = true; trigger.value?.focus() }
function input(event: Event) { model.value = (event.target as HTMLInputElement).value; invalid.value = false; opened.value = true; active.value = 0 }
watch(() => props.disabled, value => { if (value) close() })
</script>

<template>
  <div class="ui-select" :class="attrs.class" :style="attrs.style as any">
    <div class="ui-select-anchor">
      <input v-if="editable" ref="trigger" class="ui-control ui-select-trigger" :id="controlId" :value="model ?? ''" :required="required" :disabled="disabled" :placeholder="placeholder ?? tr('请选择')" :maxlength="attrs.maxlength as number" role="combobox" aria-autocomplete="list" :aria-label="attrs['aria-label'] as string" :aria-labelledby="attrs['aria-label'] ? undefined : field?.labelId" :aria-expanded="opened" :aria-controls="opened ? listId : undefined" :aria-activedescendant="opened && filtered[active] ? `${uid}-option-${active}` : undefined" :aria-invalid="invalid || undefined" @input="input" @click="open" @keydown="keydown" @change="emit('change', model ?? '')" @invalid="validate">
      <button v-else ref="trigger" type="button" class="ui-control ui-select-trigger" :class="{ 'is-open': opened, 'is-placeholder': !selected }" :id="controlId" :disabled="disabled" role="combobox" aria-haspopup="listbox" :aria-label="attrs['aria-label'] as string" :aria-labelledby="attrs['aria-label'] ? undefined : field?.labelId" :aria-expanded="opened" :aria-required="required || undefined" :aria-invalid="invalid || undefined" :aria-controls="opened ? listId : undefined" :aria-activedescendant="opened && filtered[active] ? `${uid}-option-${active}` : undefined" @click="opened ? close() : open()" @keydown="keydown"><span>{{ selected?.label ?? placeholder ?? tr('请选择') }}</span></button>
      <ChevronDown class="ui-select-chevron" :class="{ 'is-open': opened }" :size="16"/>
    </div>
    <input v-if="required && !editable" class="validation-proxy" tabindex="-1" aria-hidden="true" :value="selected ? model : ''" :disabled="disabled" required @invalid="validate">
    <small v-if="invalid" class="field-error">{{ tr('请选择一项') }}</small>
    <UiPopover :open="opened" :anchor="trigger" :width="menuWidth" @close="close">
      <div :id="listId" class="ui-select-list" :class="listClass" role="listbox" :aria-label="(attrs['aria-label'] as string) || tr('可选项')" :aria-labelledby="attrs['aria-label'] ? undefined : field?.labelId">
        <div v-for="(option, index) in filtered" :key="String(option.value)" :id="`${uid}-option-${index}`" class="ui-select-option" :class="{ 'is-active': active === index, 'is-selected': model === option.value, 'is-disabled': option.disabled }" role="option" :aria-selected="model === option.value" :aria-disabled="option.disabled" @pointermove="active = index" @pointerdown.prevent @click="choose(option)"><span>{{ option.label }}</span><Check v-if="model === option.value" :size="15"/></div>
        <p v-if="!filtered.length" class="ui-select-empty">{{ editable ? tr('使用输入的内容') : tr('暂无可选项') }}</p>
      </div>
    </UiPopover>
  </div>
</template>
