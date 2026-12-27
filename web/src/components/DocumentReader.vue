<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { ArrowLeft, CheckCheck, ChevronRight, Clock3, Download, FilePenLine, FileText, Link2, List, Plus, SearchCheck, SearchX, Star, Upload } from '@lucide/vue'
import { dateText, previewQuery, ui } from '../api'
import { documentBody, documentStatus, formatKind, type DocumentItem } from '../documentWorkspace'
import { publicLink } from '../richArticle'
import { LayoutTemplate, ScanText } from '@lucide/vue'
import { lifecyclePayload } from '../documentSelection'
import { validBlockId, type PageBlock } from '../documentBlocks'
import DocumentRelations from './DocumentRelations.vue'
import DocumentMenu from './DocumentMenu.vue'
import RelatedItems from './RelatedItems.vue'
import DocumentEvidence from './DocumentEvidence.vue'
import { documentHref, freshnessLabel, type EvidencePage } from '../documentSearch'
import { sourceLocation as locationText } from '../assistantResults'
const props=defineProps<{document:DocumentItem;focus?:string;evidence?:EvidencePage;article:any;chunks:any[];cursor:number|null;ancestors:{id:string;title:string}[];children:DocumentItem[];childrenTotal:number;libraryName:string;busy:boolean;relatedVersion:number}>()
const emit=defineEmits<{open:[id:string,revision?:string];home:[];action:[name:string,doc:DocumentItem];more:[];label:[value:string]}>()
const body=computed(()=>documentBody(props.article?.body||'',props.article?.format||'')), toc=ref(false), content=ref<HTMLElement>()
const editable=computed(()=>/\.(html?|md|txt)$/i.test(props.document.source_path))
const historical=computed(()=>props.article ? !props.article.is_current : !!props.document.requested_revision&&props.document.revision!==props.document.active_revision)
const pinned=computed(()=>!!props.document.requested_revision&&!props.document.trashed_at)
const indexedAt=computed(()=>props.evidence?.selected.indexed_at||props.chunks[0]?.indexed_at)
const versionNotice=computed(()=>!props.article&&props.chunks.length?freshnessLabel(props.chunks[0]):'')
const anchor=ref<PageBlock>(), anchorError=ref('')
let seq=0
watch(()=>[props.focus,props.document.id,props.document.lifecycle_version,props.document.content_hash,props.document.trashed_at,pinned.value].join(":"),async()=>{
  const request=++seq
  anchor.value=undefined;anchorError.value=''
  await nextTick()
  content.value?.querySelector('.block-highlight')?.classList.remove('block-highlight')
  if(!props.focus||pinned.value||props.document.trashed_at)return
  try{
    if(!validBlockId(props.focus))throw Error(tr('无效的段落链接'))
    const result=await previewQuery('kb_read_blocks',{...lifecyclePayload(props.document),block_id:props.focus})
    if(request!==seq)return
    anchor.value=result.items[0]
    await nextTick()
    if(request!==seq)return
    const node=content.value?.querySelector('[data-kc-block="'+anchor.value?.block_id+'"]')
    node?.classList.add('block-highlight')
    node?.scrollIntoView({block:'center'})
  }catch(e:any){if(request===seq)anchorError.value=e.message}
},{immediate:true})
onUnmounted(()=>seq++)
function scrollTo(id:string) { content.value?.querySelector('#'+id)?.scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});toc.value=false }
async function copyLink(fixed=false) {
  const key = fixed&&props.evidence ? props.evidence.selected : {document_id:props.document.id}
  const url = new URL(documentHref(key,!!props.document.trashed_at),location.origin)
  try {
    await navigator.clipboard.writeText(url.href)
    ui.message=fixed?tr('证据链接已复制。'):tr('文档链接已复制。')
  }catch{ui.error=tr('复制失败，请检查浏览器的剪贴板权限。')}
}
</script>
<template>
  <section class="document-reader">
    <nav class="document-breadcrumbs" :aria-label="tr('文档位置')"><UiButton class="text-button" @click="$emit('home')"><ArrowLeft :size="15"/>{{libraryName}}</UiButton><template v-for="ancestor in ancestors" :key="ancestor.id"><ChevronRight :size="12"/><UiButton class="text-button" @click="$emit('open',ancestor.id)">{{ancestor.title}}</UiButton></template><ChevronRight :size="12"/><span>{{ tr('当前页面') }}</span></nav>
    <div class="document-reader-header"><div class="document-reader-kind"><span><FileText :size="14"/>{{formatKind(document.source_path)}}</span><span v-if="historical" class="badge">{{ tr('历史版本') }}</span><span v-if="document.trashed_at" class="badge">{{ tr('回收站') }}</span><span v-else-if="document.status!=='ready'" class="muted">{{documentStatus(document)}}</span></div><h1>{{document.title}}</h1>
      <div class="document-reader-meta">
        <span v-if="!pinned">{{ tr('更新于 {0}', dateText(document.updated_at)) }}</span>
        <span v-else-if="indexedAt">{{tr('解析于 {0}',dateText(indexedAt))}}</span>
        <span v-if="article"><Clock3 :size="13"/>{{ tr('约 {0} 分钟阅读', body.minutes) }}</span>
        <span class="document-policy-label" :class="{'is-off':!document.search_enabled}"><SearchCheck v-if="document.search_enabled" :size="13"/><SearchX v-else :size="13"/>{{document.search_enabled?tr('参与检索'):tr('仅阅读')}}</span>
      </div>
      <div class="document-reader-tools"><div class="inline-actions"><UiButton v-if="!document.trashed_at&&editable&&!pinned" class="primary" :disabled="busy" @click="$emit('action','edit',document)"><FilePenLine :size="15"/>{{ tr('编辑文档') }}</UiButton><UiButton v-if="!document.trashed_at&&!pinned" :disabled="busy" @click="$emit('action','child',document)"><Plus :size="15"/>{{ tr('子页面') }}</UiButton><UiButton v-if="document.trashed_at" :disabled="busy||!!document.purge_requested_at" @click="$emit('action','restore',document)">{{ tr('恢复文档') }}</UiButton><UiButton v-if="!document.trashed_at" class="icon-button" :class="{'is-starred':document.favorite}" :aria-label="document.favorite?tr('取消收藏'):tr('收藏文档')" :aria-pressed="document.favorite" :disabled="busy" @click="$emit('action','favorite',document)"><Star :size="17" :fill="document.favorite?'currentColor':'none'"/></UiButton><UiButton class="icon-button" :aria-label="tr('复制文档链接')" @click="copyLink()"><Link2 :size="17"/></UiButton><UiButton v-if="body.headings.length" class="icon-button document-toc-toggle" :aria-label="tr('查看正文目录')" :aria-expanded="toc" @click="toc=!toc"><List :size="18"/></UiButton></div><DocumentMenu v-if="!pinned" :document="document" :busy="busy" @action="$emit('action',$event,document)"/></div>
      <div v-if="!document.trashed_at&&editable&&!pinned" class="inline-actions document-block-tools">
        <UiButton class="text-button" @click="emit('action','paragraphs',document)"><ScanText :size="16"/>{{document.search_enabled?tr('段落与 AI'):tr('段落链接')}}</UiButton>
        <UiButton class="text-button" @click="emit('action','template',document)"><LayoutTemplate :size="15"/>{{tr('保存为模板')}}</UiButton>
      </div>
      <div v-if="document.labels?.length" class="document-tags"><UiButton v-for="tag in document.labels" :key="tag" @click="$emit('label',tag)">{{tag}}</UiButton></div>
    </div>
    <p v-if="document.trashed_at" class="document-reading-notice">{{ tr('此文档在回收站中。{0}', document.purge_requested_at?tr('已确认彻底删除，等待清理完成。'):tr('恢复后即可继续编辑。子页面不会随上级页面一同删除。')) }}</p>
    <p v-if="document.article_notice" class="document-reading-notice" role="status">{{document.article_notice}}</p>
    <div v-if="anchor||anchorError" class="block-anchor" role="status"><small>{{anchor?tr('已定位到第 {0} 段 · 当前版本',anchor.position+1):tr('链接已失效或无权访问')}}</small><small v-if="anchor?.merged_from">{{tr('原段落已合并，显示合并后的内容。')}}</small><p>{{anchorError||anchor?.text}}</p><UiButton class="text-button" @click="emit('open',document.id)">{{tr('返回当前文档')}}</UiButton></div>
    <DocumentEvidence v-if="evidence" :evidence="evidence" @current="$emit('open',document.id)" @copy="copyLink(true)"/>
    <p v-else-if="pinned" class="document-reading-notice">{{historical?tr('正在阅读历史版本。'):tr('正在阅读固定修订。')}}<UiButton class="text-button" @click="$emit('open',document.id)">{{ tr('返回当前文档') }}</UiButton></p>
    <p v-if="!evidence&&versionNotice" class="document-reading-notice">{{versionNotice}} · {{tr('请下载原件核对。')}}</p>
    <div class="document-reading-layout">
      <div ref="content" class="document-reading-content">
        <p v-if="article?.source_url" class="article-source">{{ tr('来源：') }}<a :href="publicLink(article.source_url)" target="_blank" rel="noopener noreferrer">{{article.source_url}}</a></p>
        <article v-if="article&&body.html" class="rich-content document-prose" :class="{'assistant-markdown':article.format==='markdown'}" v-html="body.html"/>
        <article v-else-if="article" class="document-prose details-text">{{article.body}}</article>
        <template v-else><div v-if="!chunks.length" class="document-reader-empty"><FileText :size="36"/><h3>{{ tr('文档原件已保存') }}</h3><p>{{document.error_code?tr('正文解析尚未完成，可以下载原件阅读，或重试处理。'):tr('正文正在准备中；你也可以先下载原件阅读。')}}</p><UiButton v-if="['failed','quarantined'].includes(document.status)&&!document.trashed_at" @click="$emit('action','retry',document)">{{ tr('重试处理') }}</UiButton></div><section v-for="chunk in chunks" :key="chunk.chunk_id" class="document-reading-chunk"><small>{{locationText(chunk.location)}}</small><p>{{chunk.text}}</p></section><UiButton v-if="cursor!==null" :disabled="busy" @click="$emit('more')">{{ tr('继续阅读') }}</UiButton></template>
        <div v-if="!document.trashed_at" class="document-file-actions"><a class="button-link" :href="'/api/v1/documents/'+document.id+'/original'+(document.original_revision?'?revision='+encodeURIComponent(document.original_revision):'?current=true')"><Download :size="15"/>{{ tr('下载原件') }}</a><UiButton v-if="!pinned" :disabled="busy" @click="$emit('action','replace',document)"><Upload :size="15"/>{{ tr('更新原件') }}</UiButton><UiButton :disabled="busy" @click="$emit('action','todo',document)"><CheckCheck :size="15"/>{{ tr('添加阅读待办') }}</UiButton></div>
        <section v-if="!document.trashed_at&&childrenTotal" class="document-child-pages"><h2>{{ tr('子页面') }} <span>{{childrenTotal}}</span></h2><UiButton v-for="child in children" :key="child.id" @click="$emit('open',child.id)"><FileText :size="16"/><span>{{child.title}}</span><ChevronRight :size="15"/></UiButton><p v-if="childrenTotal>children.length" class="muted">{{ tr('其余子页面可在左侧页面树中展开查看。') }}</p></section>
        <DocumentRelations v-if="!pinned&&!document.trashed_at" :key="document.id+':'+document.lifecycle_version+':'+document.content_hash" :id="document.id"/>
        <RelatedItems v-if="!document.trashed_at" :key="document.id+':'+relatedVersion" kind="document" :id="document.id"/>
      </div>
      <aside v-if="body.headings.length" class="document-outline" :class="{'is-open':toc}"><h2>{{ tr('本页目录') }}</h2><nav :aria-label="tr('正文目录')"><a v-for="heading in body.headings" :key="heading.id" :href="'#'+heading.id" :class="{'outline-sub':heading.level>2}" @click.prevent="scrollTo(heading.id)">{{heading.title}}</a></nav></aside>
    </div>
  </section>
</template>
