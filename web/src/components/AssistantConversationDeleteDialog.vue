<script setup lang="ts">
import { ref } from 'vue'
import { Trash2, X } from '@lucide/vue'
import type { ConversationChoice } from '../conversationSelection'
defineProps<{items:ConversationChoice[]; busy:boolean; error:string}>()
defineEmits<{close:[]; confirm:[keepMemories:boolean]; refresh:[]}>()
const keepMemories=ref(false)
</script>
<template>
 <div class="modal-backdrop" @click.self="!busy && $emit('close')">
  <UiDialog as="form" class="assistant-conversation-delete" aria-labelledby="assistant-delete-title" aria-describedby="assistant-delete-description" @submit.prevent="$emit('confirm',keepMemories)">
   <div class="modal-head"><h2 id="assistant-delete-title">彻底删除这 {{items.length}} 条对话？</h2><UiButton type="button" class="icon-button" aria-label="关闭对话删除确认" :disabled="busy" @click="$emit('close')"><X :size="20"/></UiButton></div>
   <div class="modal-body">
    <ul class="assistant-delete-list" aria-label="本次删除的对话"><li v-for="item in items" :key="item.id"><Trash2 :size="16"/><span>{{item.title}}</span></li></ul>
    <div id="assistant-delete-description"><p>对话正文、图片和执行记录将被清理，删除后无法在网页恢复。</p><p class="muted">已执行的操作不会撤销。Token 用量、必要审计和已有备份按原有规则保留。</p></div>
    <p class="footnote">来源于这些对话的记忆和工作摘要默认一并删除。</p><UiCheckbox v-model="keepMemories" :disabled="busy">保留我已确认的长期记忆（待确认建议仍删除）</UiCheckbox>
    <div v-if="error" class="assistant-history-error" role="alert"><span>{{error}}</span><UiButton type="button" :disabled="busy" @click="$emit('refresh')">重新读取列表</UiButton></div>
   </div>
   <div class="modal-foot"><UiButton type="button" autofocus :disabled="busy" @click="$emit('close')">取消</UiButton><UiButton type="submit" class="danger" :disabled="busy || !items.length">{{busy?'正在删除…':`确认删除（${items.length}）`}}</UiButton></div>
  </UiDialog>
 </div>
</template>
