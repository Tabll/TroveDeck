<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref } from 'vue'
import { BookOpen, Check, Search, X } from '@lucide/vue'
import { query } from '../api'
import { allSources, scopeLabel, type SourceScope } from '../assistantResults'
const model=defineModel<SourceScope>({required:true})
defineProps<{disabled?:boolean}>()
const open=ref(false),pending=ref(false),error=ref(''),scope=ref(allSources()),libraries=ref<any[]>([]),documents=ref<any[]>([]),total=ref(0),filter=ref(''),library=ref(''),names=ref<Record<string,string>>({})
const valid=computed(()=>scope.value.mode==='all'||(scope.value.mode==='libraries'?scope.value.library_ids:scope.value.document_ids).length>0)
async function search(more=false){pending.value=true;error.value='';try{const value=await query('kb_list_documents',{library_id:library.value||undefined,query:filter.value,search_enabled:true,limit:40,offset:more?documents.value.length:0});documents.value=more?[...documents.value,...value.items]:value.items;total.value=value.total;for(const doc of value.items)names.value[doc.id]=doc.title}catch(e:any){error.value=e.message}finally{pending.value=false}}
async function show(){scope.value={mode:model.value.mode,library_ids:[...model.value.library_ids],document_ids:[...model.value.document_ids]};open.value=true;error.value='';try{libraries.value=(await query('kb_list_libraries')).items;await search()}catch(e:any){error.value=e.message}}
function toggle(id:string){const key=scope.value.mode==='libraries'?'library_ids':'document_ids';const values=scope.value[key];if(values.includes(id))scope.value[key]=values.filter(v=>v!==id);else if(values.length<20)scope.value[key]=[...values,id];else error.value=tr('最多选择 20 项资料。')}
function apply(){if(!valid.value)return;model.value={mode:scope.value.mode,library_ids:scope.value.mode==='libraries'?scope.value.library_ids:[],document_ids:scope.value.mode==='documents'?scope.value.document_ids:[]};open.value=false}
</script>
<template>
 <button type="button" class="assistant-quiet-button assistant-source-scope" :disabled="disabled||!!model.block_ids?.length" :aria-label="model.block_ids?.length?scopeLabel(model):tr('选择本轮资料范围')" @click="show"><BookOpen :size="16"/><span>{{scopeLabel(model)}}</span></button>
 <Teleport to="body"><div v-if="open" class="modal-backdrop" @click.self="open=false"><UiDialog class="modal assistant-source-dialog" :aria-label="tr('本轮资料范围')"><div class="modal-head"><h2>{{ tr('本轮资料范围') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭资料范围')" @click="open=false"><X :size="20"/></UiButton></div><div class="modal-body">
  <div class="assistant-scope-tabs"><UiButton v-for="option in [{value:'all',label:tr('全部获准资料')},{value:'libraries',label:tr('指定资料库')},{value:'documents',label:tr('指定文档')}]" :key="option.value" :aria-pressed="scope.mode===option.value" @click="scope.mode=option.value as SourceScope['mode']">{{option.label}}</UiButton></div>
  <p class="footnote">{{ tr('仅阅读文档不会提供给助手。指定范围时只读取所选资料；长期记忆、对话重点、其他业务读取和外部 MCP 暂停使用。切换范围后，范围外的旧上下文不会继续带入。') }}</p>
  <template v-if="scope.mode==='libraries'"><div class="assistant-scope-options"><UiCheckbox v-for="item in libraries" :key="item.id" :model-value="scope.library_ids.includes(item.id)" @update:model-value="toggle(item.id)">{{item.name}}</UiCheckbox></div><p v-if="!libraries.length" class="empty">{{ tr('还没有资料库') }}</p></template>
  <template v-if="scope.mode==='documents'"><form class="assistant-scope-search" @submit.prevent="search()"><UiSelect v-model="library" :aria-label="tr('筛选资料库')" :options="[{value:'',label:tr('全部资料库')},...libraries.map(l=>({value:l.id,label:l.name}))]" @change="search()"/><UiInput v-model="filter" :aria-label="tr('按文档标题查找')" :placeholder="tr('按文档标题查找')"/><UiButton type="submit" :aria-label="tr('查找文档')" :disabled="pending"><Search :size="16"/></UiButton></form><div v-if="scope.document_ids.length" class="assistant-source-chips"><button v-for="id in scope.document_ids" :key="id" type="button" :aria-label="tr('移除 ')+(names[id]||tr('已选文档'))" @click="toggle(id)">{{names[id]||tr('已选文档')}}<X :size="12"/></button></div><div class="assistant-scope-options"><UiCheckbox v-for="item in documents" :key="item.id" :model-value="scope.document_ids.includes(item.id)" @update:model-value="toggle(item.id)">{{item.title}}</UiCheckbox></div><p v-if="!pending&&!documents.length" class="empty">{{ tr('没有可参与检索的匹配文档') }}</p><UiButton v-if="documents.length<total" :disabled="pending" @click="search(true)">{{ tr('加载更多') }}</UiButton></template>
  <p v-if="pending" class="footnote" role="status">{{ tr('正在读取资料…') }}</p><p v-if="error" class="inline-error" role="alert">{{error}}</p>
 </div><div class="modal-foot"><UiButton @click="open=false">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="!valid||pending" @click="apply"><Check :size="16"/>{{ tr('使用此范围') }}</UiButton></div></UiDialog></div></Teleport>
</template>
