<script setup lang="ts">
import { ui } from '../../api'
withDefaults(defineProps<{ as?: 'form' | 'section'; showError?: boolean }>(), { as: 'section', showError: true })
</script>
<template>
  <component :is="as" class="modal" role="dialog" aria-modal="true">
    <div v-if="showError && ui.error" class="modal-alert" role="alert">{{ ui.error }}</div>
    <slot/>
  </component>
</template>
