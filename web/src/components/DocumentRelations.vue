<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { ArrowDownLeft, ArrowUpRight, Link2Off, RefreshCw } from '@lucide/vue'
import { previewQuery } from '../api'
import { tr } from '../i18n.ts'
import { pageLink } from '../documentBlocks'

const props=defineProps<{id:string}>()
const rows=ref<any[]>([]), incoming=ref<any[]>([]), next=ref<number|null>(null), previous=ref<number|null>(null)
const error=ref(''), busy=ref(false)
let live=true
async function load(direction?:'incoming'|'outgoing') {
  if(busy.value)return
  busy.value=true;error.value=''
  if(!direction){rows.value=[];incoming.value=[];next.value=null;previous.value=null}
  try {
    const requests=(direction?[direction]:['outgoing','incoming']).map(async side=>{
      const inbound=side==='incoming', offset=inbound?previous:next
      const data=await previewQuery('kb_document_links',{direction:side,document_id:props.id,offset:offset.value||0,limit:12})
      if(!live)return
      ;(inbound?incoming:rows).value.push(...data.items)
      offset.value=data.next_offset
    })
    // A failing side must not re-enable refresh while its sibling is still
    // writing the previous page into the list.
    const results=await Promise.allSettled(requests)
    const failure=results.find(result=>result.status==='rejected')
    if(live && failure)error.value=failure.reason.message
  }finally{busy.value=false}
}
onMounted(()=>void load())
onUnmounted(()=>{live=false})
</script>

<template>
  <section class="document-relations" :aria-label="tr('双向链接')">
    <div class="block-row">
      <h2>{{tr('双向链接')}}</h2>
      <UiButton class="icon-button" :disabled="busy" :aria-label="tr('刷新双向链接')" @click="load()"><RefreshCw :size="14"/></UiButton>
    </div>
    <p v-if="error" class="inline-error" role="alert">{{error}}</p>
    <p v-if="!rows.length&&!incoming.length&&!error&&!busy" class="footnote">{{tr('在编辑器输入 [[ 即可链接其他页面或段落。')}}</p>
    <div v-if="rows.length||incoming.length" class="relation-columns">
      <section v-for="(side,i) in [rows,incoming]" :key="i">
        <h3><ArrowDownLeft v-if="i" :size="15"/><ArrowUpRight v-else :size="15"/>{{i?tr('链接到这里'):tr('本页引用')}}</h3>
        <template v-for="(item,index) in side" :key="index">
          <a v-if="item.status==='ok'" class="relation-peer" :class="{'is-live':item.embedded&&!i}" :href="pageLink(item.document_id,item.block_id)">
            <small v-if="item.embedded&&!i">{{tr('同步引用')}}</small>
            <small v-if="item.merged_from">{{tr('原段落已合并，显示合并后的内容。')}}</small>
            <strong>{{item.title}}</strong>
            <span v-if="item.excerpt">{{item.excerpt}}</span>
          </a>
          <p v-else class="relation-missing"><Link2Off :size="14"/>{{item.title}}
            {{item.status==='missing_block'?tr('原段落已移除'):item.status==='offline'?tr('原件暂不可用'):tr('链接已失效或无权访问')}}
          </p>
        </template>
        <span v-if="!side.length" class="muted">—</span>
        <UiButton v-if="(i?previous:next)!==null" :disabled="busy" @click="load(i?'incoming':'outgoing')">{{tr('加载更多')}}</UiButton>
      </section>
    </div>
  </section>
</template>
