<script setup lang="ts">
import { tr } from '../i18n.ts'
import { ref } from 'vue'
import { FilePenLine, History, MoreHorizontal, Plus, Settings2, Trash2, RotateCcw, Search, SearchCheck, SearchX } from '@lucide/vue'
import UiPopover from './ui/UiPopover.vue'
import type { DocumentItem } from '../documentWorkspace'
defineProps<{document:DocumentItem; busy?:boolean}>()
const emit=defineEmits<{action:[name:string]}>()
const open=ref(false), anchor=ref<HTMLElement | null>(null)
function choose(name:string) { open.value=false; emit('action',name) }
</script>
<template>
  <UiButton class="icon-button document-more" :disabled="busy" :aria-label="tr('文档操作：')+document.title" aria-haspopup="dialog" :aria-expanded="open" @click="anchor=$event.currentTarget as HTMLElement;open=!open"><MoreHorizontal :size="18"/></UiButton>
  <UiPopover :open="open" :anchor="anchor" :width="220" align="end" focus-panel @close="open=false">
    <div class="document-menu" role="dialog" :aria-label="tr('{0}的操作', document.title)">
      <template v-if="!document.trashed_at">
        <UiButton v-if="/\.(html?|md|txt)$/i.test(document.source_path)" data-initial-focus @click="choose('edit')"><FilePenLine :size="16"/>{{ tr('编辑文档') }}</UiButton>
        <UiButton @click="choose('child')"><Plus :size="16"/>{{ tr('新建子页面') }}</UiButton>
        <UiButton v-if="document.search_enabled" @click="choose('searchWithin')"><Search :size="16"/>{{tr('搜索本页及子页')}}</UiButton>
        <UiButton @click="choose('settings')"><Settings2 :size="16"/>{{ tr('文档设置') }}</UiButton>
        <UiButton @click="choose('history')"><History :size="16"/>{{ tr('历史版本') }}</UiButton>
        <UiButton @click="choose('policy')"><SearchX v-if="document.search_enabled" :size="16"/><SearchCheck v-else :size="16"/>{{document.search_enabled?tr('设为仅阅读'):tr('开启检索')}}</UiButton>
        <div class="document-menu-divider"/>
        <UiButton class="document-menu-danger" @click="choose('trash')"><Trash2 :size="16"/>{{ tr('移入回收站') }}</UiButton>
      </template>
      <template v-else><UiButton data-initial-focus :disabled="!!document.purge_requested_at" @click="choose('restore')"><RotateCcw :size="16"/>{{ tr('恢复文档') }}</UiButton><UiButton class="document-menu-danger" :disabled="!!document.purge_requested_at&&!document.purge_error" @click="choose('purge')"><Trash2 :size="16"/>{{document.purge_error?tr('重试彻底删除'):tr('彻底删除')}}</UiButton></template>
    </div>
  </UiPopover>
</template>
