<script setup lang="ts">
import { RotateCcw, Trash2 } from '@lucide/vue'
defineProps<{ document: any; busy?: boolean }>()
defineEmits<{ trash: []; restore: []; purge: [] }>()
</script>
<template>
  <div class="inline-actions document-actions">
    <template v-if="document.trashed_at">
      <UiButton :disabled="busy || !!document.purge_requested_at" :aria-label="'恢复 '+document.title" @click="$emit('restore')"><RotateCcw :size="15"/>恢复</UiButton>
      <UiButton v-if="!document.purge_requested_at || document.purge_error" class="danger" :disabled="busy" :aria-label="(document.purge_error ? '重试删除 ' : '彻底删除 ')+document.title" @click="$emit('purge')"><Trash2 :size="15"/>{{document.purge_error ? '重试删除' : '彻底删除'}}</UiButton>
      <span v-else class="muted" role="status">正在删除…</span>
    </template>
    <UiButton v-else :disabled="busy" :aria-label="'移入回收站 '+document.title" @click="$emit('trash')"><Trash2 :size="15"/>移入回收站</UiButton>
  </div>
</template>
