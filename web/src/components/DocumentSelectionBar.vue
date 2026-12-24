<script setup lang="ts">
import { tr } from '../i18n.ts'
import { RotateCcw, Trash2 } from '@lucide/vue'
defineProps<{ count: number; selectable: number; trash: boolean; busy: boolean; notice: string; cleaning: boolean }>()
defineEmits<{ selectPage: [checked: boolean]; clear: []; trash: []; restore: []; purge: [] }>()
</script>
<template>
  <div class="document-selection-bar" role="region" :aria-label="tr('批量操作')">
    <div class="document-selection-summary">
      <UiCheckbox :model-value="selectable > 0 && count === selectable" :indeterminate="count > 0 && count < selectable" :disabled="busy || !selectable" @update:model-value="$emit('selectPage', !!$event)">{{ tr('全选本页') }}</UiCheckbox>
      <span class="muted" role="status">{{count ? tr('已选 {0} 份', count) : tr('勾选资料后可批量操作')}}</span>
      <UiButton v-if="count" class="text-button" :disabled="busy" @click="$emit('clear')">{{ tr('清空选择') }}</UiButton>
    </div>
    <div v-if="count" class="inline-actions document-bulk-actions">
      <slot name="actions"/>
      <template v-if="trash"><UiButton :disabled="busy" @click="$emit('restore')"><RotateCcw :size="16"/>{{ tr('批量恢复') }}</UiButton><UiButton class="danger" :disabled="busy" @click="$emit('purge')"><Trash2 :size="16"/>{{ tr('批量彻底删除') }}</UiButton></template>
      <UiButton v-else :disabled="busy" @click="$emit('trash')"><Trash2 :size="16"/>{{ tr('批量移入回收站') }}</UiButton>
    </div>
    <p v-if="notice" class="selection-notice" role="status">{{notice}}</p>
    <p v-else-if="cleaning" class="selection-notice">{{ tr('已确认删除的资料正在清理，不参与多选；清理失败可在对应资料上重试。') }}</p>
  </div>
</template>
