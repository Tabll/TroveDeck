<script setup lang="ts">
import { X } from '@lucide/vue'
defineProps<{ title: string; side?: boolean }>()
defineEmits<{ close: [] }>()
</script>

<template>
  <div class="modal-layer" :class="{ 'side-layer': side }" @click.self="$emit('close')">
    <section class="dialog" role="dialog" aria-modal="true" :aria-label="title">
      <div class="dialog-head">
        <h2>{{ title }}</h2>
        <button class="icon-btn" :aria-label="'关闭' + title" @click="$emit('close')"><X :size="18"/></button>
      </div>
      <div class="dialog-body"><slot/></div>
    </section>
  </div>
</template>
