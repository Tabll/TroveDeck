<script setup lang="ts">
import { ref } from 'vue'
import { FilePenLine, History, MoreHorizontal, Plus, Settings2, Trash2, RotateCcw, SearchCheck, SearchX } from '@lucide/vue'
import UiPopover from './ui/UiPopover.vue'
import type { DocumentItem } from '../documentWorkspace'
defineProps<{document:DocumentItem; busy?:boolean}>()
const emit=defineEmits<{action:[name:string]}>()
const open=ref(false), anchor=ref<HTMLElement | null>(null)
function choose(name:string) { open.value=false; emit('action',name) }
</script>
<template>
  <UiButton class="icon-button document-more" :disabled="busy" :aria-label="'文档操作：'+document.title" aria-haspopup="dialog" :aria-expanded="open" @click="anchor=$event.currentTarget as HTMLElement;open=!open"><MoreHorizontal :size="18"/></UiButton>
  <UiPopover :open="open" :anchor="anchor" :width="220" align="end" focus-panel @close="open=false">
    <div class="document-menu" role="dialog" :aria-label="document.title+'的操作'">
      <template v-if="!document.trashed_at">
        <UiButton v-if="/\.(html?|md|txt)$/i.test(document.source_path)" data-initial-focus @click="choose('edit')"><FilePenLine :size="16"/>编辑文档</UiButton>
        <UiButton @click="choose('child')"><Plus :size="16"/>新建子页面</UiButton>
        <UiButton @click="choose('settings')"><Settings2 :size="16"/>文档设置</UiButton>
        <UiButton @click="choose('history')"><History :size="16"/>历史版本</UiButton>
        <UiButton @click="choose('policy')"><SearchX v-if="document.search_enabled" :size="16"/><SearchCheck v-else :size="16"/>{{document.search_enabled?'设为仅阅读':'开启检索'}}</UiButton>
        <div class="document-menu-divider"/>
        <UiButton class="document-menu-danger" @click="choose('trash')"><Trash2 :size="16"/>移入回收站</UiButton>
      </template>
      <template v-else><UiButton data-initial-focus :disabled="!!document.purge_requested_at" @click="choose('restore')"><RotateCcw :size="16"/>恢复文档</UiButton><UiButton class="document-menu-danger" :disabled="!!document.purge_requested_at&&!document.purge_error" @click="choose('purge')"><Trash2 :size="16"/>{{document.purge_error?'重试彻底删除':'彻底删除'}}</UiButton></template>
    </div>
  </UiPopover>
</template>
