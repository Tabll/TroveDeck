<script setup lang="ts">
import { Check, Minus } from '@lucide/vue'
import { useAttrs } from 'vue'
defineOptions({ inheritAttrs: false })
defineProps<{ indeterminate?: boolean }>()
const model = defineModel<boolean>()
const attrs = useAttrs()
const emit = defineEmits<{ change: [event: Event] }>()
function change(event: Event) { model.value = (event.target as HTMLInputElement).checked; emit('change', event) }
</script>
<template>
  <label class="ui-checkbox checkbox-label" :class="[attrs.class, { 'is-disabled': attrs.disabled }]" :style="attrs.style as any">
    <span class="ui-checkbox-control"><input type="checkbox" :checked="model" :indeterminate="indeterminate" :aria-checked="indeterminate ? 'mixed' : undefined" v-bind="Object.fromEntries(Object.entries(attrs).filter(([key]) => !['class','style'].includes(key)))" @change="change"><span class="ui-checkbox-mark"><Minus v-if="indeterminate" :size="12" :stroke-width="2.5"/><Check v-else :size="12" :stroke-width="2.5"/></span></span>
    <span class="ui-checkbox-label"><slot/></span>
  </label>
</template>
