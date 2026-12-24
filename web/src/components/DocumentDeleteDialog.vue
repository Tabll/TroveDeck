<script setup lang="ts">
import { tr } from '../i18n.ts'
import { Trash2, X } from '@lucide/vue'
defineProps<{ documents: {id: string; title: string}[]; permanent: boolean; busy: boolean; error?: string }>()
defineEmits<{ close: []; confirm: [] }>()
</script>
<template>
  <div class="modal-backdrop" @click.self="!busy && $emit('close')">
    <UiDialog as="form" class="document-delete-dialog" aria-labelledby="document-delete-title" aria-describedby="document-delete-description" @submit.prevent="$emit('confirm')">
      <div class="modal-head"><h2 id="document-delete-title">{{permanent ? tr('彻底删除这 {0} 份资料？', documents.length) : tr('将 {0} 份资料移入回收站？', documents.length)}}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭删除确认')" :disabled="busy" @click="$emit('close')"><X :size="20"/></UiButton></div>
      <div class="modal-body">
        <div class="delete-document-name"><Trash2 :size="20"/><ul class="delete-document-list" :aria-label="tr('本次操作的资料')"><li v-for="document in documents" :key="document.id">{{document.title}}</li></ul></div>
        <div id="document-delete-description">
          <template v-if="permanent"><p>{{ tr('将清理原件、检索内容及资料关联。相关待办和账目会保留。') }}</p><p class="delete-warning">{{ tr('确认后无法从回收站恢复。') }}</p><p class="muted">{{ tr('已有备份与历史归档按现有保留规则保存。存储暂不可用时，系统会在连接恢复后继续清理。') }}</p></template>
          <p v-else>{{ tr('所选资料将从资料列表和搜索中隐藏。原件与历史版本会保留，你可以随时在回收站恢复。') }}</p>
        </div>
        <p v-if="error" class="inline-error" role="alert">{{error}}</p>
      </div>
      <div class="modal-foot"><UiButton type="button" autofocus :disabled="busy" @click="$emit('close')">{{ tr('取消') }}</UiButton><UiButton type="submit" :class="permanent ? 'danger' : 'primary'" :disabled="busy || !documents.length">{{busy ? tr('正在提交…') : permanent ? tr('确认彻底删除（{0}）', documents.length) : tr('确认移入回收站（{0}）', documents.length)}}</UiButton></div>
    </UiDialog>
  </div>
</template>
