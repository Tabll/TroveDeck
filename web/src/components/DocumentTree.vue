<script setup lang="ts">
import { tr } from '../i18n.ts'
import { reactive, ref, watch } from 'vue'
import { Plus } from '@lucide/vue'
import { query } from '../api'
import type { DocumentItem } from '../documentWorkspace'
import DocumentTreeBranch from './DocumentTreeBranch.vue'
const props=defineProps<{library:string;selected?:string;revision:number;ancestors?:{id:string}[]}>()
defineEmits<{open:[doc:DocumentItem];create:[doc?:DocumentItem]}>()
const expanded=ref(new Set<string>()), cache=reactive<Record<string,{items:DocumentItem[];total:number;pending:boolean;error:string}>>({})
let generation=0
async function load(id='', append=false) {
  if(!props.library||props.library==='*'||cache[id]?.pending) return
  const epoch=generation, old=append?cache[id]?.items||[]:[]
  cache[id]={items:old,total:cache[id]?.total||0,pending:true,error:''}
  try {
    const data=await query('kb_list_document_children',{library_id:props.library,parent_id:id||null,offset:old.length,limit:80})
    if(epoch===generation) cache[id]={items:[...old,...data.items],total:data.total,pending:false,error:''}
  } catch(error) { if(epoch===generation) cache[id]={items:old,total:cache[id]?.total||0,pending:false,error:error instanceof Error?error.message:tr('读取失败')} }
}
async function toggle(id:string) { const next=new Set(expanded.value); if(next.has(id))next.delete(id);else{next.add(id);if(!cache[id])void load(id)} expanded.value=next }
async function reveal() { for(const node of props.ancestors||[]) { expanded.value=new Set([...expanded.value,node.id]); if(!cache[node.id])await load(node.id) } }
watch(()=>[props.library,props.revision],async()=>{generation++;for(const key of Object.keys(cache))delete cache[key];await load();await reveal()}, {immediate:true})
watch(()=>props.ancestors,reveal)
</script>
<template>
  <nav class="document-tree" :aria-label="tr('页面结构')"><div class="document-tree-heading"><span>{{ tr('页面') }}</span><UiButton class="icon-button" :aria-label="tr('新建顶层页面')" :disabled="!library||library==='*'" @click="$emit('create')"><Plus :size="15"/></UiButton></div>
    <p v-if="library==='*'" class="tree-empty">{{ tr('选择一个空间，浏览页面结构。') }}</p>
    <template v-else><p v-if="cache['']?.pending&&!cache['']?.items.length" class="tree-empty" role="status">{{ tr('正在读取页面…') }}</p><UiButton v-if="cache['']?.error" class="text-button tree-feedback" @click="load()">{{ tr('读取失败，点击重试') }}</UiButton><p v-else-if="cache['']&&!cache[''].pending&&!cache[''].items.length" class="tree-empty">{{ tr('还没有页面。点击 + 开始记录。') }}</p>
      <DocumentTreeBranch :nodes="cache['']?.items||[]" :expanded="expanded" :cache="cache" :selected="selected" @toggle="toggle" @open="$emit('open',$event)" @create="$emit('create',$event)" @more="load($event,true)"/>
      <UiButton v-if="cache['']&&cache[''].items.length<cache[''].total" class="tree-feedback text-button" :disabled="cache[''].pending" @click="load('',true)">{{ tr('显示更多页面') }}</UiButton>
    </template>
  </nav>
</template>
