<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Archive, ArchiveRestore, LoaderCircle, Plus, Trash2, X } from '@lucide/vue'
import { api, assistantMutation, dateText } from '../api'
import { conversationTarget, MAX_CONVERSATION_SELECTION, useConversationSelection, type ConversationChoice, type ConversationOperation } from '../conversationSelection'
import AssistantConversationDeleteDialog from './AssistantConversationDeleteDialog.vue'

const props=defineProps<{currentId?:string; busy:boolean}>()
const emit=defineEmits<{close:[]; select:[id:string]; new:[]; changed:[result:{operation:ConversationOperation;items:{id:string;version:number}[]}]}>()
const items=ref<ConversationChoice[]>([]), archived=ref(false), more=ref(false), loading=ref(true), writing=ref(false)
const activeId=ref<string>(), error=ref(''), notice=ref(''), deleting=ref<ConversationChoice[]|null>(null), deleteError=ref('')
const selected=useConversationSelection(), locked=computed(()=>props.busy||writing.value)
const selectable=computed(()=>items.value.filter(item=>item.id!==activeId.value))
const selectedCount=computed(()=>selected.choices.value.length)
const allSelected=computed(()=>selectable.value.length>0&&selectable.value.slice(0,MAX_CONVERSATION_SELECTION).every(item=>selected.ids.value.has(item.id)))
let request=0, disposed=false

async function load(append=false) {
 const current=++request
 loading.value=true;error.value=''
 try {
  const data=await api(`assistant/conversations?archived=${archived.value}&offset=${append?items.value.length:0}`)
  if(disposed||current!==request)return
  items.value=append?[...new Map([...items.value,...data.items].map(item=>[item.id,item])).values()]:data.items
  more.value=data.has_more;activeId.value=data.active_run?.conversation_id
  if(selected.reconcile(items.value,activeId.value))notice.value=tr('部分对话已更新或正在执行，已移出选择；请重新核对。')
 }catch(e:any){if(!disposed&&current===request)error.value=e.message==='Failed to fetch'?tr('网络未连接，请恢复后重新读取。'):e.message}
 finally{if(!disposed&&current===request)loading.value=false}
}
function filter(){selected.clear();items.value=[];notice.value='';void load()}
function selectAll(checked:boolean){selected.selectLoaded(items.value,checked,activeId.value);notice.value=checked&&selectable.value.length>MAX_CONVERSATION_SELECTION?tr('每次最多选择 {0} 条，已选前 {1} 条。', MAX_CONVERSATION_SELECTION, MAX_CONVERSATION_SELECTION):''}
function toggle(item:ConversationChoice,checked:boolean){if(checked&&selectedCount.value>=MAX_CONVERSATION_SELECTION){notice.value=tr('每次最多选择 {0} 条。', MAX_CONVERSATION_SELECTION);return}selected.toggle(item,checked,activeId.value)}
function askDelete(targets:ConversationChoice[]){deleting.value=targets.map(item=>({...item}));deleteError.value=''}
function refreshAfterDeleteError(){deleting.value=null;selected.clear();notice.value=tr('旧选择已清空，请重新核对列表后再操作。');void load()}
async function mutate(operation:ConversationOperation, targets:ConversationChoice[], keepMemories=false) {
 if(locked.value||!targets.length)return
 writing.value=true;error.value='';deleteError.value='';notice.value=''
 try {
  const result=await assistantMutation('conversations/batch',{operation,items:targets.map(conversationTarget),confirm_delete:operation==='delete',keep_confirmed_memories:keepMemories})
  if(disposed)return
  selected.clear();deleting.value=null
  notice.value=operation==='archive'?tr('已归档 {0} 条对话。', result.count):operation==='restore'?tr('已恢复 {0} 条对话。', result.count):tr('已删除 {0} 条对话。', result.count)
  emit('changed',result)
  await load()
 }catch(e:any){
  if(disposed)return
  const message=e.message==='Failed to fetch'?tr('操作结果尚未确认，请恢复网络后重试同一请求，或重新读取列表核对。'):e.message
  if(operation==='delete')deleteError.value=message;else error.value=message
 }finally{writing.value=false}
}
onMounted(()=>load())
onUnmounted(()=>{disposed=true;request++})
</script>
<template>
 <div class="modal-backdrop" @click.self="!locked && $emit('close')">
  <UiDialog class="assistant-history" :aria-label="tr('对话记录')">
   <div class="modal-head"><h2>{{ tr('对话记录') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭对话记录')" :disabled="locked" @click="$emit('close')"><X :size="20"/></UiButton></div>
   <div class="modal-body">
    <div class="assistant-history-filter"><UiCheckbox v-model="archived" :disabled="locked||loading" @change="filter">{{ tr('查看已归档') }}</UiCheckbox><UiButton :disabled="locked" @click="$emit('new')"><Plus :size="16"/>{{ tr('新对话') }}</UiButton></div>
    <div class="assistant-history-selection" role="region" :aria-label="tr('对话批量操作')">
     <div class="assistant-history-selection-summary"><UiCheckbox :model-value="allSelected" :indeterminate="selectedCount>0&&!allSelected" :disabled="locked||loading||!selectable.length" @update:model-value="selectAll(!!$event)">{{ tr('全选已加载') }}</UiCheckbox><span class="muted">{{ tr('已选 {0} 条', selectedCount) }}</span><UiButton v-if="selectedCount" class="text-button" :disabled="locked" @click="selected.clear()">{{ tr('清空选择') }}</UiButton></div>
     <div v-if="selectedCount" class="assistant-history-bulk"><UiButton :disabled="locked||loading" @click="mutate(archived?'restore':'archive',selected.choices.value)"><ArchiveRestore v-if="archived" :size="16"/><Archive v-else :size="16"/>{{archived?tr('批量恢复'):tr('批量归档')}}</UiButton><UiButton v-if="archived" class="danger" :disabled="locked||loading" @click="askDelete(selected.choices.value)"><Trash2 :size="16"/>{{ tr('批量删除') }}</UiButton></div>
    </div>
    <p v-if="notice" class="assistant-history-notice" role="status">{{notice}}</p>
    <div v-if="error" class="assistant-history-error" role="alert"><span>{{error}}</span><UiButton :disabled="locked||loading" @click="load()">{{ tr('重新读取') }}</UiButton></div>
    <p v-if="loading&&!items.length" class="muted" role="status">{{ tr('正在读取对话…') }}</p><p v-else-if="!items.length&&!error" class="muted">{{archived?tr('暂无已归档对话。'):tr('暂无对话记录。')}}</p>
    <div v-for="item in items" :key="item.id" class="assistant-history-item" :class="{'is-selected':selected.ids.value.has(item.id),'is-current':currentId===item.id}">
     <UiCheckbox :model-value="selected.ids.value.has(item.id)" :disabled="locked||loading||activeId===item.id" :aria-label="tr('选择对话：')+item.title" @update:model-value="toggle(item,!!$event)"/>
     <UiButton class="assistant-history-open" :disabled="locked" :aria-current="currentId===item.id?'page':undefined" @click="$emit('select',item.id)"><strong>{{item.title}}</strong><small>{{dateText(item.updated_at)}}<span v-if="activeId===item.id" class="assistant-history-active"><LoaderCircle :size="12" class="spinning"/>{{ tr('进行中') }}</span></small></UiButton>
     <div class="assistant-history-actions"><UiButton class="icon-button assistant-history-action" :aria-label="(archived?tr('恢复对话：'):tr('归档对话：'))+item.title" :title="activeId===item.id?tr('请先停止执行或完成审批'):archived?tr('恢复对话'):tr('归档对话')" :disabled="locked||loading||activeId===item.id" @click="mutate(archived?'restore':'archive',[item])"><ArchiveRestore v-if="archived" :size="18"/><Archive v-else :size="18"/></UiButton><UiButton v-if="archived" class="icon-button assistant-history-action danger" :aria-label="tr('删除对话：')+item.title" :title="tr('彻底删除对话')" :disabled="locked||loading||activeId===item.id" @click="askDelete([item])"><Trash2 :size="18"/></UiButton></div>
    </div>
    <UiButton v-if="more" class="assistant-history-more" :disabled="locked||loading" @click="load(true)">{{loading?tr('正在读取…'):tr('加载更多对话')}}</UiButton>
   </div>
  </UiDialog>
 </div>
 <AssistantConversationDeleteDialog v-if="deleting" :items="deleting" :busy="writing" :error="deleteError" @close="deleting=null" @confirm="mutate('delete',deleting!,$event)" @refresh="refreshAfterDeleteError"/>
</template>
