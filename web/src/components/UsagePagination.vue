<script setup lang="ts">
import { tr } from '../i18n'

defineProps<{ offset: number; total: number; pending: boolean }>()
const emit = defineEmits<{ page: [next: number] }>()
const pageSize = 50
</script>

<template>
  <div v-if="total > pageSize" class="panel-body pagination">
    <span>{{ offset + 1 }}–{{ Math.min(offset + pageSize, total) }} / {{ total }}</span>
    <div>
      <UiButton type="button" :disabled="pending || !offset" @click="emit('page', offset - pageSize)">{{ tr('上一页') }}</UiButton>
      <UiButton type="button" :disabled="pending || offset + pageSize >= total" @click="emit('page', offset + pageSize)">{{ tr('下一页') }}</UiButton>
    </div>
  </div>
</template>
