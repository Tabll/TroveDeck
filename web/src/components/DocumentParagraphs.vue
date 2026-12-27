<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ArrowLeft, Copy, FilePenLine, ScanText, Search, Sparkles, X } from '@lucide/vue'
import { api, assistantMutation, dateText, previewQuery, ui } from '../api'
import { tr } from '../i18n.ts'
import { pageLink, paragraphInput, type PageBlock, type DraftTarget } from '../documentBlocks'
import { lifecyclePayload } from '../documentSelection'
import type { DocumentItem } from '../documentWorkspace'
import ParagraphReview from './ParagraphReview.vue'
import AssistantMarkdown from './AssistantMarkdown.vue'

const props=defineProps<{doc?:DocumentItem;focus?:string;inbox?:boolean}>()
const emit=defineEmits<{close:[];draft:[draft:DraftTarget];locate:[block:string]}>()
const tab=ref(props.inbox?'inbox':'blocks'), focused=ref(props.focus||'')
const items=ref<PageBlock[]>([]), selected=ref<PageBlock[]>([]), next=ref<number|null>(null), query=ref('')
const inbox=ref<any[]>([]), more=ref(false), detail=ref<any>(), error=ref(''), status=ref('')
const models=ref<any[]>([]), model=ref(''), instruction=ref(''), ask=ref(false), run=ref<any>()
const busy=ref(false), locked=ref(false)
const active=computed(()=>['queued','running','awaiting_approval'].includes(run.value?.state))
const validEdit=computed(()=>selected.value.length>0 && selected.value.every(b=>b.editable))
const answer=computed(()=>run.value?.blocks?.filter((block:any)=>block.kind==='text').map((b:any)=>b.text).join('\n')||'')
let live=true, generation=0, timer:number|undefined
const chosen=(item:PageBlock)=>selected.value.some(row=>row.block_id===item.block_id)
function toggle(item:PageBlock) {
  selected.value=chosen(item)?selected.value.filter(b=>b.block_id!==item.block_id):[...selected.value,item]
  if(!selected.value.length)ask.value=false
  else if(!validEdit.value)ask.value=true
}
async function work(job:()=>Promise<void>) {
  if(busy.value||locked.value)return
  error.value='';status.value='';busy.value=true
  try{await job()}catch(e:any){error.value=e.message}finally{busy.value=false}
}
async function load(append=false) {
  await work(async()=>{
    if(tab.value==='inbox'){
      if(!append){inbox.value=[];detail.value=undefined}
      const result=await previewQuery('kb_paragraph_inbox',{document_id:props.doc?.id,offset:inbox.value.length,limit:20})
      inbox.value.push(...result.items);more.value=result.has_more
    }else if(props.doc){
      if(!append){items.value=[];next.value=null}
      const result=await previewQuery('kb_read_blocks',{...lifecyclePayload(props.doc),query:query.value,block_id:focused.value||undefined,offset:next.value||0,limit:30})
      items.value.push(...result.items);next.value=result.next_offset
    }
  })
}
function switchTab(value:string) {
  if(active.value||locked.value||busy.value)return
  if(run.value) {
    cancelPoll()
    run.value=undefined
    instruction.value=''
  }
  tab.value=value; detail.value=undefined
  if(value==='assistant')void work(async()=>{
    if(!models.value.length) {
      models.value=(await api('assistant/connections')).items.filter((model:any)=>model.kind==='model')
      model.value=models.value[0]?.id||''
    }
  })
  else void load()
}
function open(id:string) {void work(async()=>{detail.value=await api('assistant/artifacts/'+id)})}
function reviewed(target?:DraftTarget) {
  if(target)emit('draft',target)
  else {detail.value=undefined;void Promise.resolve().then(()=>load())}
}
async function copy(item:PageBlock) {
  try{await navigator.clipboard.writeText(new URL(pageLink(item.document_id,item.block_id),location.origin).href);status.value=tr('段落链接已复制。')}
  catch{error.value=tr('复制失败，请检查浏览器的剪贴板权限。')}
}
function cancelPoll() {
  generation++
  window.clearTimeout(timer)
}
function poll(refresh=false) {
  cancelPoll()
  const current=generation, id=run.value?.id
  if(!live||!id||(!active.value&&!refresh))return
  timer=window.setTimeout(async()=>{
    try{
      const value=await api('assistant/runs/'+id)
      if(current!==generation)return
      run.value=value
      if(active.value)poll()
      else if(value.artifacts?.length){
        tab.value='inbox'
        open(value.artifacts[0].id)
      }
    }catch(e:any){if(current===generation)error.value=e.message}
  },1200)
}
function submit() {
  void work(async()=>{
    if(!props.doc||active.value)return
    run.value=await assistantMutation('paragraph-runs',paragraphInput(props.doc,selected.value,ask.value,model.value,instruction.value))
    // An idempotent retry may already have completed. Fetch its final result too.
    poll(true)
  })
}
function stop(){
  void work(async()=>{
    // Ignore an in-flight GET while stopping. The final GET can still contain
    // a proposal if completion won the race with cancellation.
    cancelPoll()
    try { await assistantMutation('runs/'+run.value.id+'/stop',{}) }
    finally { poll(true) }
  })
}
onMounted(()=>void load())
onUnmounted(()=>{live=false;cancelPoll()})
</script>

<template>
  <Teleport to="body">
    <div class="modal-backdrop" @click.self="!locked&&!busy&&emit('close')">
      <UiDialog class="block-dialog" :show-error="false" :aria-label="tr('段落与修改建议')">
        <div class="modal-head">
          <UiButton v-if="detail||tab==='assistant'" class="icon-button" :aria-label="tr('返回')" :disabled="busy||locked||active" @click="switchTab(detail?'inbox':'blocks')"><ArrowLeft :size="18"/></UiButton>
          <h2>{{detail?.title || (tab==='assistant'?tr('段落助手'):tab==='blocks'?tr('文档段落'):tr('修改建议'))}}</h2>
          <UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭')" :disabled="busy||locked" @click="emit('close')"><X :size="18"/></UiButton>
        </div>
        <div class="modal-body">
          <div v-if="doc&&!detail&&tab!=='assistant'" class="block-tabs">
            <UiButton :aria-pressed="tab==='blocks'" :disabled="busy" @click="switchTab('blocks')"><ScanText :size="16"/>{{tr('段落')}}</UiButton>
            <UiButton :aria-pressed="tab==='inbox'" :disabled="busy" @click="switchTab('inbox')"><FilePenLine :size="16"/>{{tr('修改建议')}}</UiButton>
          </div>
          <p v-if="error" class="inline-error" role="alert">{{error}}</p>
          <p v-if="status" role="status" class="muted">{{status}}</p>
          <template v-if="tab==='blocks'&&doc">
            <form class="block-query" @submit.prevent="focused='';load()">
              <UiInput v-model="query" type="search" :placeholder="tr('查找段落')" :aria-label="tr('查找段落')"/>
              <UiButton :disabled="busy" type="submit"><Search :size="16"/>{{tr('查找')}}</UiButton>
            </form>
            <UiButton v-if="focused" :disabled="busy" @click="focused='';load()">{{tr('显示全部段落')}}</UiButton>
            <small class="muted">{{doc.search_enabled?tr('可选 1 至 20 段提问或润色。段落链接会跟随已发布的修改。'):tr('仅阅读文档可以复制段落链接，不能交给 AI。')}}</small>
            <div class="block-list">
              <div v-for="b in items" :key="b.block_id" class="block-row" :class="{'is-picked':chosen(b)}">
                <UiCheckbox v-if="doc.search_enabled&&b.text" :aria-label="tr('选择第 {0} 段',b.position+1)" :model-value="chosen(b)" :disabled="!chosen(b)&&selected.length>=20" @update:model-value="toggle(b)"/>
                <UiButton class="block-select" @click="emit('locate',b.block_id)"><small>{{b.position+1}}</small><span>{{b.text||b.kind}}</span></UiButton>
                <UiButton class="icon-button" :aria-label="tr('复制第 {0} 段链接',b.position+1)" :title="tr('复制段落链接')" @click="copy(b)"><Copy :size="16"/></UiButton>
              </div>
            </div>
            <p v-if="!items.length&&!busy&&!error" class="empty">{{tr('没有匹配内容')}}</p>
            <UiButton v-if="next!==null" :disabled="busy" @click="load(true)">{{tr('加载更多')}}</UiButton>
          </template>
          <template v-else-if="tab==='assistant'">
            <details class="block-selection"><summary>{{tr('仅限所选 {0} 段',selected.length)}}</summary><p v-for="b in selected" :key="b.block_id">{{b.text}}</p></details>
            <div v-if="!run" class="block-tabs">
              <UiButton :aria-pressed="!ask" :disabled="!validEdit" @click="ask=false">{{tr('逐段修改')}}</UiButton>
              <UiButton :aria-pressed="ask" @click="ask=true">{{tr('只问选段')}}</UiButton>
            </div>
            <small v-if="!validEdit" class="muted">{{tr('链接、表格、代码和长段落可用于问答。修改时请只选择普通文字段落。')}}</small>
            <template v-if="models.length&&!run">
              <UiField><template #label>{{tr('模型')}}</template><UiSelect v-model="model" :options="models.map(m=>({label:m.name,value:m.id}))" :disabled="busy"/></UiField>
              <UiField><template #label>{{ask?tr('你的问题'):tr('修改要求')}}</template><UiInput v-model="instruction" as="textarea" rows="4" :disabled="busy" maxlength="4000" :placeholder="ask?tr('希望核对什么？'):tr('例如，缩短句子，保留日期和数字。')"/></UiField>
              <small class="muted">{{tr('发送后将在新对话中向所选模型提供这些段落。草稿、长期记忆和外部工具均不参与。')}}</small>
            </template>
            <p v-else-if="!models.length&&!busy" class="empty">{{tr('管理员尚未启用模型。配置完成后即可在这里使用。')}}</p>
            <template v-if="run">
              <p v-if="active" role="status">{{tr('助手正在处理，可在对话中继续查看。')}}</p>
              <p v-if="run.error" class="inline-error">{{run.error}}</p>
              <AssistantMarkdown v-if="answer" :text="answer" :sources="run.sources" @source="$router.push({path:'/assistant',query:{source:$event,conversation:run.conversation_id}})"/>
              <RouterLink :to="{path:'/assistant',query:{conversation:run.conversation_id}}">{{tr('打开对话')}}</RouterLink>
              <UiButton v-if="error" @click="error='';poll(true)">{{tr('重试')}}</UiButton>
            </template>
          </template>
          <template v-else>
            <ParagraphReview v-if="detail?.state==='proposed'" :artifact="detail" @busy="locked=$event" @changed="reviewed"/>
            <p v-else-if="detail">{{tr('此提案已处理，请刷新。')}}</p>
            <template v-else>
              <UiButton v-for="item in inbox" :key="item.id" class="block-row block-select" :disabled="busy" @click="open(item.id)">
                <span><strong>{{item.title}}</strong><br/><small>{{item.origin==='mcp'?'MCP':tr('内置助手')}} · {{tr('{0} 处修改',item.count)}} · {{dateText(item.created_at)}}</small></span>
              </UiButton>
              <p v-if="!inbox.length&&!busy&&!error" class="empty">{{tr('暂无待审阅的段落修改。')}}</p>
              <UiButton v-if="more" :disabled="busy" @click="load(true)">{{tr('加载更多')}}</UiButton>
            </template>
          </template>
          <p v-if="busy" class="muted" role="status">{{tr('正在读取…')}}</p>
        </div>
        <div v-if="tab==='blocks'&&doc?.search_enabled" class="modal-foot">
          <UiButton v-if="selected.length" @click="selected=[];ask=false">{{tr('清空选择')}}</UiButton>
          <UiButton class="primary" :disabled="busy||!selected.length" @click="switchTab('assistant')"><Sparkles :size="16"/>{{tr('交给助手 · {0} 段',selected.length)}}</UiButton>
        </div>
        <div v-if="tab==='assistant'&&models.length&&(!run||active)" class="modal-foot">
          <UiButton v-if="active" :disabled="busy" @click="stop">{{tr('停止')}}</UiButton>
          <UiButton v-else class="primary" :disabled="busy||!instruction.trim()||!model" @click="submit"><Sparkles :size="16"/>{{ask?tr('发送问题'):tr('生成修改建议')}}</UiButton>
        </div>
      </UiDialog>
    </div>
  </Teleport>
</template>
