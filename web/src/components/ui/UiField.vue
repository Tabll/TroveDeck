<script setup lang="ts">
import { provide, useId } from 'vue'
import { fieldKey } from './context'
const id = useId()
defineProps<{ htmlFor?: string }>()
provide(fieldKey, { labelId: `${id}-label`, controlId: `${id}-control` })
</script>

<template>
  <div class="ui-field">
    <label :id="`${id}-label`" :for="htmlFor || `${id}-control`" class="ui-label"><slot name="label"/></label>
    <slot/>
  </div>
</template>
