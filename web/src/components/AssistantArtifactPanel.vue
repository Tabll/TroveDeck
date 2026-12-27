<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowLeft, ArrowUpRight, Check, CheckCheck, FileText, X } from '@lucide/vue'
import { api, assistantMutation, dateText, query } from '../api'
import { artifactState } from '../assistantResults'
import { sanitizeArticle } from '../richArticle'
import ParagraphReview from './ParagraphReview.vue'
import AssistantMarkdown from './AssistantMarkdown.vue'
import AssistantChangePreview from './AssistantChangePreview.vue'
const props=defineProps<{conversationId:string;revision:number;initialId?:string;sources?:{id:string;title:string;available?:boolean}[]}>()
const emit=defineEmits<{close:[];source:[id:string];changed:[]}>()
const items=ref<any[]>([]),hasMore=ref(false),current=ref<any>(null),loading=ref(false),busy=ref(false),error=ref(''),selected=ref<number[]>([]),library=ref(''),list=ref(''),libraries=ref<any[]>([]),lists=ref<any[]>([]),confirming=ref(false)
const available=computed(()=>current.value?.state==='proposed'&&!current.value.conflict&&!current.value.diff?.truncated&&!current.value.source_unavailable&&Date.parse(current.value.expires_at)>Date.now())
const htmlPreview=computed(()=>current.value?.kind==='document'&&current.value.payload.format==='html'?sanitizeArticle(current.value.payload.body):'')
let generation = 0, listGeneration = 0, ready = false
async function load(more = false) {
  const epoch = ++listGeneration
  try {
    const data = await api(`assistant/conversations/${props.conversationId}/artifacts?offset=${more ? items.value.length : 0}`)
    if (epoch !== listGeneration) return
    items.value = more ? [...items.value, ...data.items] : data.items
    hasMore.value = data.has_more
  } catch (e: any) { if (epoch === listGeneration) error.value = e.message }
}
function canPreview() {
  return !generation && !current.value && !busy.value && !loading.value && !confirming.value
}
defineExpose({ canPreview })
async function choose(id:string){const epoch=++generation;loading.value=true;error.value='';confirming.value=false;current.value=null;try{const data=await api('assistant/artifacts/'+id);if(epoch!==generation)return;current.value=data;selected.value=data.payload.items?.map((_:any,index:number)=>index)||[];library.value=data.payload.library_id||libraries.value[0]?.id||'';list.value=lists.value[0]?.id||''}catch(e:any){if(epoch===generation)error.value=e.message}finally{if(epoch===generation)loading.value=false}}
async function act(operation:'draft'|'todos'|'reject'){if(!current.value||busy.value)return;busy.value=true;error.value='';const value=current.value;try{const result=await assistantMutation(`artifacts/${value.id}/decision`,{expected_version:value.version,fingerprint:value.fingerprint,operation,confirmed:operation!=='reject',...(operation==='draft'?{library_id:library.value}:operation==='todos'?{list_id:list.value,selected:selected.value}:{})});await load();await choose(result.id);emit('changed')}catch(e:any){error.value=e.message}finally{busy.value=false;confirming.value=false}}
function toggle(index:number){selected.value=selected.value.includes(index)?selected.value.filter(i=>i!==index):[...selected.value,index];confirming.value=false}
watch(()=>props.revision,()=>load())
watch(() => props.initialId, id => { if (ready && id && !busy.value) void choose(id) })
onMounted(async () => {
  await load()
  try {
    ;[libraries.value, lists.value] = await Promise.all([
      query('kb_list_libraries').then(r => r.items),
      query('todo_list_lists').then(r => r.items.filter((l: any) => !l.archived)),
    ])
  } catch (e: any) { error.value = e.message }
  ready = true
  if (props.initialId && !generation) await choose(props.initialId)
})
</script>
<template>
 <aside class="assistant-artifact-panel" :aria-label="tr('成果面板')">
  <div class="assistant-artifact-head"><UiButton v-if="current" class="icon-button" :aria-label="tr('返回成果列表')" :disabled="busy" @click="current=null;error='' "><ArrowLeft :size="17"/></UiButton><div><strong>{{current?tr('审阅成果'):tr('对话成果')}}</strong><small>{{current?artifactState[current.state]:tr('先核对，再保存到你的工作空间')}}</small></div><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭成果面板')" :disabled="busy" @click="emit('close')"><X :size="20"/></UiButton></div>
  <div class="assistant-artifact-body">
   <p v-if="error" class="inline-error" role="alert">{{error}}</p><p v-if="loading" role="status" class="empty">{{ tr('正在读取成果…') }}</p>
   <template v-else-if="!current"><p v-if="!items.length" class="empty">{{ tr('让助手整理一份文档、提出修改或生成待办建议，成果会出现在这里。') }}</p><button v-for="item in items" :key="item.id" type="button" class="assistant-artifact-card" @click="choose(item.id)"><FileText v-if="item.kind!=='todos'" :size="19"/><CheckCheck v-else :size="19"/><span><strong>{{item.title}}</strong><small>{{artifactState[item.state]}} · {{dateText(item.created_at)}}</small></span></button><UiButton v-if="hasMore" @click="load(true)">{{ tr('加载更多成果') }}</UiButton>
     <section v-if="sources?.length" class="assistant-artifact-sources" :aria-label="tr('对话来源')">
       <small>{{ tr('对话来源 · {0}', sources.length) }}</small>
       <button v-for="source in sources" :key="source.id" type="button" :disabled="source.available === false"
         @click="emit('source', source.id)"><FileText :size="15"/>{{ source.available === false ? tr('来源已不可访问') : source.title }}</button>
     </section>
   </template>
   <template v-else><h2>{{current.title}}</h2><p class="footnote">{{dateText(current.created_at)}}</p><template v-if="current.state==='proposed'">
    <ParagraphReview v-if="current.kind==='paragraphs'" :key="current.id" :artifact="current" @changed="choose(current.id);load();emit('changed')" @busy="busy=$event"/>
    <p v-else-if="current.conflict||current.source_unavailable" class="inline-error" role="alert">{{current.conflict||tr('部分来源已不可访问，请重新生成提案。')}}</p>
    <template v-if="current.kind==='document'"><AssistantChangePreview v-if="current.diff" :diff="current.diff"/><div v-else-if="htmlPreview" class="rich-content document-prose" v-html="htmlPreview"/><AssistantMarkdown v-else :text="current.payload.body" :sources="current.sources" @source="emit('source',$event)"/><p v-if="current.payload.format==='html'" class="footnote">{{ tr('已安全预览图文提案；保存草稿后可在编辑器继续核对排版。') }}</p></template>
    <div v-else-if="current.kind==='todos'" class="assistant-todo-proposals"><article v-for="(item,index) in current.payload.items" :key="index" class="assistant-todo-proposal"><UiCheckbox :model-value="selected.includes(Number(index))" :disabled="busy" @update:model-value="toggle(Number(index))">{{item.title}}</UiCheckbox><p>{{item.description}}</p><small>{{ tr('优先级 {0} · {1}', [tr('低'),tr('普通'),tr('高'),tr('紧急')][item.priority], item.due_at?dateText(item.due_at):item.due_date||tr('无截止时间')) }}<template v-if="item.due_at"> · {{item.timezone}}</template></small></article></div>
    <div v-if="current.sources.length" class="assistant-artifact-sources"><small>{{ tr('关联来源') }}</small><button v-for="source in current.sources" :key="source.id" type="button" :disabled="!source.available" @click="emit('source',source.id)">{{source.title}}<ArrowUpRight :size="13"/></button></div>
   </template>
   <div v-else-if="current.state==='adopted'" class="assistant-artifact-receipt"><Check :size="22"/><p>{{current.receipt.draft_id?tr('已保存为私人草稿，尚未发布。可继续编辑后发布。'):tr('已按你确认的选择创建待办。')}}</p><a v-if="current.receipt.draft_id" class="ui-button primary" :href="'/app/knowledge?draft='+current.receipt.draft_id+'&space='+current.receipt.library_id">{{ tr('继续编辑草稿') }}<ArrowUpRight :size="16"/></a><a v-for="(id,index) in current.receipt.todo_ids||[]" :key="id" class="ui-button" :href="'/app/todos?id='+id">{{ tr('打开待办 {0}', Number(index)+1) }}<ArrowUpRight :size="16"/></a><p class="footnote">{{ tr('保存后的草稿和待办独立保留，删除对话不会删除这些成果。') }}</p></div>
   <p v-else class="footnote">{{current.state==='rejected'?tr('你已拒绝此提案，没有写入文档或待办。'):tr('此提案已失效，需要重新生成后审阅。')}}</p>
   </template>
  </div>
  <div v-if="current?.state==='proposed'&&current.kind!=='paragraphs'" class="assistant-artifact-footer">
   <template v-if="current.kind==='document'"><UiField><template #label>{{ tr('保存到资料库') }}</template><UiSelect v-model="library" :aria-label="tr('保存草稿的资料库')" :disabled="busy||!!current.payload.document_id" :options="libraries.map(item=>({value:item.id,label:item.name}))"/></UiField><p class="footnote">{{ tr('保存为私人草稿，复用文档自动保存；核对后由你发布。') }}</p></template>
   <template v-else><UiField><template #label>{{ tr('待办清单') }}</template><UiSelect v-model="list" :aria-label="tr('创建待办的清单')" :disabled="busy||confirming" :options="lists.map(item=>({value:item.id,label:item.name}))" @change="confirming=false"/></UiField><p class="footnote">{{ tr('只创建勾选的 {0} 项待办，不会自动分配给 AI 执行。', selected.length) }}</p></template>
   <p v-if="confirming" role="status">{{ tr('确认将 {0} 项待办创建到“{1}”？', selected.length, lists.find(item=>item.id===list)?.name) }}</p>
   <div class="assistant-artifact-actions"><UiButton v-if="!confirming" :disabled="busy" @click="act('reject')">{{ tr('拒绝提案') }}</UiButton><UiButton v-if="current.kind==='document'" class="primary" :disabled="busy||!available||!library" @click="act('draft')">{{busy?tr('正在保存…'):current.payload.document_id?tr('确认并保存修改草稿'):tr('保存为文档草稿')}}</UiButton><template v-else><UiButton v-if="confirming" :disabled="busy" @click="confirming=false">{{ tr('返回核对') }}</UiButton><UiButton class="primary" :disabled="busy||!available||!list||!selected.length" @click="confirming?act('todos'):confirming=true">{{busy?tr('正在创建…'):confirming?tr('确认创建'):tr('创建所选待办')}}</UiButton></template></div>
  </div>
 </aside>
</template>
