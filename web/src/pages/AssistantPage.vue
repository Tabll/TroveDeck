<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDown, ArrowRight, BookOpen, Brain, CircleCheck, Layers, Settings2, Wallet, X } from '@lucide/vue'
import type { Layout, Mark } from '../assistantAppearance'
import type { RecentConversation } from '../navigation'
import AssistantMark from '../components/AssistantMark.vue'
import AssistantMotionPicker from '../components/AssistantMotionPicker.vue'
import AssistantToolbar from '../components/AssistantToolbar.vue'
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
defineProps<{ pinned: boolean }>()
defineEmits<{ sidebar: [] }>()
const layout = defineModel<Layout>('layout', { required: true })
const mark = defineModel<Mark>('mark', { required: true })
const reduced = defineModel<boolean>('reduced', { required: true })
const motionOpen = ref(false)
const recent = ref<RecentConversation[]>([])
const currentId = computed(() => conversation.value?.id)
const activeId = computed(() => active.value?.conversation_id || globalActive.value?.conversation_id)
const locked = computed(() => busy.value || loading.value || selecting.value)
const selecting = ref(false)
const suggestions = computed(() => [
  { title: tr('查找最近的资料'), detail: tr('知识库'), icon: BookOpen, text: tr('帮我查找知识库里最近更新的资料，并说明各自的主题。') },
  { title: tr('梳理今天的安排'), detail: tr('日历与待办'), icon: CircleCheck, text: tr('帮我看看今天的日程和近期需要处理的待办，建议一个优先顺序。') },
  { title: tr('分析本月收支'), detail: tr('账本'), icon: Wallet, text: tr('根据我的账本，统计本月的收支和主要支出分类。') },
])
defineExpose({ recent, currentId, activeId, locked, newConversation, selectConversation, openHistory: () => { drawer.value = true } })

const sourceScope=ref<SourceScope>(allSources()),sourceId=ref(''),resultsOpen=ref(false),artifactId=ref(''),resultsRevision=ref(0)
const narrowSources=computed(()=>sourceScope.value.mode!=='all')
watch(narrowSources,value=>{if(value){externals.value={};modules.value.web=false}})
const artifactPanel = ref<InstanceType<typeof AssistantArtifactPanel>>()
function openArtifact(id: string) {
  artifactId.value = ''
  resultsOpen.value = true
  const owner = currentId.value
  nextTick(() => { if (currentId.value === owner && resultsOpen.value) artifactId.value = id })
}
async function refreshResults() {
  const id = currentId.value
  if (!id) return
  await attempt(async () => {
    const data = await api('assistant/conversations/' + id + '/artifacts')
    if (disposed || currentId.value !== id) return
    const byId = new Map(data.items.map((item: any) => [item.id, item]))
    for (const run of runs.value) run.artifacts = (run.artifacts || []).map((item: any) => byId.get(item.id) || item)
    resultsRevision.value++
  })
}
const compactResults = ref(window.innerWidth <= 1100)
function resizeResults() { compactResults.value = window.innerWidth <= 1100 }
const showResults = computed(() => resultsOpen.value && !!conversation.value)
function resetResults() {
  resultsOpen.value = layout.value === 'desk' && !compactResults.value
  artifactId.value = ''
}
watch(layout, resetResults)
watch(compactResults, compact => {
  if (!compact && layout.value === 'desk') resultsOpen.value = true
})
watch(showResults, open => { if (!open) artifactId.value = '' })
resetResults()
const route=useRoute(), router=useRouter()
const connections=ref<any[]>([]), conversation=ref<any>(null), runs=ref<any[]>([]), usage=ref<any[]>([])
const globalActive=ref<any>(null), loadError=ref('')
const modelId=ref(''), effort=ref('default'), prompt=ref(''), busy=ref(false), loading=ref(true), streamError=ref(''), drawer=ref(false), hasMore=ref(false)
const modules=ref<Record<string,boolean>>({knowledge:true,todos:true,finance:true,calendar:true,secret_metadata:false,web:false}), externals=ref<Record<string,boolean>>({})
const images=ref<AssistantImage[]>([])
const memoryOpen=ref(false),contextOpen=ref(false),memorySeed=ref<any>(undefined),memorySettings=ref<any>(null),useMemory=ref(true),memoryLibraries=ref<string[]>([]),libraries=ref<any[]>([]),usedMemories=ref<any[]|null>(null)
const conversationSources = computed(() => [...new Map(runs.value.flatMap(run => run.sources || []).map(source => [source.id, source])).values()].reverse())
const contextInfo=computed(()=>runs.value.at(-1)?.context_info)
async function loadMemory(){await attempt(async()=>{memorySettings.value=await api('assistant/memory-settings');libraries.value=(await queryApi('kb_list_libraries')).items})}
async function memoryChanged(){const choice=useMemory.value,scopes=[...memoryLibraries.value];await loadMemory();await refreshHistory();if(conversation.value&&!active.value)await selectConversation(conversation.value.id);useMemory.value=choice;memoryLibraries.value=scopes}
function openMemory(seed?:any){memorySeed.value=seed;memoryOpen.value=true}
async function showUsed(run:any){await attempt(async()=>{usedMemories.value=(await api('assistant/runs/'+run.id+'/memories')).items})}
async function compact(){contextOpen.value=false;await send(true)}

const models=computed(()=>connections.value.filter(c=>c.kind==='model')), mcp=computed(()=>connections.value.filter(c=>c.kind==='mcp'))
const model=computed(()=>models.value.find(m=>m.id===modelId.value)), active=computed(()=>runs.value.find(r=>activeStates.includes(r.state)))
const elsewhere=computed(()=>globalActive.value&&activeStates.includes(globalActive.value.state)&&globalActive.value.conversation_id!==conversation.value?.id?globalActive.value:null)
const composer = ref<InstanceType<typeof AssistantComposer>>()
const content = ref<HTMLElement>()
const conversationTitle = computed(() => recent.value.find(item => item.id === currentId.value)?.title ||
  conversation.value?.title || runs.value[0]?.prompt?.slice(0, 60))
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
let scrollFrame = 0
const awayFromEnd = ref(false)
function pauseFollowing(event: Event) {
  if ((event.target as Element).closest('.activity button, summary')) {
    follow.value = false
    cancelAnimationFrame(scrollFrame)
    scrollFrame = 0
  }
}
function updateDistance() {
  const element = feed.value
  awayFromEnd.value = !!element && element.scrollHeight - element.scrollTop - element.clientHeight >= 84
}
function scroll(force = false) {
  if (force) { follow.value = true; awayFromEnd.value = false }
  if (!follow.value || disposed || scrollFrame) return
  scrollFrame = requestAnimationFrame(() => {
    scrollFrame = 0
    const element = feed.value
    if (!element || !follow.value) return
    const pending = element.querySelector<HTMLElement>('.needs-approval')
    if (pending) {
      const offset = pending.getBoundingClientRect().top - element.getBoundingClientRect().top
      element.scrollTop += offset - 12
    } else element.scrollTop = element.scrollHeight
  })
}
function onScroll() {
  const element = feed.value
  if (!element || scrollFrame) return
  updateDistance()
  follow.value = !awayFromEnd.value
}
watch(content, (element, _, cleanup) => {
  if (!element) return
  scroll(true)
  const observer = new ResizeObserver(() => {
    updateDistance()
    if (active.value) scroll()
  })
  observer.observe(element)
  cleanup(() => observer.disconnect())
}, { flush: 'post' })
function connect(run: any) {
  closeStream()
  streamError.value = ''
  if (disposed || !['queued','running'].includes(run.state)) return
  const stream = new EventSource('/api/v1/assistant/runs/' + run.id + '/events?after=' + run.event_seq)
  source = stream
  stream.onmessage = e => {
    if (source !== stream) return
    try {
      const event = JSON.parse(e.data)
      if (!applyAssistantEvent(run, event, usage.value)) return
      if (event.kind === 'artifact') {
        resultsRevision.value++
        // An incoming proposal must never cover an approval or replace a review in progress.
        if (showResults.value && !compactResults.value && !artifactId.value && artifactPanel.value?.canPreview()) artifactId.value = event.payload.id
      }
      scroll()
      if (!['queued','running'].includes(run.state)) {
        closeStream()
        globalActive.value = activeStates.includes(run.state) ? run : null
        syncHistory()
      }
    } catch (error: any) { closeStream(); streamError.value = error.message }
  }
  stream.addEventListener('auth-expired', () => {
    if (source !== stream) return
    closeStream()
    streamError.value = tr('登录已过期，请重新登录')
    void attempt(async () => { ui.user = await api('auth/me') })
  })
  stream.onopen = () => { if (source === stream) streamError.value = '' }
  stream.onerror = () => {
    if (source === stream) streamError.value = tr('连接暂时中断，正在重新连接。已保存的操作不会重复执行。')
  }
}
function syncHistory() {
  // A background refresh must not dismiss an unrelated alert or interrupt a new page.
  void refreshHistory().catch(() => {
    if (!disposed && !ui.error) ui.error = tr('最近对话未能刷新，请打开对话记录重试。')
  })
}
async function refreshHistory() {
  const current = ++historyRequest
  const data = await api('assistant/conversations')
  if (disposed || current !== historyRequest) return
  globalActive.value = data.active_run
  recent.value = data.items.slice(0, 8)
  return data
}
const switchTarget = ref<{ id?: string }>()
function confirmDiscard() {
  const target = switchTarget.value
  switchTarget.value = undefined
  if (target?.id) void selectConversation(target.id, true)
  else if (target) newConversation(true)
}
function discardDraft() {
  prompt.value = ''
  composer.value?.clearImages()
  failedPayload.value = null
  requestKey.value = ''
}
async function selectConversation(id: string, discard = false) {
  if (disposed || busy.value) return
  if (!discard && currentId.value !== id && (prompt.value.trim() || images.value.length)) {
    switchTarget.value = { id }
    return
  }
  const current = ++selection
  selecting.value = true
  try {
    await attempt(async () => {
      const data = await api('assistant/conversations/' + id)
      if (disposed || current !== selection) return
      closeStream()
      if (currentId.value !== id) {
        discardDraft()
        sourceScope.value = allSources()
        resetResults()
      }
      conversation.value = data
      useMemory.value = data.runs.at(-1)?.context_info?.use_memory ?? true
      memoryLibraries.value = data.runs.at(-1)?.context_info?.memory_libraries || []
      void router.replace({path:'/assistant', query:{conversation:id}})
      runs.value = data.runs
      restoreSelection([...data.runs].reverse().find((run: any) => !run.context_info?.force_compact))
      usage.value = data.usage
      hasMore.value = data.has_more
      drawer.value = false
      streamError.value = ''
      scroll(true)
      if (active.value) connect(active.value)
    })
  } finally { if (current === selection) selecting.value = false }
}
async function older() {
  if (!conversation.value || !runs.value.length || olderLoading) return
  const current = selection
  olderLoading = true
  try {
    await attempt(async () => {
      const before = encodeURIComponent(runs.value[0].created_at)
      const data = await api('assistant/conversations/' + currentId.value + '?before=' + before)
      if (disposed || current !== selection || !feed.value) return
      const height = feed.value.scrollHeight
      follow.value = false
      runs.value = [...data.runs, ...runs.value]
      usage.value = [...data.usage, ...usage.value]
      hasMore.value = data.has_more
      await nextTick()
      if (feed.value && current === selection) feed.value.scrollTop += feed.value.scrollHeight - height
    })
  } finally { olderLoading = false }
}
function newConversation(discard = false) {
  if (locked.value) return
  if (active.value || elsewhere.value) { ui.error = tr('请先处理审批或停止当前执行，再新建对话。'); return }
  if (!discard && (prompt.value.trim() || images.value.length)) {
    switchTarget.value = {}
    return
  }
  selection++
  closeStream()
  conversation.value = null
  runs.value = []
  usage.value = []
  discardDraft()
  sourceScope.value = allSources()
  resetResults()
  drawer.value = false
  streamError.value = ''
  hasMore.value = false
  void router.replace('/assistant')
  nextTick(() => composer.value?.focus())
}
async function send(forceCompact=false){
 if(locked.value||active.value||elsewhere.value||!modelId.value||(!forceCompact&&((!prompt.value.trim()&&!images.value.length)||images.value.some(i=>i.status!=='ready'))))return
 busy.value=true
 await attempt(async()=>{
  if(!conversation.value)conversation.value=await api('assistant/conversations',{method:'POST',body:JSON.stringify({id:crypto.randomUUID()})})
  if (disposed) return
  void router.replace({path:'/assistant',query:{conversation:conversation.value.id}})
  const payload={source_scope:sourceScope.value,use_memory:useMemory.value&&!narrowSources.value,memory_libraries:memoryLibraries.value,force_compact:forceCompact,conversation_id:conversation.value.id,connection_id:modelId.value,prompt:forceCompact?tr('请整理当前对话的上下文，保留关键约定与任务进度。'):prompt.value,reasoning:effort.value,modules:forceCompact?[]:Object.keys(modules.value).filter(k=>modules.value[k]),external_ids:forceCompact||narrowSources.value?[]:Object.keys(externals.value).filter(k=>externals.value[k]),image_ids:forceCompact?[]:images.value.map(i=>i.id)}
  if(JSON.stringify(payload)!==JSON.stringify(failedPayload.value)){requestKey.value=crypto.randomUUID();failedPayload.value=payload}
  const result=await api('assistant/runs',{method:'POST',body:JSON.stringify(payload),headers:{'Idempotency-Key':requestKey.value}})
  if (disposed) return
  requestKey.value='';failedPayload.value=null;if(!forceCompact){prompt.value='';images.value=[]}runs.value.push(result);globalActive.value=result;follow.value=true;scroll();connect(runs.value[runs.value.length-1]);syncHistory()
 });busy.value=false
}
async function runAction(path: string, body?: object) {
  if (locked.value || !active.value) return
  const id = active.value.id
  busy.value = true
  try {
    const result = await api(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined })
    if (disposed || result.id !== id) return
    const index = runs.value.findIndex(run => run.id === id)
    if (index < 0) return
    runs.value[index] = result
    globalActive.value = activeStates.includes(result.state) ? result : null
    connect(runs.value[index])
    syncHistory()
    scroll(true)
    await nextTick()
    feed.value?.focus({preventScroll:true})
  } catch (error: any) {
    if (disposed) return
    closeStream()
    streamError.value = error.status && error.status < 500 ? error.message : tr('操作结果尚未确认，请重新载入对话核对状态。')
  } finally { busy.value = false }
}
async function decide(block: any, allow: boolean) {
  if (streamError.value || block.state !== 'pending' || active.value?.state !== 'awaiting_approval') return
  if (!active.value.blocks.some((item: any) => item.id === block.id && item.fingerprint === block.fingerprint && item.state === 'pending')) return
  await runAction('assistant/approvals/' + block.id, {allow, fingerprint: block.fingerprint})
}
async function stop() {
  if (active.value) await runAction('assistant/runs/' + active.value.id + '/stop')
}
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
async function loadInitial(){void loadMemory();loading.value=true;loadError.value='';try{connections.value=(await api('assistant/connections')).items;modelId.value=models.value[0]?.id||'';const history=await refreshHistory();const id=String(route.query.conversation||history?.active_run?.conversation_id||'');if(id)await selectConversation(id)}catch(error:any){loadError.value=error.message==='Failed to fetch'?tr('网络未连接，请恢复后重试。'):error.message}finally{loading.value=false}}
onMounted(()=>{window.addEventListener('resize',resizeResults);void loadInitial();if(route.query.source)sourceId.value=String(route.query.source)})
onUnmounted(()=>{window.removeEventListener('resize',resizeResults);disposed=true;cancelAnimationFrame(scrollFrame);closeStream()})
</script>
<template>
 <section class="assistant-page" :aria-label="tr('智能助手')">
 <AssistantToolbar v-model:layout="layout" :title="conversationTitle" :pinned="pinned" :busy="locked"
   :has-conversation="!!conversation" :results-open="showResults" @sidebar="$emit('sidebar')"
   @create="newConversation" @results="resultsOpen = !resultsOpen" @history="drawer = true"/>
 <div v-if="loading" class="empty" role="status"><AssistantMark :kind="mark" active/>{{ tr('正在准备助手…') }}</div>
 <div v-else-if="loadError" class="read-feedback read-error" role="alert"><div><strong>{{ tr('读取未完成') }}</strong><p>{{loadError}}</p></div><UiButton @click="loadInitial">{{ tr('重新读取') }}</UiButton></div>
 <div v-else class="assistant-results-layout" :class="{ 'has-results': showResults, 'is-compact': compactResults }">
 <div class="assistant-workspace">
  <div class="assistant-feed-region">
  <div ref="feed" class="assistant-feed" tabindex="0" :aria-label="tr('对话内容')" @scroll.passive="onScroll" @click.capture="pauseFollowing">
   <div ref="content" class="assistant-feed-content" :class="{ 'is-empty': !runs.length }">
   <div v-if="!runs.length" class="assistant-welcome">
    <AssistantMark :kind="mark" active :size="42"/>
    <h2>{{ tr('今天想处理什么？') }}</h2>
    <p>{{ tr('选择一个起点，或直接写下你的问题。') }}</p>
    <div class="assistant-suggestions">
      <UiButton v-for="item in suggestions" :key="item.title" type="button" @click="suggest(item.text)">
        <component :is="item.icon" :size="19"/><span>{{ item.title }}<small>{{ item.detail }}</small></span><ArrowRight :size="16"/>
      </UiButton>
    </div>
    <p v-if="!models.length" class="assistant-not-configured">{{ tr('管理员尚未启用模型。配置完成后即可在这里使用。') }}<RouterLink v-if="ui.user.admin" to="/admin#assistant-config">{{ tr('前往管理员配置') }} <Settings2 :size="14"/></RouterLink></p></div>
   <UiButton v-if="hasMore" class="earlier-messages" @click="older">{{ tr('加载更早消息') }}</UiButton>
   <AssistantTurn v-for="run in runs" :key="run.id" :run="run" :usage="usage.filter(u=>u.run_id===run.id)" :busy="locked" :layout="layout" :mark="mark" :disconnected="!!streamError && run.id === active?.id" @decide="decide" @save-memory="openMemory" @memory="openMemory()" @used-memories="showUsed" @source="sourceId=$event" @artifact="openArtifact"/>

   </div>
  </div>
  <button v-if="awayFromEnd && !follow && runs.length && active?.state !== 'awaiting_approval'" type="button" class="assistant-jump" :aria-label="tr('回到最新消息')" @click="scroll(true)"><ArrowDown :size="15"/>{{ tr('回到最新消息') }}</button>
  </div>
  <div v-if="streamError" class="assistant-stream-notice" role="status">{{streamError}} <UiButton @click="reconnect">{{ tr('重新载入') }}</UiButton></div>
  <div v-if="conversation?.archived" class="assistant-stream-notice">{{ tr('此对话已归档。') }}<UiButton :disabled="busy" @click="restoreCurrent">{{ tr('恢复对话') }}</UiButton></div>
  <div v-else-if="elsewhere" class="assistant-stream-notice">{{ tr('另一个对话正在执行或等待审批。') }}<UiButton @click="selectConversation(elsewhere.conversation_id)">{{ tr('返回当前执行') }}</UiButton></div>
  <AssistantComposer v-if="!conversation?.archived&&!elsewhere" ref="composer" :mark="mark" @motion="motionOpen = true" @review="scroll(true)" v-model="prompt" v-model:model-id="modelId" v-model:effort="effort" v-model:modules="modules" v-model:externals="externals" v-model:images="images" :models="models" :mcp="mcp" :speech="connections.find(c=>c.kind==='speech')" :context-key="conversation?.id||'new'" :web-available="connections.some(c=>c.kind==='web'&&(c.search_enabled||c.fetch_enabled))" :busy="locked" :active="active" :restricted="narrowSources" @send="send()" @stop="stop"><template #context><AssistantSourceScope v-model="sourceScope" :disabled="locked||!!active"/><div class="assistant-memory-tools"><button type="button" class="assistant-quiet-button" :class="{'is-off':!useMemory||!memorySettings?.enabled}" :disabled="locked||!!active||narrowSources" :aria-pressed="useMemory&&!!memorySettings?.enabled" :title="memorySettings?.enabled?tr('切换本次对话是否使用长期记忆'):tr('管理我的长期记忆')" @click="memorySettings?.enabled?useMemory=!useMemory:openMemory()"><Brain :size="16"/>{{narrowSources?tr('记忆暂停'):useMemory&&memorySettings?.enabled?tr('记忆已开启'):tr('记忆关闭')}}</button><button type="button" class="assistant-quiet-button" :aria-label="tr('管理记忆与使用范围')" @click="openMemory()"><Settings2 :size="14"/></button><button v-if="conversation" type="button" class="assistant-quiet-button" :aria-label="tr('查看上下文与对话重点')" @click="contextOpen=true"><Layers :size="15"/><span>{{contextInfo?.state==='compacting'?tr('正在整理…'):contextInfo?.capacity_verified?tr('上下文 {0}%', Math.min(100,Math.round(100*contextInfo.input_estimate/contextInfo.input_limit))):tr('上下文')}}</span></button></div></template></AssistantComposer>

 </div>
 <AssistantArtifactPanel v-if="showResults" ref="artifactPanel" :key="conversation.id" :role="compactResults ? 'dialog' : undefined"
   :aria-modal="compactResults || undefined" :sources="conversationSources" :conversation-id="conversation.id" :revision="resultsRevision" :initial-id="artifactId" @close="resultsOpen=false" @source="sourceId=$event" @changed="refreshResults"/>
 </div>
 <div v-if="motionOpen" class="modal-backdrop compact-backdrop" @click.self="motionOpen = false">
   <UiDialog class="compact-dialog motion-dialog" :aria-label="tr('思考与工具动效')">
     <div class="modal-head"><h2>{{ tr('思考与工具动效') }}<small class="motion-disclaimer" :title="tr('不会调用模型或工具')">{{ tr('本地预览') }}</small></h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭动效预览')" @click="motionOpen = false"><X :size="18"/></UiButton></div>
     <div class="motion-scroll">
       <AssistantMotionPicker v-model:mark="mark" v-model:reduced="reduced" :layout="layout" @close="motionOpen = false"/>
     </div>
   </UiDialog>
 </div>
 <AssistantSourcePanel v-if="sourceId" :source-id="sourceId" @close="sourceId=''"/>
 <div v-if="memoryOpen" class="modal-backdrop" @click.self="memoryOpen=false"><UiDialog class="modal memory-dialog" :aria-label="tr('我的 AI 记忆')"><div class="modal-head"><h2>{{ tr('我的 AI 记忆') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭记忆管理')" @click="memoryOpen=false"><X :size="20"/></UiButton></div><div class="modal-body"><div v-if="memorySettings?.enabled" class="form-stack"><p class="footnote">{{ tr('本对话允许使用哪些资料库的记忆？全局偏好无需勾选。') }}</p><div class="memory-actions"><UiCheckbox v-for="library in libraries" :key="library.id" :disabled="!!active" :model-value="memoryLibraries.includes(library.id)" @update:model-value="memoryLibraries=$event?[...memoryLibraries,library.id]:memoryLibraries.filter(id=>id!==library.id)">{{library.name}}</UiCheckbox></div></div><AssistantMemoryPanel :seed="memorySeed" @changed="memoryChanged"/></div></UiDialog></div>
 <div v-if="contextOpen&&conversation" class="modal-backdrop" @click.self="contextOpen=false"><UiDialog class="modal memory-dialog" :aria-label="tr('对话上下文')"><div class="modal-head"><h2>{{ tr('对话上下文') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭上下文')" @click="contextOpen=false"><X :size="20"/></UiButton></div><div class="modal-body"><AssistantContextPanel :conversation-id="conversation.id" :info="contextInfo" :busy="busy||!!active" @compact="compact"/></div></UiDialog></div>
 <div v-if="usedMemories" class="modal-backdrop" @click.self="usedMemories=null"><UiDialog class="modal" :aria-label="tr('本次使用的记忆')"><div class="modal-head"><h2>{{ tr('本次使用的记忆') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭已用记忆')" @click="usedMemories=null"><X :size="20"/></UiButton></div><div class="modal-body"><p v-for="item in usedMemories" :key="item.id" class="memory-content">{{item.content}}</p><p class="footnote">{{ tr('包含本次直接采用或通过近期上下文保留的记忆。已更改或删除的版本不再回显。') }}</p></div></UiDialog></div>
 <AssistantHistory v-if="drawer" :current-id="conversation?.id" :busy="locked" @close="drawer=false" @select="selectConversation" @new="newConversation" @changed="historyChanged"/>
 <div v-if="switchTarget" class="modal-backdrop compact-backdrop" @click.self="switchTarget = undefined">
   <UiDialog class="compact-dialog" :aria-label="tr('保留未发送的内容')">
     <div class="modal-head"><h2>{{ tr('有内容还没发送') }}</h2>
       <UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭提示')" @click="switchTarget = undefined"><X :size="18"/></UiButton>
     </div>
     <div class="modal-body">{{ tr('切换对话会清空输入框里的文字和图片。') }}</div>
     <div class="modal-foot">
       <UiButton autofocus @click="switchTarget = undefined">{{ tr('继续编辑') }}</UiButton>
       <UiButton @click="confirmDiscard">{{ tr('放弃并切换') }}</UiButton>
     </div>
   </UiDialog>
 </div>
 </section>
</template>
