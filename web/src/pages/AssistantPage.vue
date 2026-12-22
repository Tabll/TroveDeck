<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDown, BookOpen, Brain, Layers, X, CheckCheck, History, Plus, Search, Settings2, Wallet, PanelRight } from '@lucide/vue'
import { api, query as queryApi, assistantMutation, attempt, ui } from '../api'
import { activeStates, applyAssistantEvent, type AssistantImage } from '../assistant'
import { conversationTarget, type ConversationOperation } from '../conversationSelection'
import { allSources, type SourceScope } from '../assistantResults'
import AssistantSourceScope from '../components/AssistantSourceScope.vue'
import AssistantSourcePanel from '../components/AssistantSourcePanel.vue'
import AssistantArtifactPanel from '../components/AssistantArtifactPanel.vue'
import AssistantComposer from '../components/AssistantComposer.vue'
import AssistantHistory from '../components/AssistantHistory.vue'
import AssistantMemoryPanel from '../components/AssistantMemoryPanel.vue'
import AssistantContextPanel from '../components/AssistantContextPanel.vue'
import AssistantTurn from '../components/AssistantTurn.vue'
const sourceScope=ref<SourceScope>(allSources()),sourceId=ref(''),resultsOpen=ref(false),artifactId=ref(''),resultsRevision=ref(0)
const narrowSources=computed(()=>sourceScope.value.mode!=='all')
watch(narrowSources,value=>{if(value){externals.value={};modules.value.web=false}})
function openArtifact(id:string){artifactId.value='';resultsOpen.value=true;nextTick(()=>{artifactId.value=id})}
async function refreshResults(){if(!conversation.value)return;await attempt(async()=>{const data=await api('assistant/conversations/'+conversation.value.id+'/artifacts');const byId=new Map(data.items.map((item:any)=>[item.id,item]));for(const run of runs.value)run.artifacts=(run.artifacts||[]).map((item:any)=>byId.get(item.id)||item);resultsRevision.value++})}
const compactResults=ref(window.innerWidth<1100)
function resizeResults(){compactResults.value=window.innerWidth<1100}
const route=useRoute(), router=useRouter()
const connections=ref<any[]>([]), conversation=ref<any>(null), runs=ref<any[]>([]), usage=ref<any[]>([])
const globalActive=ref<any>(null), loadError=ref('')
const modelId=ref(''), effort=ref('default'), prompt=ref(''), busy=ref(false), loading=ref(true), streamError=ref(''), drawer=ref(false), hasMore=ref(false)
const modules=ref<Record<string,boolean>>({knowledge:true,todos:true,finance:true,calendar:true,secret_metadata:false,web:false}), externals=ref<Record<string,boolean>>({})
const images=ref<AssistantImage[]>([])
const memoryOpen=ref(false),contextOpen=ref(false),memorySeed=ref<any>(undefined),memorySettings=ref<any>(null),useMemory=ref(true),memoryLibraries=ref<string[]>([]),libraries=ref<any[]>([]),usedMemories=ref<any[]|null>(null)
const contextInfo=computed(()=>runs.value.at(-1)?.context_info)
async function loadMemory(){await attempt(async()=>{memorySettings.value=await api('assistant/memory-settings');libraries.value=(await queryApi('kb_list_libraries')).items})}
async function memoryChanged(){const choice=useMemory.value,scopes=[...memoryLibraries.value];await loadMemory();await refreshHistory();if(conversation.value&&!active.value)await selectConversation(conversation.value.id);useMemory.value=choice;memoryLibraries.value=scopes}
function openMemory(seed?:any){memorySeed.value=seed;memoryOpen.value=true}
async function showUsed(run:any){await attempt(async()=>{usedMemories.value=(await api('assistant/runs/'+run.id+'/memories')).items})}
async function compact(){contextOpen.value=false;await send(true)}

const models=computed(()=>connections.value.filter(c=>c.kind==='model')), mcp=computed(()=>connections.value.filter(c=>c.kind==='mcp'))
const model=computed(()=>models.value.find(m=>m.id===modelId.value)), active=computed(()=>runs.value.find(r=>activeStates.includes(r.state)))
const elsewhere=computed(()=>globalActive.value&&activeStates.includes(globalActive.value.state)&&globalActive.value.conversation_id!==conversation.value?.id?globalActive.value:null)
const composer=ref<any>()
const feed=ref<HTMLElement>(), follow=ref(true), requestKey=ref(''), failedPayload=ref<any>(null)
let source:EventSource|null=null, disposed=false, selection=0, historyRequest=0, olderLoading=false
watch(modelId,()=>{effort.value=model.value?.default_reasoning||'default'},{flush:'sync'})
function restoreSelection(run:any){
 if(!run||prompt.value.trim()||images.value.length)return
 sourceScope.value=run.source_scope?.mode?run.source_scope:allSources()
 const found=models.value.find(m=>m.id===run.connection_id)
 if(found){modelId.value=found.id;effort.value=found.reasoning_options.includes(run.reasoning)?run.reasoning:found.default_reasoning}
 modules.value=Object.fromEntries(Object.keys(modules.value).map(id=>[id,run.modules.includes(id)]))
 externals.value=Object.fromEntries(mcp.value.map(c=>[c.id,run.external_ids.includes(c.id)]))
}
function suggest(text:string){prompt.value=text;nextTick(()=>{composer.value?.focus()})}
function closeStream(){source?.close();source=null}
function scroll(){if(follow.value)nextTick(()=>{const pending=feed.value?.querySelector<HTMLElement>('.needs-approval');if(pending){feed.value?.scrollTo({top:pending.offsetTop-(feed.value?.offsetTop||0)-12,behavior:'instant'})}else feed.value?.scrollTo({top:feed.value.scrollHeight,behavior:'instant'})})}
function onScroll(){const e=feed.value;if(e)follow.value=e.scrollHeight-e.scrollTop-e.clientHeight<100}
function connect(run:any){
 closeStream();streamError.value=''
 if(disposed||!['queued','running'].includes(run.state))return
 source=new EventSource(`/api/v1/assistant/runs/${run.id}/events?after=${run.event_seq}`)
 source.onmessage=e=>{try{const event=JSON.parse(e.data);applyAssistantEvent(run,event,usage.value);if(event.kind==='artifact'){resultsRevision.value++;if(!resultsOpen.value)openArtifact(event.payload.id)}scroll();if(!['queued','running'].includes(run.state)){closeStream();void refreshHistory()}}catch(error:any){closeStream();streamError.value=error.message}}
 source.addEventListener('auth-expired',()=>{closeStream();streamError.value='登录已过期，请重新登录';void attempt(async()=>{ui.user=await api('auth/me')})})
 source.onopen=()=>{streamError.value=''}
 source.onerror=()=>{streamError.value='连接暂时中断，正在重新连接。已保存的操作不会重复执行。'}
}
async function refreshHistory(){const current=++historyRequest;const data=await api('assistant/conversations');if(disposed||current!==historyRequest)return;globalActive.value=data.active_run;return data}
async function selectConversation(id:string){if(busy.value)return;const current=++selection;closeStream();await attempt(async()=>{const data=await api('assistant/conversations/'+id);if(disposed||current!==selection)return;conversation.value=data;resultsOpen.value=false;artifactId.value='';useMemory.value=data.runs.at(-1)?.context_info?.use_memory??true;memoryLibraries.value=data.runs.at(-1)?.context_info?.memory_libraries||[];void router.replace({path:'/assistant',query:{conversation:id}});runs.value=data.runs;restoreSelection([...data.runs].reverse().find((run:any)=>!run.context_info?.force_compact));usage.value=data.usage;hasMore.value=data.has_more;drawer.value=false;follow.value=true;scroll();if(active.value)connect(active.value)})}
async function older(){if(!conversation.value||!runs.value.length||olderLoading)return;const current=selection;olderLoading=true;try{await attempt(async()=>{const data=await api(`assistant/conversations/${conversation.value.id}?before=${encodeURIComponent(runs.value[0].created_at)}`);if(disposed||current!==selection)return;runs.value=[...data.runs,...runs.value];usage.value=[...data.usage,...usage.value];hasMore.value=data.has_more})}finally{olderLoading=false}}
function newConversation(){if(busy.value)return;if(active.value||elsewhere.value){ui.error='请先处理审批或停止当前执行，再新建对话。';return}selection++;closeStream();conversation.value=null;runs.value=[];usage.value=[];prompt.value='';sourceScope.value=allSources();resultsOpen.value=false;artifactId.value='';composer.value?.clearImages();drawer.value=false;streamError.value='';hasMore.value=false;void router.replace('/assistant')}
async function send(forceCompact=false){
 if(busy.value||active.value||elsewhere.value||!modelId.value||(!forceCompact&&((!prompt.value.trim()&&!images.value.length)||images.value.some(i=>i.status!=='ready'))))return
 busy.value=true
 await attempt(async()=>{
  if(!conversation.value)conversation.value=await api('assistant/conversations',{method:'POST',body:JSON.stringify({id:crypto.randomUUID()})})
  void router.replace({path:'/assistant',query:{conversation:conversation.value.id}})
  const payload={source_scope:sourceScope.value,use_memory:useMemory.value&&!narrowSources.value,memory_libraries:memoryLibraries.value,force_compact:forceCompact,conversation_id:conversation.value.id,connection_id:modelId.value,prompt:forceCompact?'请整理当前对话的上下文，保留关键约定与任务进度。':prompt.value,reasoning:effort.value,modules:forceCompact?[]:Object.keys(modules.value).filter(k=>modules.value[k]),external_ids:forceCompact||narrowSources.value?[]:Object.keys(externals.value).filter(k=>externals.value[k]),image_ids:forceCompact?[]:images.value.map(i=>i.id)}
  if(JSON.stringify(payload)!==JSON.stringify(failedPayload.value)){requestKey.value=crypto.randomUUID();failedPayload.value=payload}
  const result=await api('assistant/runs',{method:'POST',body:JSON.stringify(payload),headers:{'Idempotency-Key':requestKey.value}})
  requestKey.value='';failedPayload.value=null;if(!forceCompact){prompt.value='';images.value=[]}runs.value.push(result);globalActive.value=result;follow.value=true;scroll();connect(runs.value[runs.value.length-1]);void refreshHistory()
 });busy.value=false
}
async function decide(block:any,allow:boolean){busy.value=true;await attempt(async()=>{const result=await api('assistant/approvals/'+block.id,{method:'POST',body:JSON.stringify({allow,fingerprint:block.fingerprint})});const index=runs.value.findIndex(r=>r.id===result.id);runs.value[index]=result;connect(runs.value[index])});busy.value=false}
async function stop(){if(!active.value)return;busy.value=true;await attempt(async()=>{const result=await api(`assistant/runs/${active.value.id}/stop`,{method:'POST'});const i=runs.value.findIndex(r=>r.id===result.id);runs.value[i]=result;closeStream()});busy.value=false}
async function historyChanged(result:{operation:ConversationOperation;items:{id:string;version:number}[]}){
 const current=result.items.find(item=>item.id===conversation.value?.id)
 if(current){
  if(result.operation==='delete'){selection++;closeStream();conversation.value=null;runs.value=[];usage.value=[];hasMore.value=false;streamError.value='';requestKey.value='';failedPayload.value=null;void router.replace('/assistant')}
  else conversation.value={...conversation.value,archived:result.operation==='archive',version:current.version}
 }
 await attempt(()=>refreshHistory())
}
async function restoreCurrent(){if(!conversation.value||busy.value)return;busy.value=true;await attempt(async()=>{const result=await assistantMutation('conversations/batch',{operation:'restore',items:[conversationTarget(conversation.value)],confirm_delete:false});await historyChanged(result)});busy.value=false}
async function reconnect(){if(conversation.value)await selectConversation(conversation.value.id)}
async function loadInitial(){void loadMemory();loading.value=true;loadError.value='';try{connections.value=(await api('assistant/connections')).items;modelId.value=models.value[0]?.id||'';const history=await refreshHistory();const id=String(route.query.conversation||history?.active_run?.conversation_id||'');if(id)await selectConversation(id)}catch(error:any){loadError.value=error.message==='Failed to fetch'?'网络未连接，请恢复后重试。':error.message}finally{loading.value=false}}
onMounted(()=>{window.addEventListener('resize',resizeResults);void loadInitial();if(route.query.source)sourceId.value=String(route.query.source)})
onUnmounted(()=>{window.removeEventListener('resize',resizeResults);disposed=true;closeStream()})
</script>
<template>
 <section class="assistant-page" aria-label="智能助手">
 <h1 class="screen-reader">智能助手</h1>
 <header class="assistant-toolbar" aria-label="对话操作"><UiButton v-if="conversation" class="assistant-header-button" :aria-pressed="resultsOpen" aria-label="打开成果面板" @click="resultsOpen=!resultsOpen"><PanelRight :size="18"/><span>成果</span></UiButton><UiButton class="assistant-header-button assistant-mobile-tool" aria-label="全局搜索" title="全局搜索" @click="router.push('/search')"><Search :size="18"/></UiButton><UiButton class="assistant-header-button assistant-mobile-tool" aria-label="个人设置" title="个人设置" @click="router.push('/settings')"><Settings2 :size="18"/></UiButton><UiButton class="assistant-header-button" aria-label="对话记录" title="对话记录" @click="drawer=true"><History :size="18"/><span>对话记录</span></UiButton><UiButton class="assistant-header-button" aria-label="新对话" title="新对话" @click="newConversation"><Plus :size="18"/><span>新对话</span></UiButton></header>
 <div v-if="loading" class="empty">正在准备助手…</div>
 <div v-else-if="loadError" class="read-feedback read-error" role="alert"><div><strong>读取未完成</strong><p>{{loadError}}</p></div><UiButton @click="loadInitial">重新读取</UiButton></div>
 <div v-else class="assistant-results-layout" :class="{'has-results':resultsOpen&&conversation}"><div class="assistant-workspace" :inert="resultsOpen&&compactResults" :aria-hidden="resultsOpen&&compactResults||undefined">
  <div class="assistant-feed-region">
  <div ref="feed" class="assistant-feed" tabindex="0" aria-label="对话内容" @scroll="onScroll">
   <div v-if="!runs.length" class="assistant-welcome"><h2>有什么我可以帮你？</h2><div class="assistant-suggestions"><UiButton @click="suggest('帮我查找知识库里最近更新的资料，并说明各自的主题。')"><BookOpen :size="17"/>查找资料</UiButton><UiButton @click="suggest('帮我看看今天和近期需要处理的待办，建议一个优先顺序。')"><CheckCheck :size="17"/>整理待办</UiButton><UiButton @click="suggest('根据我的账本，统计本月的收支和主要支出分类。')"><Wallet :size="17"/>查看账本</UiButton></div><p v-if="!models.length" class="assistant-not-configured">管理员尚未启用模型。配置完成后即可在这里使用。<RouterLink v-if="ui.user.admin" to="/admin#assistant-config">前往管理员配置 <Settings2 :size="14"/></RouterLink></p></div>
   <UiButton v-if="hasMore" @click="older">加载更早消息</UiButton>
   <AssistantTurn v-for="run in runs" :key="run.id" :run="run" :usage="usage.filter(u=>u.run_id===run.id)" :busy="busy" @decide="decide" @save-memory="openMemory" @memory="openMemory()" @used-memories="showUsed" @source="sourceId=$event" @artifact="openArtifact"/>

  </div>
  <button v-if="!follow&&runs.length" type="button" class="assistant-jump" aria-label="回到最新消息" @click="follow=true;scroll()"><ArrowDown :size="19"/></button>
  </div>
  <div v-if="streamError" class="assistant-stream-notice" role="status">{{streamError}} <UiButton @click="reconnect">重新载入</UiButton></div>
  <div v-if="conversation?.archived" class="assistant-stream-notice">此对话已归档。<UiButton :disabled="busy" @click="restoreCurrent">恢复对话</UiButton></div>
  <div v-else-if="elsewhere" class="assistant-stream-notice">另一个对话正在执行或等待审批。<UiButton @click="selectConversation(elsewhere.conversation_id)">返回当前执行</UiButton></div>
  <AssistantComposer v-if="!conversation?.archived&&!elsewhere" ref="composer" v-model="prompt" v-model:model-id="modelId" v-model:effort="effort" v-model:modules="modules" v-model:externals="externals" v-model:images="images" :models="models" :mcp="mcp" :speech="connections.find(c=>c.kind==='speech')" :context-key="conversation?.id||'new'" :web-available="connections.some(c=>c.kind==='web'&&(c.search_enabled||c.fetch_enabled))" :busy="busy" :active="active" :restricted="narrowSources" @send="send()" @stop="stop"><template #context><AssistantSourceScope v-model="sourceScope" :disabled="busy||!!active"/><div class="assistant-memory-tools"><button type="button" class="assistant-quiet-button" :class="{'is-off':!useMemory||!memorySettings?.enabled}" :disabled="busy||!!active||narrowSources" :aria-pressed="useMemory&&!!memorySettings?.enabled" :title="memorySettings?.enabled?'切换本次对话是否使用长期记忆':'管理我的长期记忆'" @click="memorySettings?.enabled?useMemory=!useMemory:openMemory()"><Brain :size="16"/>{{narrowSources?'记忆暂停':useMemory&&memorySettings?.enabled?'记忆已开启':'记忆关闭'}}</button><button type="button" class="assistant-quiet-button" aria-label="管理记忆与使用范围" @click="openMemory()"><Settings2 :size="14"/></button><button v-if="conversation" type="button" class="assistant-quiet-button" aria-label="查看上下文与对话重点" @click="contextOpen=true"><Layers :size="15"/><span>{{contextInfo?.state==='compacting'?'正在整理…':contextInfo?.capacity_verified?`上下文 ${Math.min(100,Math.round(100*contextInfo.input_estimate/contextInfo.input_limit))}%`:'上下文'}}</span></button></div></template></AssistantComposer>

 </div>
 <AssistantArtifactPanel v-if="resultsOpen&&conversation" :key="conversation.id" :conversation-id="conversation.id" :revision="resultsRevision" :initial-id="artifactId" @close="resultsOpen=false" @source="sourceId=$event" @changed="refreshResults"/>
 </div>
 <AssistantSourcePanel v-if="sourceId" :source-id="sourceId" @close="sourceId=''"/>
 <div v-if="memoryOpen" class="modal-backdrop" @click.self="memoryOpen=false"><UiDialog class="modal memory-dialog" aria-label="我的 AI 记忆"><div class="modal-head"><h2>我的 AI 记忆</h2><UiButton class="icon-button" aria-label="关闭记忆管理" @click="memoryOpen=false"><X :size="20"/></UiButton></div><div class="modal-body"><div v-if="memorySettings?.enabled" class="form-stack"><p class="footnote">本对话允许使用哪些资料库的记忆？全局偏好无需勾选。</p><div class="memory-actions"><UiCheckbox v-for="library in libraries" :key="library.id" :disabled="!!active" :model-value="memoryLibraries.includes(library.id)" @update:model-value="memoryLibraries=$event?[...memoryLibraries,library.id]:memoryLibraries.filter(id=>id!==library.id)">{{library.name}}</UiCheckbox></div></div><AssistantMemoryPanel :seed="memorySeed" @changed="memoryChanged"/></div></UiDialog></div>
 <div v-if="contextOpen&&conversation" class="modal-backdrop" @click.self="contextOpen=false"><UiDialog class="modal memory-dialog" aria-label="对话上下文"><div class="modal-head"><h2>对话上下文</h2><UiButton class="icon-button" aria-label="关闭上下文" @click="contextOpen=false"><X :size="20"/></UiButton></div><div class="modal-body"><AssistantContextPanel :conversation-id="conversation.id" :info="contextInfo" :busy="busy||!!active" @compact="compact"/></div></UiDialog></div>
 <div v-if="usedMemories" class="modal-backdrop" @click.self="usedMemories=null"><UiDialog class="modal" aria-label="本次使用的记忆"><div class="modal-head"><h2>本次使用的记忆</h2><UiButton class="icon-button" aria-label="关闭已用记忆" @click="usedMemories=null"><X :size="20"/></UiButton></div><div class="modal-body"><p v-for="item in usedMemories" :key="item.id" class="memory-content">{{item.content}}</p><p class="footnote">包含本次直接采用或通过近期上下文保留的记忆。已更改或删除的版本不再回显。</p></div></UiDialog></div>
 <AssistantHistory v-if="drawer" :current-id="conversation?.id" :busy="busy" @close="drawer=false" @select="selectConversation" @new="newConversation" @changed="historyChanged"/>
 </section>
</template>
