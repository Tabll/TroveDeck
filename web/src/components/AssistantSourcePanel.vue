<script setup lang="ts">
import { tr } from '../i18n.ts'
import { ref, watch } from 'vue'
import { ArrowUpRight, BookOpen, X } from '@lucide/vue'
import { api, dateText } from '../api'
import { sourceLocation } from '../assistantResults'
const props=defineProps<{sourceId:string}>()
defineEmits<{close:[]}>()
const source=ref<any>(null),error=ref(''),loading=ref(false)
watch(()=>props.sourceId,async(id,_,cleanup)=>{let stale=false;cleanup(()=>{stale=true});source.value=null;error.value='';loading.value=true;try{const data=await api('assistant/sources/'+id);if(!stale)source.value=data}catch(e:any){if(!stale)error.value=e.message}finally{if(!stale)loading.value=false}},{immediate:true})
</script>
<template>
 <div class="modal-backdrop" @click.self="$emit('close')"><UiDialog class="modal assistant-source-dialog" :aria-label="tr('引用来源')"><div class="modal-head"><h2><BookOpen :size="18"/> {{ tr('引用来源') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭引用来源')" @click="$emit('close')"><X :size="20"/></UiButton></div><div class="modal-body">
  <p v-if="loading" class="empty" role="status">{{ tr('正在核对原文…') }}</p><p v-else-if="error" class="inline-error" role="alert">{{ tr('{0}。已保存的回答不会因此自动更新。', error) }}</p>
  <template v-else-if="source"><h3>{{source.title}}</h3><p class="footnote">{{sourceLocation(source.location)}} · {{dateText(source.recorded_at)}}</p><p v-if="source.historical" class="assistant-source-historical">{{ tr('这是回答时读取的历史版本，当前文档已有更新。') }}</p><div v-for="(part,index) in source.context" :key="index" class="assistant-source-excerpt" :class="{'is-selected':part.selected}"><small>{{part.selected?tr('引用片段'):tr('相邻片段')}} · {{sourceLocation(part.location)}}</small><p>{{part.text}}</p></div><p v-if="source.kind==='web'" class="footnote">{{ tr('网页取得于 {0}。{1}{2}尚未保存为知识库文档。', dateText(source.recorded_at), source.web_kind==='search'?tr('这里是搜索服务提供的摘要，不是网页全文。'):tr('这里是当时取得的正文片段，网页后续可能变化。'), source.truncated?tr('内容超过本次读取上限，已截断。'):'') }}</p><details class="footnote"><summary>{{source.kind==='web'?tr('快照校验'):tr('版本记录')}}</summary><p>{{source.kind==='web'?tr('片段'):tr('原件')}} SHA-256：{{source.content_hash||tr('旧版未记录')}}</p><p v-if="source.revision">{{ tr('解析版本：{0}', source.revision) }}</p><p>{{ tr('引用证明助手取得过该片段，仍需核对回答的解释与资料本身。') }}</p></details></template>
 </div><div v-if="source" class="modal-foot"><a v-if="source.kind==='web'" class="ui-button" :href="source.url" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">{{ tr('访问原网页') }}<ArrowUpRight :size="16"/></a><a v-else class="ui-button" :href="'/app/knowledge?id='+source.document_id+(source.revision?'&revision='+encodeURIComponent(source.revision):'')" target="_blank" rel="noopener">{{source.revision?tr('在文档中打开此版本'):tr('打开当前文档')}}<ArrowUpRight :size="16"/></a><UiButton @click="$emit('close')">{{ tr('关闭') }}</UiButton></div></UiDialog></div>
</template>
