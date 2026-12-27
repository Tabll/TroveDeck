<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowUpRight, BookOpen, ChevronRight, FilePenLine, FileText, FolderOpen, LayoutTemplate, Menu, NotebookPen, Users, PanelLeftOpen, Plus, RefreshCw, Search, SearchCheck, SearchX, Settings2, Star, Trash2, Upload, X } from '@lucide/vue'
import DocumentTree from '../components/DocumentTree.vue'
import DocumentParagraphs from '../components/DocumentParagraphs.vue'
import SpaceTemplates from '../components/SpaceTemplates.vue'
import type { DraftTarget } from '../documentBlocks'
import '../documentBlocks.css'
import DocumentReader from '../components/DocumentReader.vue'
import DocumentSearchPanel from '../components/DocumentSearchPanel.vue'
import { checkDocumentPage, checkedEvidence, originalUnavailable, searchOptions, searchRoute, type EvidencePage } from '../documentSearch'
import DocumentMenu from '../components/DocumentMenu.vue'
import DocumentSettingsDialog from '../components/DocumentSettingsDialog.vue'
import DocumentHistoryDialog from '../components/DocumentHistoryDialog.vue'
import ArticleDraftsDialog from '../components/ArticleDraftsDialog.vue'
import DocumentUploadDialog from '../components/DocumentUploadDialog.vue'
import DocumentDeleteDialog from '../components/DocumentDeleteDialog.vue'
import DocumentSelectionBar from '../components/DocumentSelectionBar.vue'
import { canSelectDocument, lifecyclePayload, useDocumentSelection } from '../documentSelection'
import { documentTemplates, documentStatus, formatKind, type DocumentItem } from '../documentWorkspace'
import { api, attempt, command, dateText, query, ui } from '../api'
import { useReadState } from '../readState'
const ArticleComposer = defineAsyncComponent(() => import('../components/ArticleComposer.vue'))
const route=useRoute(), router=useRouter()
const {state:readState,run:readPage}=useReadState(), {state:contentState,run:readContent}=useReadState()
type View='overview'|'all'|'favorites'|'trash'|'search'
const libraries=ref<any[]>([]), library=ref(''), view=ref<View>('overview'), documents=ref<DocumentItem[]>([])
const total=ref(0),offset=ref(0),text=ref(''),sort=ref('updated'),filter=ref('all'),label=ref(''),summary=ref<any>(null)
const canvas=ref<HTMLElement|null>(null)
const busy=ref(false),mobileNav=ref(false),treeRevision=ref(0),selectionNotice=ref('')
const selected=ref<DocumentItem|null>(null),article=ref<any>(null),chunks=ref<any[]>([]),cursor=ref<number|null>(null)
const ancestors=ref<any[]>([]),children=ref<DocumentItem[]>([]),childrenTotal=ref(0),relatedVersion=ref(0)
const searchPanel=ref<InstanceType<typeof DocumentSearchPanel>>(),evidence=ref<EvidencePage>()
const settingsDocument=ref<DocumentItem|null>(null),historyDocument=ref<DocumentItem|null>(null)
const deletion=ref<{documents:DocumentItem[];permanent:boolean}|null>(null),policy=ref<{documents:DocumentItem[];enabled:boolean}|null>(null)
const composerMounted=ref(false),composing=ref(false),editing=ref(''),composeParent=ref<string|null>(null),template=ref('blank')
const composer=ref<InstanceType<typeof ArticleComposer>|null>(null),draftsOpen=ref(false),draftId=ref(''),localKey=ref('')
const spaceDialog=ref<'new'|'edit'|null>(null),spaceName=ref(''),spaceDescription=ref('')
const fileInput=ref<HTMLInputElement|null>(null),replacementInput=ref<HTMLInputElement|null>(null),replacement=ref<DocumentItem|null>(null),uploads=ref<File[]>([]),uploadParent=ref<string|null>(null)
const {choices,ids:choiceIds,clear:clearChoices,toggle:toggleChoice,selectPage,reconcile}=useDocumentSelection()
const selectable=computed(()=>documents.value.filter(canSelectDocument)), trashView=computed(()=>view.value==='trash')
const space=computed(()=>libraries.value.find(item=>item.id===library.value)),spaceTitle=computed(()=>space.value?.name||tr('全部空间'))
const templatesFor=ref<DocumentItem>(), templatesOpen=ref(false)
const paragraphsFor=ref<DocumentItem>(), paragraphsOpen=ref(false)
function templates(doc?:DocumentItem){mobileNav.value=false;templatesFor.value=doc;templatesOpen.value=true}
function paragraphs(doc?:DocumentItem){mobileNav.value=false;paragraphsFor.value=doc;paragraphsOpen.value=true}
async function newDraft(target:DraftTarget){
  templatesOpen.value=false;paragraphsOpen.value=false
  await composer.value?.preserve()
  recoverDraft(target)
}
function locateBlock(block:string){
  const id=paragraphsFor.value?.id
  paragraphsOpen.value=false
  if(id)void router.push({path:'/knowledge',query:{id,block}})
}
const hasReader=computed(()=>!!route.query.id&&!composing.value)
const viewTitle=computed(()=>({overview:spaceTitle.value,all:tr('全部文档'),favorites:tr('我的收藏'),trash:tr('回收站'),search:tr('全文搜索')})[view.value])
const navItems = computed(() => [{id:'overview',name:tr('空间概览'),icon:FolderOpen},{id:'all',name:tr('全部文档'),icon:BookOpen},{id:'favorites',name:tr('我的收藏'),icon:Star},{id:'trash',name:tr('回收站'),icon:Trash2}] as const)
let routeGeneration=0,initialized=false,timer:number
function clearSelection(){clearChoices();selectionNotice.value=''}
function navigate(id?:string,revision?:string,chunk?:string) {
  mobileNav.value=false
  const state=view.value==='search'?searchRoute(library.value,searchOptions(route.query)):{space:library.value,view:view.value}
  return router.push({path:'/knowledge',query:{...state,...(id?{id}:{}),...(revision?{revision}:{}),...(chunk?{chunk}:{})}})
}
function home(){composing.value=false;void navigate()}
function open(doc:DocumentItem|string,revision?:string,chunk?:string){
  if(typeof doc==='string')void navigate(doc,revision,chunk)
  else void navigate(doc.document_id||doc.id,revision||doc.revision,doc.chunk_id)
}
async function changeView(next:View){
  const prior=route.fullPath
  view.value=next;text.value='';label.value='';filter.value='all';clearSelection();mobileNav.value=false
  if(next==='search')await router.push({path:'/knowledge',query:{space:library.value,view:'search'}})
  else await navigate()
  if(prior===route.fullPath)await applyRoute()
}
function changeSpace(){
  label.value='';filter.value='all';mobileNav.value=false
  if(view.value==='search'){
    const options=searchOptions(route.query)
    void router.push({path:'/knowledge',query:searchRoute(library.value,{...options,ancestor:'',label:'',page:1})})
  }else{view.value='overview';text.value='';void navigate()}
}
async function load(quiet=false){
  const chosenLibrary=library.value,currentOffset=offset.value,inTrash=trashView.value,currentView=view.value
  const params:any={offset:currentOffset,limit:20,query:currentView==='search'?'':text.value.trim()}
  if(!inTrash){params.sort=sort.value;if(currentView==='favorites')params.favorite=true;if(filter.value!=='all')params.search_enabled=filter.value==='on';if(label.value)params.label=label.value}
  await readPage(async()=>{
    const spaces=await query('kb_list_libraries'),nextLibrary=chosenLibrary||spaces.items[0]?.id||''
    params.library_id=nextLibrary&&nextLibrary!=='*'?nextLibrary:null
    const [data,stats]=await Promise.all([query(inTrash?'kb_list_trash':'kb_list_documents',params),params.library_id?query('kb_workspace_summary',{library_id:params.library_id}):Promise.resolve(null)])
    const nextOffset=currentOffset&&!data.items.length?Math.max(0,Math.floor((data.total-1)/20)*20):currentOffset
    const page=nextOffset!==currentOffset?await query(inTrash?'kb_list_trash':'kb_list_documents',{...params,offset:nextOffset}):data
    return{spaces,nextLibrary,page,stats,nextOffset}
  },data=>{libraries.value=data.spaces.items;library.value=data.nextLibrary;documents.value=data.page.items;total.value=data.page.total;summary.value=data.stats;offset.value=data.nextOffset;if(reconcile(data.page.items))selectionNotice.value=tr('部分所选文档已变化，已取消对应选择，请重新核对。')},quiet)
}
async function readDocument(id:string,revision?:string,quiet=false){
  const epoch=routeGeneration,inTrash=trashView.value
  const chunkId=route.query.id===id?String(route.query.chunk||''):''
  const clear=()=>{
    selected.value=null;article.value=null;ancestors.value=[];evidence.value=undefined
    chunks.value=[];cursor.value=null;children.value=[];childrenTotal.value=0
  }
  if(!quiet)clear()
  const ok=await readContent(async()=>{
    let pinned:EvidencePage|undefined
    if(chunkId){
      if(!revision||inTrash)throw Error(tr('无法核对这条证据，请重新搜索。'))
      const key={document_id:id,revision,chunk_id:chunkId}
      const response=await query('kb_read_chunk',{...key,neighbors:1})
      pinned=checkedEvidence(key,response.items)
    }
    const data=await query(inTrash?'kb_read_trashed_document':'kb_read_document',{document_id:id,revision:revision||null})
    checkDocumentPage(data,id,revision)
    const [rich,nav]=await Promise.all([
      !inTrash&&/\.(html?|md|txt)$/i.test(data.source_path)?query('kb_read_article',{document_id:id,revision:revision||null,with_blocks:!revision}).catch(e=>{
        if(!pinned||!originalUnavailable(e))throw e
        data.article_notice=tr('原件暂不可读，以下是同一修订的解析文字。')
        return null
      }):Promise.resolve(data.article||null),
      inTrash?Promise.resolve({ancestors:[],children:{items:[],total:0}}):query('kb_document_navigation',{document_id:id})
    ])
    if(rich && !inTrash)checkDocumentPage(rich,id,revision)
    return{data,rich,nav,pinned}
  },({data,rich,nav,pinned})=>{
    if(epoch!==routeGeneration)return
    evidence.value=pinned
    selected.value={...data,requested_revision:revision,original_revision:revision||null};article.value=rich;chunks.value=data.items;cursor.value=data.next_cursor
    ancestors.value=nav.ancestors;children.value=nav.children.items;childrenTotal.value=nav.children.total
    if(view.value!=='search'&&library.value!==data.library_id){library.value=data.library_id;void load()}
  },quiet)
  if(!ok&&epoch===routeGeneration&&contentState.error){
    clear()
    contentState.ready=false
  }
}
async function more(){
  if(!selected.value||busy.value)return
  const doc=selected.value,epoch=routeGeneration
  busy.value=true
  await attempt(async()=>{
    const data=await query(doc.trashed_at?'kb_read_trashed_document':'kb_read_document',{document_id:doc.id,revision:doc.revision,cursor:cursor.value})
    if(epoch!==routeGeneration||doc!==selected.value)return
    checkDocumentPage(data,doc.id,doc.revision)
    chunks.value.push(...data.items);cursor.value=data.next_cursor
  })
  busy.value=false
}
async function applyRoute(){
  const epoch=++routeGeneration;evidence.value=undefined;clearSelection();offset.value=0;composing.value=false;selected.value=null
  const requested=String(route.query.view||(route.query.q?'search':'overview'))
  view.value=['overview','all','favorites','trash','search'].includes(requested)?requested as View:'overview'
  library.value=String(route.query.space||(route.query.q?'*':library.value));text.value=String(route.query.q||'')
  const id=String(route.query.id||''),revision=route.query.revision?String(route.query.revision):undefined
  await load();if(epoch!==routeGeneration)return
  if(route.query.draft){await attempt(async()=>{const row=await query('article_read_draft',{draft_id:String(route.query.draft),account_id:ui.user.user_id});if(epoch===routeGeneration&&row.state==='active')recoverDraft(row)});}else if(id)await readDocument(id,revision)
  await nextTick();if(epoch===routeGeneration&&canvas.value)canvas.value.scrollTop=0
}
async function find(){clearSelection();offset.value=0;await load()}
function changeFilter(){clearSelection();offset.value=0;void load()}
function page(step:number){clearSelection();offset.value+=step;void load()}
function selectLabel(value:string){label.value=value;view.value='all';text.value='';void navigate();void load()}
function compose(doc?:DocumentItem,kind='blank',parent:string|null=null){mobileNav.value=false;draftId.value='';localKey.value='';composerMounted.value=true;editing.value=doc?.id||'';composeParent.value=parent;template.value=kind;composing.value=true;if(doc)library.value=doc.library_id}
async function showDrafts(){await composer.value?.preserve();composing.value=false;composerMounted.value=false;mobileNav.value=false;draftsOpen.value=true}
function recoverDraft(row:{id:string;localKey?:string;document_id?:string;library_id:string}){draftsOpen.value=false;draftId.value=row.id;localKey.value=row.localKey||'';editing.value=row.document_id||'';library.value=row.library_id;composeParent.value=null;template.value='blank';composerMounted.value=true;composing.value=true}
async function saved(libraryId:string,id:string){composing.value=false;library.value=libraryId;view.value='all';text.value='';clearSelection();treeRevision.value++;await navigate(id);await load();await readDocument(id)}
async function refresh(){treeRevision.value++;await load(true);if(hasReader.value&&route.query.id)await readDocument(String(route.query.id),route.query.revision?String(route.query.revision):undefined,true);else if(view.value==='search')searchPanel.value?.refresh()}
async function updated(){settingsDocument.value=null;clearSelection();ui.message=tr('文档设置已保存。');await refresh()}
function askDelete(docs:DocumentItem[],permanent=false){ui.error='';deletion.value={documents:docs.map(doc=>({...doc})),permanent}}
async function deleteConfirmed(){
  if(!deletion.value||busy.value)return;const{documents:docs,permanent}=deletion.value;busy.value=true
  await attempt(async()=>{await command(permanent?'kb_purge_documents':'kb_trash_documents',{documents:docs.map(lifecyclePayload),...(permanent?{confirmed:true}:{})});deletion.value=null;clearSelection();ui.message=permanent?tr('已确认删除，清理完成后会从回收站移除。'):tr('文档已移入回收站；子页面保持原样。');if(selected.value&&docs.some(d=>d.id===selected.value?.id)){selected.value=null;await navigate()}await refresh()});busy.value=false
}
async function restore(docs:DocumentItem[]){if(busy.value)return;busy.value=true;await attempt(async()=>{await command('kb_restore_documents',{documents:docs.map(lifecyclePayload)});clearSelection();ui.message=tr('已恢复 {0} 份文档。', docs.length);if(selected.value&&docs.some(d=>d.id===selected.value?.id)){selected.value=null;await navigate()}await refresh()});busy.value=false}
function askPolicy(docs:DocumentItem[],enabled:boolean){policy.value={documents:docs.map(doc=>({...doc})),enabled};ui.error=''}
async function savePolicy(){if(!policy.value||busy.value)return;const data=policy.value;busy.value=true;await attempt(async()=>{await command('kb_update_documents',{documents:data.documents.map(lifecyclePayload),search_enabled:data.enabled});policy.value=null;clearSelection();ui.message=data.enabled?tr('已开启检索，正在后台重建索引。'):tr('已设为仅阅读，正文已从检索和 AI 读取中排除。');await refresh()});busy.value=false}
async function action(name:string,doc:DocumentItem){
  if(busy.value)return
  if(name==='searchWithin'){
    await router.push({path:'/knowledge',query:{space:doc.library_id,view:'search',ancestor:doc.id}})
    return
  }
  if(name==='paragraphs')return paragraphs(doc)
  if(name==='template')return templates(doc)
  if(name==='edit')return compose(doc)
  if(name==='child')return compose(undefined,'blank',doc.id)
  if(name==='settings'){settingsDocument.value=doc;return}
  if(name==='history'){historyDocument.value=doc;return}
  if(name==='trash'||name==='purge')return askDelete([doc],name==='purge')
  if(name==='restore')return restore([doc])
  if(name==='policy')return askPolicy([doc],!doc.search_enabled)
  if(name==='replace'){replacement.value=doc;replacementInput.value?.click();return}
  busy.value=true
  await attempt(async()=>{
    if(name==='favorite')await command('kb_update_document',{...lifecyclePayload(doc),favorite:!doc.favorite})
    else if(name==='retry')await command('kb_retry_document',{document_id:doc.id})
    else if(name==='todo'){const lists=await query('todo_list_lists');if(!lists.items.length)throw Error(tr('请先创建一个待办清单。'));await command('todo_from_document',{list_id:lists.items[0].id,document_id:doc.id});relatedVersion.value++;ui.message=tr('已添加阅读待办。')}
    await refresh()
  });busy.value=false
}
function pickFiles(event:Event){uploads.value=Array.from((event.target as HTMLInputElement).files||[]);uploadParent.value=selected.value&&!selected.value.trashed_at?selected.value.id:null;if(fileInput.value)fileInput.value.value=''}
async function replaceOriginal(event:Event){const file=(event.target as HTMLInputElement).files?.[0],doc=replacement.value;if(!file||!doc)return;busy.value=true;await attempt(async()=>{const form=new FormData();form.append('file',file);form.append('replace_document_id',doc.id);form.append('expected_hash',doc.content_hash);await api('libraries/'+doc.library_id+'/upload',{method:'POST',body:form,headers:{'Idempotency-Key':crypto.randomUUID()}});ui.message=tr('新原件已保存，正在后台处理。');await refresh()});busy.value=false;if(replacementInput.value)replacementInput.value.value=''}
function editSpace(mode:'new'|'edit'){spaceDialog.value=mode;spaceName.value=mode==='edit'?space.value?.name||'':'';spaceDescription.value=mode==='edit'?space.value?.description||'':''}
async function saveSpace(){busy.value=true;await attempt(async()=>{const data=await command(spaceDialog.value==='edit'?'kb_update_library':'kb_create_library',{name:spaceName.value,description:spaceDescription.value,...(spaceDialog.value==='edit'?{library_id:library.value,expected_version:space.value.version}:{})});library.value=data.id;spaceDialog.value=null;view.value='overview';await navigate();await load();treeRevision.value++});busy.value=false}
watch(()=>route.fullPath,()=>{if(initialized)void applyRoute()})
onMounted(async()=>{initialized=true;await applyRoute();timer=window.setInterval(()=>{if(document.hidden||templatesOpen.value||paragraphsOpen.value||busy.value||composing.value||settingsDocument.value||deletion.value||policy.value||spaceDialog.value||uploads.value.length||readState.pending)return;if(hasReader.value&&selected.value&&['queued','processing'].includes(selected.value.status))void readDocument(selected.value.id,route.query.revision?String(route.query.revision):undefined,true);else if(!hasReader.value&&view.value!=='search')void load(true)},15000)})
onUnmounted(()=>{clearInterval(timer);routeGeneration++})
defineProps<{showSidebar?: boolean}>()
defineEmits<{sidebar: []}>()
</script>

<template>
  <section class="document-workspace">
    <SpaceTemplates v-if="templatesOpen" :library-id="templatesFor?.library_id||library" :doc="templatesFor" @close="templatesOpen=false" @draft="newDraft" @open="templatesOpen=false;open($event)"/>
    <DocumentParagraphs v-if="paragraphsOpen" :doc="paragraphsFor" :focus="paragraphsFor?String(route.query.block||''):''" :inbox="!paragraphsFor" @close="paragraphsOpen=false" @draft="newDraft" @locate="locateBlock"/>
    <header class="document-workspace-bar"><div class="document-workspace-name"><UiButton v-if="showSidebar" class="icon-button document-rail-button" :aria-label="tr('展开工作台侧栏')" @click="$emit('sidebar')"><PanelLeftOpen :size="18"/></UiButton><UiButton class="icon-button document-mobile-nav" :aria-label="tr('切换空间导航')" :aria-expanded="mobileNav" @click="mobileNav=!mobileNav"><Menu :size="19"/></UiButton><BookOpen :size="19"/><strong>{{ tr('文档') }}</strong><ChevronRight :size="14"/><span>{{spaceTitle}}</span></div><div class="inline-actions"><UiButton class="icon-button" :aria-label="tr('全文搜索')" @click="changeView('search')"><Search :size="18"/></UiButton><UiButton class="document-upload" :aria-label="tr('上传')" :disabled="busy||!space" @click="fileInput?.click()"><Upload :size="15"/><span>{{ tr('上传') }}</span></UiButton><UiButton class="primary" :aria-label="tr('新建文档')" :disabled="busy||!space" @click="compose()"><Plus :size="17"/><span>{{ tr('新建文档') }}</span></UiButton></div></header>
    <div class="document-workspace-body">
      <button v-if="mobileNav" class="document-nav-scrim" data-dialog-close :aria-label="tr('关闭空间导航')" @click="mobileNav=false"/>
      <aside @keydown.esc.stop="mobileNav=false" class="document-space-nav" :class="{'is-open':mobileNav}">
        <div class="document-space-picker"><UiSelect v-model="library" :aria-label="tr('文档空间')" :disabled="busy" :options="[{value:'*',label:tr('全部空间')},...libraries.map(item=>({value:item.id,label:item.name}))]" @change="changeSpace"/><UiButton class="icon-button" :aria-label="tr('新建空间')" @click="editSpace('new')"><Plus :size="16"/></UiButton></div>
        <nav class="document-space-views" :aria-label="tr('文档视图')"><UiButton v-for="item in navItems" :key="item.id" :class="{'is-active':view===item.id&&!hasReader&&!composing}" :aria-current="view===item.id&&!hasReader&&!composing?'page':undefined" @click="changeView(item.id)"><component :is="item.icon" :size="17"/><span>{{item.name}}</span><small v-if="item.id==='favorites'&&summary?.favorites">{{summary.favorites}}</small></UiButton><UiButton v-if="space" @click="templates()"><LayoutTemplate :size="17"/><span>{{tr('空间模板')}}</span></UiButton><UiButton @click="paragraphs()"><NotebookPen :size="17"/><span>{{tr('修改建议')}}</span></UiButton><UiButton @click="showDrafts"><FilePenLine :size="17"/><span>{{ tr('草稿箱') }}</span></UiButton></nav>
        <DocumentTree :library="library" :selected="selected?.id" :revision="treeRevision" :ancestors="ancestors" @open="open" @create="compose(undefined,'blank',$event?.id||null)"/>
        <div v-if="space" class="document-space-footer"><UiButton class="text-button" @click="editSpace('edit')"><Settings2 :size="16"/>{{ tr('空间设置') }}</UiButton></div>
      </aside>
      <div ref="canvas" :inert="mobileNav" class="document-canvas" :class="{'is-editing':composing}">
        <ArticleComposer ref="composer" v-if="composerMounted" :draft-id="draftId" :local-key="localKey" :open="composing" embedded :libraries="libraries" :initial-library="library" :document-id="editing" :initial-parent="composeParent" :initial-template="template" @close="composing=false" @saved="saved"/>
        <UiLoadState v-if="hasReader" :state="contentState" :loading-text="tr('正在打开文档…')" @retry="readDocument(String(route.query.id),route.query.revision?String(route.query.revision):undefined)"><DocumentReader v-if="selected" :document="selected" :focus="String(route.query.block||'')" :evidence="evidence" :article="article" :chunks="chunks" :cursor="cursor" :ancestors="ancestors" :children="children" :children-total="childrenTotal" :library-name="view==='search'?tr('返回搜索结果'):spaceTitle"  :busy="busy" :related-version="relatedVersion" @open="open" @home="home" @action="action" @more="more" @label="selectLabel"/></UiLoadState>
        <div v-else-if="!composing" class="document-space-content">
          <div class="document-space-heading"><div><p class="document-eyebrow">{{view==='overview'?tr('你的知识空间'):tr('空间文档')}}</p><h1>{{viewTitle}}</h1><p v-if="view==='overview' && space?.description">{{ space.description }}</p><p v-else-if="view==='trash'">{{ tr('文档可随时恢复。彻底删除前需要再次确认。') }}</p><p v-else-if="view==='search'">{{ tr('综合搜索会查找相关段落。按原词找不调用模型，仅标题也能查找仅阅读文档。') }}</p></div><UiButton class="icon-button" :aria-label="tr('刷新文档')" :disabled="busy||readState.pending" @click="refresh"><RefreshCw :size="17"/></UiButton></div>
          <template v-if="view==='overview'"><div class="document-template-grid"><UiButton v-for="item in documentTemplates" :key="item.id" :disabled="!space" @click="compose(undefined,item.id)"><span class="document-template-icon"><Plus v-if="item.id==='blank'" :size="20"/><Users v-else-if="item.id==='meeting'" :size="20"/><NotebookPen v-else-if="item.id==='note'" :size="20"/><LayoutTemplate v-else :size="20"/></span><strong>{{item.name}}</strong><small>{{item.description}}</small><ArrowUpRight :size="15"/></UiButton></div><div v-if="summary" class="document-space-stats"><span><b>{{summary.total}}</b> {{ tr('份文档') }}</span><span><b>{{summary.favorites}}</b> {{ tr('份收藏') }}</span><span><b>{{summary.searchable}}</b> {{ tr('份参与检索') }}</span></div></template>
          <form v-if="view!=='search'" class="document-filter-bar"  @submit.prevent="find"><div class="document-title-search"><Search :size="17"/><UiInput v-model="text" :placeholder="tr('按标题查找文档…')" :aria-label="tr('查找文档标题')"/></div><UiButton type="submit" :disabled="busy">{{tr('查找')}}</UiButton><template v-if="view!=='trash'"><UiSelect v-model="filter" class="document-filter-select" :aria-label="tr('检索范围筛选')" :options="[{value:'all',label:tr('全部检索设置')},{value:'on',label:tr('参与检索')},{value:'off',label:tr('仅阅读')}]" @change="changeFilter"/><UiSelect v-model="sort" class="document-sort-select" :aria-label="tr('文档排序')" :options="[{value:'updated',label:tr('最近更新')},{value:'title',label:tr('标题排序')}]" @change="changeFilter"/></template></form>
          <div v-if="view!=='search'&&view!=='trash'&&summary?.labels?.length" class="document-tags document-filter-tags"><UiButton :class="{active:!label}" @click="label='';changeFilter()">{{ tr('全部标签') }}</UiButton><UiButton v-for="tag in summary.labels" :key="tag" :class="{active:label===tag}" @click="label=tag;changeFilter()">{{tag}}</UiButton></div>
          <DocumentSearchPanel v-if="view==='search'" ref="searchPanel" :key="route.fullPath" :library="library" :labels="summary?.labels||[]" :spaces="libraries" @open="open"/>
          <UiLoadState v-else :state="readState" :loading-text="tr('正在读取文档…')" @retry="load()"><section class="document-list-section"><div class="document-list-heading"><h2>{{view==='overview'?tr('最近更新'):view==='favorites'?tr('收藏的文档'):view==='trash'?tr('已移入回收站'):tr('文档')}}<span>{{total}}</span></h2><UiButton v-if="view==='overview'" class="text-button" @click="changeView('all')">{{ tr('查看全部') }}<ChevronRight :size="14"/></UiButton></div>
            <DocumentSelectionBar v-if="documents.length" :count="choices.length" :selectable="selectable.length" :trash="trashView" :busy="busy||readState.pending" :notice="selectionNotice" :cleaning="documents.some(doc=>!!doc.purge_requested_at)" @select-page="selectPage(documents,$event)" @clear="clearSelection" @trash="askDelete(choices as DocumentItem[])" @restore="restore(choices as DocumentItem[])" @purge="askDelete(choices as DocumentItem[],true)"><template #actions><UiButton v-if="!trashView" :disabled="busy" @click="askPolicy(choices as DocumentItem[],true)"><SearchCheck :size="15"/>{{ tr('参与检索') }}</UiButton><UiButton v-if="!trashView" :disabled="busy" @click="askPolicy(choices as DocumentItem[],false)"><SearchX :size="15"/>{{ tr('仅阅读') }}</UiButton></template></DocumentSelectionBar>
            <div v-if="!documents.length" class="document-list-empty"><component :is="trashView?Trash2:view==='favorites'?Star:BookOpen" :size="32"/><h3>{{text||label||filter!=='all'?tr('没有匹配的文档'):trashView?tr('回收站是空的'):view==='favorites'?tr('把常用文档收藏在这里'):tr('从第一份文档开始')}}</h3><p>{{text||label||filter!=='all'?tr('试试其他标题或筛选条件。'):trashView?tr('暂时不用的文档会在这里保留。'):view==='favorites'?tr('点击文档旁的星标，之后就能快速找到。'):tr('写下想法、使用模板，或上传已有资料。')}}</p><UiButton v-if="!libraries.length" class="primary" @click="editSpace('new')">{{ tr('创建第一个空间') }}</UiButton><UiButton v-else-if="!trashView&&view!=='favorites'&&!text&&!label&&filter==='all'" :disabled="!space" @click="compose()"><Plus :size="16"/>{{ tr('新建文档') }}</UiButton></div>
            <article v-for="doc in documents" :key="doc.id" class="document-list-row" :class="{'is-selected':choiceIds.has(doc.id)}"><UiCheckbox :model-value="choiceIds.has(doc.id)" :disabled="busy||readState.pending||!canSelectDocument(doc)" :aria-label="tr('选择 ')+doc.title" @update:model-value="toggleChoice(doc,!!$event)"/><span class="document-format-icon"><FileText :size="20"/></span><div class="document-row-content"><UiButton class="text-button document-row-title" @click="open(doc)">{{doc.title}}</UiButton><div class="document-row-subtitle"><span>{{formatKind(doc.source_path)}}</span><span v-if="library==='*'">{{libraries.find(item=>item.id===doc.library_id)?.name}}</span><span v-for="tag in doc.labels.slice(0,3)" :key="tag" class="document-mini-tag">{{tag}}</span><span v-if="doc.status!=='ready'">{{documentStatus(doc)}}</span></div><small v-if="doc.error_code&&!trashView" class="document-row-warning">{{ tr('正文处理需要检查，可在文档中下载原件或重试。') }}</small><small v-if="doc.purge_error" class="document-row-warning">{{ tr('清理尚未完成，原件保留，可在菜单中重试。') }}</small></div><div class="document-row-meta"><UiButton v-if="!trashView" class="document-policy-button" :class="{'is-off':!doc.search_enabled}" :disabled="busy" :aria-label="tr('{0}：{1}', doc.title, doc.search_enabled?tr('参与检索'):tr('仅阅读'))" @click="askPolicy([doc],!doc.search_enabled)"><SearchCheck v-if="doc.search_enabled" :size="13"/><SearchX v-else :size="13"/><span>{{doc.search_enabled?tr('参与检索'):tr('仅阅读')}}</span></UiButton><time>{{dateText(trashView?doc.trashed_at:doc.updated_at)}}</time></div><UiButton v-if="!trashView" class="icon-button document-row-star" :class="{'is-starred':doc.favorite}" :aria-label="(doc.favorite?tr('取消收藏 '):tr('收藏 '))+doc.title" :aria-pressed="doc.favorite" :disabled="busy" @click="action('favorite',doc)"><Star :size="16" :fill="doc.favorite?'currentColor':'none'"/></UiButton><DocumentMenu :document="doc" :busy="busy" @action="action($event,doc)"/></article>
            <div v-if="total>20" class="pagination"><UiButton :disabled="offset===0||busy||readState.pending" @click="page(-20)">{{ tr('上一页') }}</UiButton><span>{{offset+1}}–{{Math.min(offset+20,total)}} / {{total}}</span><UiButton :disabled="offset+20>=total||busy||readState.pending" @click="page(20)">{{ tr('下一页') }}</UiButton></div>
          </section></UiLoadState>
          <p class="document-space-note">{{ tr('文档原件与检索索引独立保存。关闭检索不会影响文档的阅读和编辑。') }}</p>
        </div>
      </div>
    </div>
    <input ref="fileInput" type="file" multiple class="screen-reader" tabindex="-1" @change="pickFiles"><input ref="replacementInput" type="file" class="screen-reader" tabindex="-1" @change="replaceOriginal">
    <DocumentSettingsDialog v-if="settingsDocument" :document="settingsDocument" @close="settingsDocument=null" @saved="updated"/>
    <ArticleDraftsDialog v-if="draftsOpen" @close="draftsOpen=false" @open="recoverDraft"/>
    <DocumentHistoryDialog v-if="historyDocument" :document="historyDocument" @close="historyDocument=null" @restored="saved(historyDocument!.library_id,historyDocument!.id);historyDocument=null"/>
    <DocumentUploadDialog v-if="uploads.length" :files="uploads" :library="library" :library-name="view==='search'?tr('返回搜索结果'):spaceTitle"  :parent="uploadParent" @close="uploads=[]" @saved="refresh"/>
    <DocumentDeleteDialog v-if="deletion" :documents="deletion.documents" :permanent="deletion.permanent" :busy="busy" :error="ui.error" @close="deletion=null" @confirm="deleteConfirmed"/>
    <div v-if="policy" class="modal-backdrop" @click.self="!busy&&(policy=null)"><UiDialog as="form" class="document-settings-dialog" :aria-label="tr('调整文档检索设置')" @submit.prevent="savePolicy"><div class="modal-head"><h2>{{policy.enabled?tr('开启文档检索'):tr('设为仅阅读')}}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭检索设置')" :disabled="busy" @click="policy=null"><X :size="20"/></UiButton></div><div class="modal-body"><p>{{ tr('将对 {0} 份文档应用此设置。', policy.documents.length) }}</p><ul class="document-policy-names"><li v-for="doc in policy.documents" :key="doc.id">{{doc.title}}</li></ul><p v-if="policy.enabled">{{ tr('正文与支持的图片将交给管理员配置的检索模型，并允许 AI 工具读取。后台完成索引后即可检索。') }}</p><template v-else><p>{{ tr('继续保留阅读、编辑、下载和按标题查找。正文将从全文检索及后续 AI 工具读取中排除。') }}</p><p class="muted">{{ tr('此设置不连带修改子页面，也不能收回已经发送给模型的内容或已有对话记录。') }}</p></template><p v-if="ui.error" role="alert" class="inline-error">{{ui.error}}</p></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="policy=null">{{ tr('取消') }}</UiButton><UiButton type="submit" class="primary" :disabled="busy">{{busy?tr('正在保存…'):tr('确认设置')}}</UiButton></div></UiDialog></div>
    <div v-if="spaceDialog" class="modal-backdrop" @click.self="!busy&&(spaceDialog=null)"><UiDialog as="form" class="document-settings-dialog" :aria-label="tr('空间设置')" @submit.prevent="saveSpace"><div class="modal-head"><h2>{{spaceDialog==='new'?tr('新建空间'):tr('空间设置')}}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭空间设置')" :disabled="busy" @click="spaceDialog=null"><X :size="20"/></UiButton></div><div class="modal-body"><UiField><template #label>{{ tr('空间名称') }}</template><UiInput v-model="spaceName" required maxlength="120" :disabled="busy"/></UiField><UiField><template #label>{{ tr('空间说明') }}</template><UiInput as="textarea" v-model="spaceDescription" maxlength="600" :rows="4" :placeholder="tr('这个空间用来记录什么？')" :disabled="busy"/></UiField></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="spaceDialog=null">{{ tr('取消') }}</UiButton><UiButton type="submit" class="primary" :disabled="busy||!spaceName.trim()">{{busy?tr('正在保存…'):tr('保存空间')}}</UiButton></div></UiDialog></div>
  </section>
</template>
