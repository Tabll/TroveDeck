<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowLeft, CheckCheck, ChevronRight, Clock3, Download, FilePenLine, FileText, Link2, List, Plus, SearchCheck, SearchX, Star, Upload } from '@lucide/vue'
import { dateText, ui } from '../api'
import { documentBody, documentStatus, formatKind, type DocumentItem } from '../documentWorkspace'
import { publicLink } from '../richArticle'
import DocumentMenu from './DocumentMenu.vue'
import RelatedItems from './RelatedItems.vue'
const props=defineProps<{document:DocumentItem;article:any;chunks:any[];cursor:number|null;ancestors:{id:string;title:string}[];children:DocumentItem[];childrenTotal:number;libraryName:string;busy:boolean;relatedVersion:number}>()
const emit=defineEmits<{open:[id:string,revision?:string];home:[];action:[name:string,doc:DocumentItem];more:[];label:[value:string]}>()
const body=computed(()=>documentBody(props.article?.body||'',props.article?.format||'')), toc=ref(false), content=ref<HTMLElement>()
const editable=computed(()=>/\.(html?|md|txt)$/i.test(props.document.source_path))
const historical=computed(()=>props.article ? !props.article.is_current : !!props.document.revision&&props.document.revision!==props.document.active_revision)
function scrollTo(id:string) { content.value?.querySelector('#'+id)?.scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'start'});toc.value=false }
async function copyLink() {try{await navigator.clipboard.writeText(location.href);ui.message='文档链接已复制。'}catch{ui.error='复制失败，请从浏览器地址栏复制链接。'}}
const locationText=(value:any)=>Object.entries(value).filter(([key])=>key!=='character_start').map(([key,v])=>`${({page_start:'第',page_end:'至',line_start:'行',line_end:'至行',paragraph:'段落',sheet:'工作表',row_start:'行',row_end:'至行',slide:'幻灯片',table:'表',row:'行'} as Record<string,string>)[key]||key} ${v}`).join(' · ')
</script>
<template>
  <section class="document-reader">
    <nav class="document-breadcrumbs" aria-label="文档位置"><UiButton class="text-button" @click="$emit('home')"><ArrowLeft :size="15"/>{{libraryName}}</UiButton><template v-for="ancestor in ancestors" :key="ancestor.id"><ChevronRight :size="12"/><UiButton class="text-button" @click="$emit('open',ancestor.id)">{{ancestor.title}}</UiButton></template><ChevronRight :size="12"/><span>当前页面</span></nav>
    <div class="document-reader-header"><div class="document-reader-kind"><span><FileText :size="14"/>{{formatKind(document.source_path)}}</span><span v-if="historical" class="badge">历史版本</span><span v-if="document.trashed_at" class="badge">回收站</span><span v-else-if="document.status!=='ready'" class="muted">{{documentStatus(document)}}</span></div><h1>{{document.title}}</h1>
      <div class="document-reader-meta"><span>更新于 {{dateText(document.updated_at)}}</span><span v-if="article"><Clock3 :size="13"/>约 {{body.minutes}} 分钟阅读</span><span class="document-policy-label" :class="{'is-off':!document.search_enabled}"><SearchCheck v-if="document.search_enabled" :size="13"/><SearchX v-else :size="13"/>{{document.search_enabled?'参与检索':'仅阅读'}}</span></div>
      <div class="document-reader-tools"><div class="inline-actions"><UiButton v-if="!document.trashed_at&&editable" class="primary" :disabled="busy" @click="$emit('action','edit',document)"><FilePenLine :size="15"/>编辑文档</UiButton><UiButton v-if="!document.trashed_at" :disabled="busy" @click="$emit('action','child',document)"><Plus :size="15"/>子页面</UiButton><UiButton v-if="document.trashed_at" :disabled="busy||!!document.purge_requested_at" @click="$emit('action','restore',document)">恢复文档</UiButton><UiButton v-if="!document.trashed_at" class="icon-button" :class="{'is-starred':document.favorite}" :aria-label="document.favorite?'取消收藏':'收藏文档'" :aria-pressed="document.favorite" :disabled="busy" @click="$emit('action','favorite',document)"><Star :size="17" :fill="document.favorite?'currentColor':'none'"/></UiButton><UiButton class="icon-button" aria-label="复制文档链接" @click="copyLink"><Link2 :size="17"/></UiButton><UiButton v-if="body.headings.length" class="icon-button document-toc-toggle" aria-label="查看正文目录" :aria-expanded="toc" @click="toc=!toc"><List :size="18"/></UiButton></div><DocumentMenu :document="document" :busy="busy" @action="$emit('action',$event,document)"/></div>
      <div v-if="document.labels?.length" class="document-tags"><UiButton v-for="tag in document.labels" :key="tag" @click="$emit('label',tag)">{{tag}}</UiButton></div>
    </div>
    <p v-if="document.trashed_at" class="document-reading-notice">此文档在回收站中。{{document.purge_requested_at?'已确认彻底删除，等待清理完成。':'恢复后即可继续编辑。子页面不会随上级页面一同删除。'}}</p>
    <p v-if="document.article_notice" class="document-reading-notice" role="status">{{document.article_notice}}</p>
    <p v-if="historical" class="document-reading-notice">正在阅读历史版本。<UiButton class="text-button" @click="$emit('open',document.id)">返回当前文档</UiButton></p>
    <div class="document-reading-layout">
      <div ref="content" class="document-reading-content">
        <p v-if="article?.source_url" class="article-source">来源：<a :href="publicLink(article.source_url)" target="_blank" rel="noopener noreferrer">{{article.source_url}}</a></p>
        <article v-if="article&&body.html" class="rich-content document-prose" :class="{'assistant-markdown':article.format==='markdown'}" v-html="body.html"/>
        <article v-else-if="article" class="document-prose details-text">{{article.body}}</article>
        <template v-else><div v-if="!chunks.length" class="document-reader-empty"><FileText :size="36"/><h3>文档原件已保存</h3><p>{{document.error_code?'正文解析尚未完成，可以下载原件阅读，或重试处理。':'正文正在准备中；你也可以先下载原件阅读。'}}</p><UiButton v-if="['failed','quarantined'].includes(document.status)&&!document.trashed_at" @click="$emit('action','retry',document)">重试处理</UiButton></div><section v-for="chunk in chunks" :key="chunk.chunk_id" class="document-reading-chunk"><small>{{locationText(chunk.location)}}</small><p>{{chunk.text}}</p></section><UiButton v-if="cursor!==null" :disabled="busy" @click="$emit('more')">继续阅读</UiButton></template>
        <div v-if="!document.trashed_at" class="document-file-actions"><a class="button-link" :href="'/api/v1/documents/'+document.id+'/original'+(document.original_revision?'?revision='+document.original_revision:'?current=true')"><Download :size="15"/>下载原件</a><UiButton :disabled="busy" @click="$emit('action','replace',document)"><Upload :size="15"/>更新原件</UiButton><UiButton :disabled="busy" @click="$emit('action','todo',document)"><CheckCheck :size="15"/>添加阅读待办</UiButton></div>
        <section v-if="!document.trashed_at&&childrenTotal" class="document-child-pages"><h2>子页面 <span>{{childrenTotal}}</span></h2><UiButton v-for="child in children" :key="child.id" @click="$emit('open',child.id)"><FileText :size="16"/><span>{{child.title}}</span><ChevronRight :size="15"/></UiButton><p v-if="childrenTotal>children.length" class="muted">其余子页面可在左侧页面树中展开查看。</p></section>
        <RelatedItems v-if="!document.trashed_at" :key="document.id+':'+relatedVersion" kind="document" :id="document.id"/>
      </div>
      <aside v-if="body.headings.length" class="document-outline" :class="{'is-open':toc}"><h2>本页目录</h2><nav aria-label="正文目录"><a v-for="heading in body.headings" :key="heading.id" :href="'#'+heading.id" :class="{'outline-sub':heading.level>2}" @click.prevent="scrollTo(heading.id)">{{heading.title}}</a></nav></aside>
    </div>
  </section>
</template>
