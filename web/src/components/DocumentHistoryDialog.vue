<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowLeftRight, Download, History, RotateCcw, X } from '@lucide/vue'
import { command, dateText, query } from '../api'
import { documentBody, type DocumentItem } from '../documentWorkspace'
const props=defineProps<{document:DocumentItem}>()
const emit=defineEmits<{close:[];restored:[]}>()
const rows=ref<any[]>([]),total=ref(0),loading=ref(false),pending=ref(false),error=ref(''),before=ref(''),after=ref('current'),currentId=ref('current')
const difference=ref<any>(null),previews=ref<any[]>([]),tab=ref('diff'),confirm=ref(false),restoring=ref(false)
let generation=0
const kinds = computed<Record<string,string>>(() => ({created:tr('创建'),edit:tr('编辑'),upload:tr('上传'),baseline:tr('原件快照'),restore:tr('恢复'),legacy:tr('历史原件')}))
const options=computed(()=>[{value:'current',label:tr('当前版本')},...rows.value.map(row=>({value:row.id,label:`${dateText(row.created_at)} · ${kinds.value[row.kind]||tr('版本')}${row.current?tr(' · 当前'):''}`}))])
const canRestore=computed(()=>!!difference.value&&!pending.value&&before.value!=='current'&&before.value!==currentId.value)
const changedText=computed(()=>difference.value?.blocks.some((block:any)=>block.kind!=='equal'))
const previewBodies=computed(()=>previews.value.map((item,index)=>item.article?documentBody(item.article.body,item.article.format,`history-${index}`):null))
function download(id:string){return `/api/v1/documents/${encodeURIComponent(props.document.id)}/original?source_version=${encodeURIComponent(id)}`}
async function load(){
  if(loading.value)return;loading.value=true;error.value=''
  try{const data=await query('kb_list_source_versions',{document_id:props.document.id,offset:rows.value.length,limit:30});rows.value.push(...data.items);total.value=data.total;currentId.value=data.current_id;if(!before.value)before.value=data.items.find((row:any)=>!row.current)?.id||'current'}catch(e:any){error.value=e.message}finally{loading.value=false}
}
async function compare(){
  if(!before.value)return
  const token=++generation;pending.value=true;error.value='';difference.value=null;previews.value=[];confirm.value=false
  try{
    const data=await query('kb_compare_source_versions',{document_id:props.document.id,before:before.value,after:after.value})
    if(token!==generation)return;difference.value=data
    if(tab.value==='preview')await preview(token)
  }catch(e:any){if(token===generation)error.value=e.message}finally{if(token===generation)pending.value=false}
}
async function preview(token=generation){
  const data=await Promise.all([before.value,after.value].map(version_id=>query('kb_read_source_version',{document_id:props.document.id,version_id})))
  if(token===generation)previews.value=data
}
async function changeTab(value:string){tab.value=value;if(value==='preview'&&!previews.value.length&&difference.value){pending.value=true;try{await preview()}catch(e:any){error.value=e.message}finally{pending.value=false}}}
async function restore(){
  if(!canRestore.value||restoring.value)return
  restoring.value=true;error.value=''
  try{await command('kb_restore_source_version',{document_id:props.document.id,version_id:before.value,expected_hash:difference.value.document.content_hash,expected_version:difference.value.document.lifecycle_version,confirmed:true});confirm.value=false;emit('restored')}
  catch(e:any){error.value=e.message;if(e.code==='version_conflict'){confirm.value=false;difference.value=null}}
  finally{restoring.value=false}
}
watch([before,after],compare)
onMounted(load)
</script>
<template><div class="modal-backdrop" @click.self="!restoring&&emit('close')"><UiDialog as="section" class="document-history-dialog document-history-expanded" :aria-label="tr('文档历史版本')"><div class="modal-head"><h2><History :size="19"/>{{ tr('版本历史') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭历史版本')" :disabled="restoring" @click="emit('close')"><X :size="20"/></UiButton></div><div class="modal-body document-history-body"><p class="muted">{{ tr('{0} · 发布后立即保留原件版本。恢复会生成一个新的当前版本，原有历史继续保留。', document.title) }}</p><div class="document-version-selectors"><UiField><template #label>{{ tr('原版本 · 恢复目标') }}</template><UiSelect v-model="before" :aria-label="tr('原版本')" :options="options" :disabled="restoring||loading"/></UiField><ArrowLeftRight :size="18"/><UiField><template #label>{{ tr('对比版本') }}</template><UiSelect v-model="after" :aria-label="tr('对比版本')" :options="options" :disabled="restoring||loading"/></UiField></div><UiButton v-if="rows.length<total||(!rows.length&&error)" :disabled="loading" @click="load">{{loading?tr('正在读取…'):tr('加载更早版本')}}</UiButton><div class="document-version-toolbar"><div class="document-view-switch" :aria-label="tr('版本查看方式')"><UiButton :class="{'is-active':tab==='diff'}" :aria-pressed="tab==='diff'" @click="changeTab('diff')">{{ tr('内容差异') }}</UiButton><UiButton :class="{'is-active':tab==='preview'}" :aria-pressed="tab==='preview'" @click="changeTab('preview')">{{ tr('原文预览') }}</UiButton></div><a v-if="before" class="document-version-download" :href="download(before)"><Download :size="15"/>{{ tr('下载原版本') }}</a></div><p v-if="pending||loading" role="status" class="muted">{{ tr('正在读取版本…') }}</p><p v-if="error" class="inline-error" role="alert">{{error}} <UiButton class="text-button" :disabled="pending||restoring" @click="compare">{{ tr('重新对比') }}</UiButton></p>
<template v-if="difference"><p v-if="!difference.before.title_known||!difference.after.title_known" class="muted">{{ tr('旧版本未单独记录标题；正文按历史原件展示。旧文本版本恢复时保留当前标题。') }}</p><div v-if="tab==='diff'" class="document-version-difference"><div v-for="item in difference.metadata" :key="item.field" class="document-version-metadata"><strong>{{({title:tr('标题'),source_url:tr('来源链接'),format:tr('文档格式')} as Record<string,string>)[item.field]}}</strong><span class="diff-removed">{{item.before||tr('（空）')}}</span><span class="diff-added">{{item.after||tr('（空）')}}</span></div><p v-if="difference.images_changed" class="notice warning">{{ tr('图片或图片属性有变化：原版本 {0} 张，对比版本 {1} 张。请在原文预览中核对。', difference.image_count_before, difference.image_count_after) }}</p><p v-if="difference.truncated" class="notice warning">{{ tr('内容较长，此处仅比较前 100,000 字符、最多 2,000 行。恢复会使用完整原件；请预览或下载核对全文。') }}</p><p v-if="!difference.supported" class="empty">{{ tr('此文件格式暂不支持文字差异，可下载原件核对后恢复。') }}</p><p v-else-if="!changedText" class="document-diff-empty">{{difference.content_changed?tr('文字内容一致，原件可能有图片、样式或排版变化，请预览核对。'):tr('正文原件一致。')}}</p><div v-if="difference.supported&&changedText" class="document-diff-grid"><div class="document-diff-label">{{ tr('原版本') }}</div><div class="document-diff-label">{{ tr('对比版本') }}</div><template v-for="(block,index) in difference.blocks" :key="index"><pre :class="block.kind==='equal'?'diff-equal':'diff-removed'"><span class="sr-only">{{block.kind==='equal'?tr('相同'):tr('原有内容')}}</span>{{block.before.join('\n')||' '}}</pre><pre :class="block.kind==='equal'?'diff-equal':'diff-added'"><span class="sr-only">{{block.kind==='equal'?tr('相同'):tr('新内容')}}</span>{{block.after.join('\n')||' '}}</pre></template></div></div>
<div v-else class="document-version-previews"><section v-for="(item,index) in previews" :key="index"><header><strong>{{index===0?tr('原版本'):tr('对比版本')}}</strong><small>{{dateText(item.created_at)}}</small><a :href="download(index===0?before:after)">{{ tr('下载原件') }}</a></header><div v-if="item.article" class="document-reading-body"><h2>{{item.article.title}}</h2><p v-if="item.article.source_url" class="muted">{{ tr('来源：{0}', item.article.source_url) }}</p><div v-if="previewBodies[index]?.html" class="rich-preview" v-html="previewBodies[index]?.html"/><pre v-else>{{item.article.body}}</pre></div><p v-else class="empty">{{ tr('请下载原件查看此文件。') }}</p></section></div></template></div><div class="modal-foot"><small class="muted">{{ tr('空间位置、标签、收藏与检索开关保持不变。') }}</small><UiButton :disabled="restoring" @click="emit('close')">{{ tr('关闭') }}</UiButton><UiButton class="primary" :disabled="!canRestore||restoring" @click="confirm=true"><RotateCcw :size="15"/>{{ tr('恢复原版本') }}</UiButton></div></UiDialog><div v-if="confirm" class="modal-backdrop" @click.self="!restoring&&(confirm=false)"><UiDialog as="section" :aria-label="tr('确认恢复历史版本')"><div class="modal-head"><h2>{{ tr('恢复所选版本？') }}</h2></div><div class="modal-body"><p>{{ tr('将 {0} 的原件发布为新的当前版本。当前版本也会保留在历史中，未发布的草稿不被覆盖。', dateText(difference.before.created_at)) }}</p><p>{{ tr('正文、图片和已记录的标题会恢复；开启检索的文档将重新建立索引。') }}</p><p v-if="error" class="inline-error" role="alert">{{error}}</p></div><div class="modal-foot"><UiButton :disabled="restoring" @click="confirm=false">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="restoring" @click="restore">{{restoring?tr('正在恢复…'):tr('确认恢复')}}</UiButton></div></UiDialog></div></div></template>
