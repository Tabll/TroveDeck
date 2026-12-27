<script setup lang="ts">
import { language, tr } from '../i18n.ts'
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { CloudCheck, FilePenLine, X } from '@lucide/vue'
import { api, command, dateText, query, ui } from '../api'
import { ARTICLE_MAX_BYTES, sanitizeArticle } from '../richArticle'
import { DraftSession, draftData, draftFingerprint, type DraftBody, type DraftRecord } from '../articleDrafts'
import { allowDraftCache, cacheDraft, localDrafts, registerDraftEditor, removeLocalDraft, removeUnchangedDraft } from '../articleDraftCache'
import DocumentLinkPicker from './DocumentLinkPicker.vue'
import { fitsEditorBody, linkText, type InternalLink } from '../documentBlocks'
import RichArticleEditor from './RichArticleEditor.vue'
import UiDialog from './ui/UiDialog.vue'
import { documentTemplates } from '../documentWorkspace'

const props=defineProps<{open:boolean;libraries:{id:string;name:string}[];initialLibrary:string;documentId?:string;draftId?:string;localKey?:string;embedded?:boolean;initialParent?:string|null;initialTemplate?:string}>()
const emit=defineEmits<{close:[];saved:[libraryId:string,documentId:string]}>()
const picking = ref(false), plain = ref<{ $el:HTMLTextAreaElement }>()
function insertLink(link:InternalLink) {
  const input=plain.value?.$el
  const at=input?.selectionStart??draft.body.length
  const value=linkText(link,draft.format)
  draft.body=draft.body.slice(0,at)+value+draft.body.slice(input?.selectionEnd??at)
  picking.value=false
  void nextTick(()=>{input?.focus();input?.setSelectionRange(at+value.length,at+value.length)})
}
const draft=reactive<DraftBody>(draftData({library_id:'',format:'html'}))
const saving=ref(false),loading=ref(false),loaded=ref(false),error=ref(''),notice=ref(''),conflict=ref(false),discarding=ref(false)
const imageState=ref({busy:false,pending:0}),revision=ref(0),editorKey=ref('')
let session:DraftSession|undefined,context='',generation=0,applying=false,autosave:ReturnType<typeof setTimeout>|undefined
const editing=computed(()=>!!draft.document_id)
const blocked=computed(()=>saving.value||loading.value||imageState.value.busy)
const sync=computed(()=>{revision.value;return session?{status:session.status,dirty:session.dirty,error:session.error,localError:session.localError,localSaved:session.localSaved,record:{version:session.record.version,updated_at:session.record.updated_at}}:undefined})
const syncLabel=computed(()=>{
  const value=sync.value
  if(!value||(!value.dirty&&!value.record.version))return tr('编辑时自动保存草稿')
  if(value.status==='saving')return tr('正在同步草稿…')
  if(value.status==='saved'&&!value.dirty)return tr('草稿已保存到服务器')
  if(['conflict','closed'].includes(value.status))return tr('草稿需要核对')
  return value.localSaved?tr('修改已保存在此浏览器，等待同步'):tr('正在保存本机副本…')
})
const characterCount=computed(()=>{const text=draft.format==='html'?new DOMParser().parseFromString(draft.body,'text/html').body.textContent||'':draft.body;return text.length.toLocaleString(language.value)})
function changed(){revision.value++}
function makeRecord(data:DraftBody,id:string=crypto.randomUUID()):DraftRecord{
  const owner=ui.user?.user_id||''
  return{key:`${owner}:${id}:${crypto.randomUUID()}`,owner,id,version:0,data,updated_at:new Date().toISOString(),synced:''}
}
function attach(record:DraftRecord){
  const owner=record.owner
  session=new DraftSession(record,{store:{put:cacheDraft,remove:removeLocalDraft},active:()=>ui.user?.user_id===owner,changed,
    save:async(record,pending)=>api('commands/article_save_draft',{method:'POST',body:JSON.stringify({...pending.data,draft_id:record.id,account_id:owner,expected_version:pending.version}),headers:{'Idempotency-Key':pending.key},signal:AbortSignal.timeout(10000)})})
  applying=true;Object.assign(draft,record.data);editorKey.value=record.key;changed();void nextTick(()=>{applying=false})
}
async function preserve(value=session){if(!value||(!value.dirty&&!value.record.version))return;await value.cache();await value.flush()}
function retire(){const previous=session;session=undefined;if(previous)void preserve(previous).finally(()=>previous.dispose());clearTimeout(autosave);autosave=undefined}
function articleData(article:any):DraftBody{return draftData({...article,document_id:article.id||props.documentId,base_hash:article.content_hash,base_version:article.lifecycle_version})}
async function initialize(){
  const token=++generation;retire();loading.value=true;loaded.value=false;error.value='';notice.value='';conflict.value=false;imageState.value={busy:false,pending:0}
  const owner=ui.user?.user_id
  if(!owner){loading.value=false;return}
  allowDraftCache(owner)
  try{
    let locals:DraftRecord[]=[]
    try{locals=await localDrafts(owner)}catch{notice.value=tr('本机草稿暂时不可用；服务器草稿仍可读取。')}
    let local=props.localKey?locals.find(row=>row.key===props.localKey):undefined
    let id=props.draftId||local?.id
    if(!id&&props.documentId){
      local=locals.find(row=>row.data.document_id===props.documentId&&(row.pending||row.synced!==draftFingerprint(row.data)));id=local?.id
      if(!id)id=(await query('article_list_drafts',{document_id:props.documentId,limit:1})).items[0]?.id
    }
    if(id&&!local)local=locals.find(row=>row.id===id&&(row.pending||row.synced!==draftFingerprint(row.data)))
    let record:DraftRecord,cloud:any
    if(id){
      try{cloud=await query('article_read_draft',{draft_id:id,account_id:owner})}
      catch(e:any){if(!local||e.status===401||e.code==='account_changed')throw e;notice.value=e.status===404?tr('服务器没有此草稿，已保留本机副本；请核对后继续。'):tr('暂时无法读取服务器草稿，已恢复此浏览器中的副本。')}
      if(local&&(local.pending||local.synced!==draftFingerprint(local.data)||!cloud))record=structuredClone(local)
      else if(cloud?.state==='active')record={...makeRecord(draftData(cloud),cloud.id),version:cloud.version,updated_at:cloud.updated_at,synced:draftFingerprint(draftData(cloud))}
      else if(local)record=structuredClone(local)
      else throw Error(tr('此草稿已经发布或丢弃，请从文档或草稿箱重新打开。'))
      notice.value=notice.value||tr('已恢复上次未发布的草稿。发布前可继续修改。')
    }else if(props.documentId){record=makeRecord(articleData(await query('kb_read_article',{document_id:props.documentId,with_blocks:true})));record.synced=draftFingerprint(record.data)}
    else{record=makeRecord(draftData({library_id:props.libraries.some(item=>item.id===props.initialLibrary)?props.initialLibrary:props.libraries[0]?.id||'',parent_id:props.initialParent||null,body:documentTemplates.find(item=>item.id===props.initialTemplate)?.body||''}));record.synced=draftFingerprint(record.data)}
    if(token!==generation||ui.user?.user_id!==owner)return
    if(local&&record.key===local.key){
      // Each live editor writes its own local slot; optimistic cloud versions arbitrate tabs.
      record.key=makeRecord(record.data,record.id).key
      try{await cacheDraft(record);await removeUnchangedDraft(local)}catch{ /* Keep the earlier recovery copy if the browser is full. */ }
      if(token!==generation||ui.user?.user_id!==owner)return
    }else if(cloud?.state==='active'){
      for(const copy of locals)if(copy.id===cloud.id&&!copy.pending&&copy.synced===draftFingerprint(copy.data)&&copy.version<=cloud.version)await removeUnchangedDraft(copy).catch(()=>{})
    }
    const safe=record.data.format==='html'?sanitizeArticle(record.data.body,true):record.data.body
    attach(record);loaded.value=true
    if(safe!==record.data.body){draft.body=safe;session!.update({...draft})}
    if(cloud&&cloud.state!=='active'){session!.status='closed';conflict.value=true;notice.value=tr('此草稿已在另一页面发布或丢弃。本机内容仍保留，可另存为新文档。')}
    else if(cloud?.base_changed||cloud?.document_unavailable){conflict.value=true;notice.value=tr('原文已更新或进入回收站。此草稿仍保留，请核对最新版或另存新文档。')}
    if(session!.dirty&&!conflict.value)void session!.flush()
    changed()
  }catch(e:any){if(token===generation)error.value=e.message||tr('无法读取草稿。')}finally{if(token===generation)loading.value=false}
}
watch(()=>[props.open,props.documentId,props.draftId,props.localKey,props.initialParent,props.initialTemplate,props.initialLibrary] as const,([open])=>{
  if(!open){void preserve();return}
  const key=JSON.stringify([props.documentId,props.draftId,props.localKey,props.initialParent,props.initialTemplate,props.initialLibrary])
  if(context===key&&loaded.value)return
  context=key;void initialize()
},{immediate:true})
watch(draft,()=>{
  if(applying||!loaded.value||saving.value||!session)return
  session.update({...draft})
  if(!autosave)autosave=setTimeout(()=>{autosave=undefined;void session?.flush()},1200)
},{deep:true,flush:'sync'})
async function close(){if(blocked.value)return;await session?.cache();emit('close');void session?.flush()}
async function save(){
  if(blocked.value||!loaded.value||imageState.value.pending||!session)return
  saving.value=true;error.value=''
  try{
    if(!draft.title.trim()||!draft.body.trim())throw Error(tr('请填写文章标题和正文。'))
    if(!fitsEditorBody(draft.body,draft.format,ARTICLE_MAX_BYTES))throw Error(tr('含图片的文章最大 20 MiB，请拆分后发布。'))
    if(session.record.version===0&&!session.dirty)session.record.synced=''
    await session.flush()
    if(session.dirty||['closed','conflict'].includes(session.status))throw Error(session.error||tr('草稿尚未同步，确认保存后才能发布。'))
    const result=await command('kb_publish_draft',{draft_id:session.record.id,account_id:session.record.owner,expected_version:session.record.version})
    session.dispose();await session.remove().catch(()=>{});session=undefined;loaded.value=false;context='';ui.message=tr('文档已发布，历史版本已保留。');emit('close');emit('saved',result.document.library_id,result.document.id)
  }catch(e:any){error.value=e.message||tr('发布结果尚未确认，请重试核对。');if(['version_conflict','draft_conflict','draft_closed','not_found'].includes(e.code))conflict.value=true}
  finally{saving.value=false;changed()}
}
async function copyDraft(){
  if(blocked.value||!session)return
  loading.value=true
  const data={...draft,document_id:null,parent_id:null,base_hash:null,base_version:null,title:(draft.title||tr('未命名文档')).slice(0,290)+tr(' · 副本')}
  try{await session.cache();session.dispose();attach(makeRecord(data));conflict.value=false;error.value='';notice.value=tr('已另存为独立草稿。原草稿保持不变。');await session!.cache();await session!.flush()}finally{loading.value=false}
}
async function latest(){
  if(blocked.value||!session||!draft.document_id)return
  loading.value=true;error.value=''
  try{const data=articleData(await query('kb_read_article',{document_id:draft.document_id,with_blocks:true}));await session.cache();session.dispose();attach(makeRecord(data));await session!.cache();await session!.flush();conflict.value=false;notice.value=tr('正在编辑最新版。之前的草稿已保留在草稿箱，可随时取回。')}catch(e:any){error.value=e.message}finally{loading.value=false}
}
async function discard(){
  if(blocked.value||!session)return;saving.value=true;error.value=''
  try{
    await session.flush()
    if(session.record.pending)throw Error(tr('上次同步结果尚未确认，请恢复连接后重试丢弃。'))
    await command('article_discard_draft',{draft_id:session.record.id,account_id:session.record.owner,library_id:session.record.data.library_id,expected_version:session.record.version})
    session.dispose();await session.remove();session=undefined;loaded.value=false;context='';discarding.value=false;emit('close');ui.message=tr('草稿已丢弃，已发布的文档不受影响。')
  }catch(e:any){error.value=e.message}finally{saving.value=false}
}
function exportDraft(){
  const blob=new Blob([JSON.stringify({title:draft.title,source_url:draft.source_url,format:draft.format,body:draft.body},null,2)],{type:'application/json'})
  const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='article-draft.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
}
function reconnect(){if(session?.dirty)void session.flush()}
function leaving(event:BeforeUnloadEvent){if(session?.dirty&&!session.localSaved){event.preventDefault();event.returnValue=''}void session?.cache()}
window.addEventListener('online',reconnect);window.addEventListener('beforeunload',leaving)
const retry=window.setInterval(()=>{if(session?.record.pending&&!document.hidden)void session.flush()},15000)
const unregister=registerDraftEditor(async()=>{await preserve();if(session?.dirty&&!session.localSaved)throw Error(tr('草稿尚未安全保存'))})
defineExpose({preserve})
onBeforeRouteLeave(async()=>{if(!ui.user)return;await preserve();if(session?.dirty&&!session.localSaved){error.value=tr('草稿尚未保存，请先导出草稿或等待同步完成。');return false}})
onBeforeUnmount(()=>{generation++;retire();unregister();clearInterval(retry);window.removeEventListener('online',reconnect);window.removeEventListener('beforeunload',leaving)})
</script>

<template>
  <div v-if="open" :class="embedded?'document-editor-shell':'modal-backdrop'" @click.self="!embedded&&close()">
    <component :is="embedded?'form':UiDialog" :as="embedded?undefined:'form'" class="wide article-composer" :class="{'document-editor':embedded}" :aria-label="editing?tr('编辑文章'):tr('新建文章')" @submit.prevent="save">
      <div class="modal-head"><h2><FilePenLine :size="19"/>{{editing?tr('编辑文章'):tr('新建文章')}}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭文章编辑器')" :disabled="blocked" @click="close"><X :size="20"/></UiButton></div>
      <div class="modal-body">
        <p v-if="loading" class="composer-intro" role="status">{{ tr('正在读取文章与草稿…') }}</p><p v-if="error" class="inline-error" role="alert">{{error}}</p>
        <template v-if="loaded">
          <p class="composer-intro">{{notice||tr('编辑时自动保存草稿；点击发布后，阅读页和检索内容才会更新。')}}</p>
          <div v-if="sync?.error||sync?.localError||conflict||['conflict','closed'].includes(sync?.status||'')" class="rich-conflict" role="alert"><p>{{sync?.error||sync?.localError||tr('当前草稿与原文版本不同，发布前需要核对。')}}</p><div class="inline-actions"><UiButton type="button" :disabled="blocked" @click="copyDraft">{{ tr('另存为新文档') }}</UiButton><UiButton v-if="editing" type="button" :disabled="blocked" @click="latest">{{ tr('保留草稿，编辑最新版') }}</UiButton><UiButton type="button" @click="exportDraft">{{ tr('导出本机草稿') }}</UiButton><UiButton v-if="!['conflict','closed'].includes(sync?.status||'')" type="button" :disabled="blocked" @click="session?.flush()">{{ tr('重试同步') }}</UiButton></div></div>
          <UiField><template #label>{{ tr('文章标题') }}</template><UiInput v-model="draft.title" :placeholder="tr('给这篇文章起一个标题')" required maxlength="300" autofocus :disabled="blocked"/></UiField>
          <div class="form-grid"><UiField><template #label>{{ tr('保存到') }}</template><UiSelect v-model="draft.library_id" :options="libraries.map(item=>({value:item.id,label:item.name}))" required :disabled="blocked||editing" @change="draft.parent_id=null"/></UiField><UiField v-if="draft.format==='html'"><template #label>{{ tr('来源链接') }} <span class="muted">{{ tr('选填') }}</span></template><UiInput v-model="draft.source_url" type="url" placeholder="https://…" maxlength="2000" :disabled="blocked"/></UiField></div>
          <div v-if="!editing" class="document-create-policy"><UiCheckbox v-model="draft.search_enabled" :disabled="blocked">{{ tr('参与全文检索与 AI 读取') }}</UiCheckbox><small>{{draft.search_enabled?tr('发布后建立检索索引。'):tr('仅用于阅读和编辑，不向检索模型发送正文或图片。')}}{{draft.parent_id?tr(' · 将发布为所选页面的子页面'):''}}</small></div>
          <DocumentLinkPicker v-if="picking" :library-id="draft.library_id" @pick="insertLink" @close="picking=false"/>
          <div class="article-body-label"><UiButton v-if="draft.format!=='html'" type="button" :disabled="blocked" @click="picking=true">{{tr('插入站内链接')}}</UiButton>{{ tr('正文') }} <span class="muted">{{ tr('{0} 字符', characterCount) }}</span></div>
          <RichArticleEditor v-if="draft.format==='html'" :key="editorKey" v-model="draft.body" :library-id="draft.library_id" :source-url="draft.source_url" :disabled="saving||loading" @state="imageState=$event"/>
          <UiInput v-else ref="plain" v-model="draft.body" as="textarea" class="article-body" :aria-label="tr('文章正文')" required :disabled="blocked"/>
          <p class="composer-hint">{{draft.format==='html'?tr('可粘贴网页文字、图片与排版；未处理完成的图片也随草稿保留。每篇最多 24 张图片、共 20 MiB，单图最大 5 MiB。'):tr('保留原有纯文本或 Markdown 格式。草稿不会进入检索，发布后保留历史版本。')}}</p>
        </template><UiButton v-else-if="!loading" type="button" @click="initialize">{{ tr('重新读取') }}</UiButton>
      </div>
      <div class="modal-foot document-draft-footer"><div class="composer-draft-note" role="status"><span><CloudCheck :size="15"/>{{syncLabel}}</span><small v-if="sync?.status==='saved'&&sync.record.version">{{dateText(sync.record.updated_at)}}</small></div><UiButton v-if="loaded" type="button" class="text-button" :disabled="blocked" @click="discarding=true">{{ tr('丢弃草稿') }}</UiButton><UiButton type="button" :disabled="blocked" @click="close">{{ tr('收起') }}</UiButton><UiButton type="submit" class="primary" :disabled="blocked||!loaded||imageState.pending>0||!draft.library_id||!draft.title.trim()||!draft.body.trim()">{{saving?tr('正在发布…'):imageState.busy?tr('正在归档图片…'):tr('发布文档')}}</UiButton></div>
    </component>
    <div v-if="discarding" class="modal-backdrop" @click.self="!saving&&(discarding=false)"><UiDialog as="section" :aria-label="tr('丢弃草稿')"><div class="modal-head"><h2>{{ tr('丢弃这份草稿？') }}</h2></div><div class="modal-body"><p>{{ tr('将删除此草稿及当前编辑器的本机副本。已发布的文档和历史版本保持不变，此操作不能撤销。') }}</p><p v-if="error" class="inline-error">{{error}}</p></div><div class="modal-foot"><UiButton :disabled="saving" @click="discarding=false">{{ tr('取消') }}</UiButton><UiButton class="danger" :disabled="saving" @click="discard">{{ tr('确认丢弃') }}</UiButton></div></UiDialog></div>
  </div>
</template>
