<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ArrowLeft, FileText, ListTree, Search, X } from '@lucide/vue'
import { previewQuery } from '../api'
import { tr } from '../i18n.ts'
import { pageLink, type InternalLink, type PageBlock } from '../documentBlocks'
import type { DocumentItem } from '../documentWorkspace'

const props=defineProps<{libraryId:string}>()
const emit=defineEmits<{pick:[link:InternalLink];close:[]}>()
const page=ref<DocumentItem>(), term=ref(''), all=ref(false), embed=ref(false), error=ref(''), busy=ref(false)
const pages=ref<DocumentItem[]>([]), rows=ref<PageBlock[]>([]), total=ref(0)
const count=computed(()=>page.value?rows.value.length:pages.value.length)
let generation=0
async function load(more=false) {
  const current=++generation
  if(!more) {pages.value=[];rows.value=[];total.value=0}
  const next=count.value, target=page.value
  busy.value=true; error.value=''
  try {
    const data=target
      ? await previewQuery('kb_read_blocks',{document_id:target.id,offset:next,limit:30,query:term.value,expected_hash:target.content_hash,expected_version:target.lifecycle_version})
      : await previewQuery('kb_list_documents',{library_id:all.value?null:props.libraryId||null,query:term.value,limit:30,offset:next})
    if(current!==generation)return
    total.value=data.total
    if(target)rows.value.push(...data.items)
    else pages.value.push(...data.items)
  }catch(e:any){if(current===generation)error.value=e.message}
  finally{if(current===generation)busy.value=false}
}
function choose(value?:DocumentItem){page.value=value;term.value='';embed.value=false;void load()}
function insert(target:DocumentItem,block?:PageBlock) {
  const live=!!block&&embed.value
  const label=live?tr('引用段落'):block?tr('{0} · 段落 {1}',target.title,block.position+1):target.title
  emit('pick',{label,href:pageLink(target.id,block?.block_id,live)})
}
onMounted(()=>void load())
onUnmounted(()=>generation++)
</script>

<template>
  <Teleport to="body">
    <div class="modal-backdrop" @click.self="emit('close')">
      <UiDialog class="block-dialog" :show-error="false" :aria-label="tr('插入站内链接')">
        <div class="modal-head"><UiButton v-if="page" type="button" class="icon-button" :aria-label="tr('返回文档')" @click="choose()"><ArrowLeft :size="18"/></UiButton>
          <h2>{{page?.title||tr('插入站内链接')}}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭')" @click="emit('close')"><X :size="18"/></UiButton>
        </div>
        <div class="modal-body">
          <form class="block-query" @submit.prevent="load()">
            <UiInput v-model="term" type="search" :aria-label="page?tr('查找段落'):tr('查找页面')" :placeholder="page?tr('查找段落'):tr('按标题查找页面')" autofocus/>
            <UiButton type="submit" :disabled="busy"><Search :size="16"/>{{tr('查找')}}</UiButton>
          </form>
          <UiCheckbox v-if="!page" v-model="all" @change="load()">{{tr('跨空间查找')}}</UiCheckbox>
          <template v-else><UiCheckbox v-model="embed">{{tr('在阅读页同步显示原段落')}}</UiCheckbox>
            <small class="muted">{{tr('阅读时按当前权限获取，不复制原文。')}}</small></template>
          <p v-if="error" class="inline-error" role="alert">{{error}}</p>
          <div class="block-list">
            <div v-for="item in pages" :key="item.id" class="block-row">
              <UiButton class="block-select" type="button" @click="insert(item)"><FileText :size="17"/><span>{{item.title}}</span></UiButton>
              <UiButton v-if="/\.(html?|md|txt)$/i.test(item.source_path)" type="button" @click="choose(item)"><ListTree :size="15"/>{{tr('选段落')}}</UiButton>
            </div>
            <template v-if="page">
              <UiButton v-for="block in rows" :key="block.block_id" class="block-select block-row" type="button" @click="insert(page,block)">
                <small>{{block.position+1}}</small><span>{{block.text||block.kind}}</span>
              </UiButton>
            </template>
          </div>
          <p v-if="busy" class="muted" role="status">{{tr('正在读取…')}}</p>
          <p v-else-if="!count&&!error" class="empty">{{tr('没有匹配内容')}}</p>
          <UiButton v-else-if="count<total" @click="load(true)">{{tr('加载更多')}}</UiButton>
        </div>
      </UiDialog>
    </div>
  </Teleport>
</template>
