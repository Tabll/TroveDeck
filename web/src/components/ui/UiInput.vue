<script setup lang="ts">
import { inject, useAttrs } from 'vue'
import { fieldKey } from './context'
defineOptions({ inheritAttrs: false })
withDefaults(defineProps<{ as?: 'input' | 'textarea'; type?: string }>(), { as: 'input', type: 'text' })
const model = defineModel<any>()
const field = inject(fieldKey, undefined), attrs = useAttrs()
</script>

<template>
  <textarea v-if="as === 'textarea'" v-model="model" class="ui-control" v-bind="attrs" :id="(attrs.id as string) || field?.controlId" :aria-labelledby="attrs['aria-label'] ? undefined : field?.labelId"/>
  <input v-else v-model="model" class="ui-control" :type="type" v-bind="attrs" :id="(attrs.id as string) || field?.controlId" :aria-labelledby="attrs['aria-label'] ? undefined : field?.labelId">
</template>
