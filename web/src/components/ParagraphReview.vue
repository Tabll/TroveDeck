<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, FilePenLine } from '@lucide/vue'
import { assistantMutation } from '../api'
import { tr } from '../i18n.ts'
import { paragraphDecision, type ParagraphSuggestion, type DraftTarget } from '../documentBlocks'
import '../documentBlocks.css'

const props=defineProps<{artifact:any}>()
const emit=defineEmits<{changed:[draft?:DraftTarget];busy:[value:boolean]}>()
const changes=computed<ParagraphSuggestion[]>(()=>props.artifact.payload.changes)
const selected=ref<number[]>([]), error=ref(''), busy=ref(false), rejecting=ref(false)
const expired=computed(()=>Date.parse(props.artifact.expires_at)<=Date.now())
function toggle(index:number) {
  selected.value=selected.value.includes(index)?selected.value.filter(i=>i!==index):[...selected.value,index]
}
async function save(reject=false) {
  if(busy.value)return
  busy.value=true; emit('busy',true);error.value=''
  try {
    const result=await assistantMutation('artifacts/'+props.artifact.id+'/decision',paragraphDecision(props.artifact,selected.value,reject))
    const r=result.receipt
    emit('changed',r.draft_id?{id:r.draft_id,library_id:r.library_id,document_id:r.document_id}:undefined)
  }catch(e:any){error.value=e.message}
  finally{busy.value=false;emit('busy',false)}
}
</script>
<template>
  <section class="paragraph-review">
    <p class="footnote">{{artifact.payload.origin==='mcp'?tr('来自获准的 MCP 客户端'):tr('来自内置助手')}} · {{tr('只将勾选的修改另存为私人草稿，其他段落保持原样。')}}</p>
    <p v-if="expired||artifact.conflict||artifact.source_unavailable" role="alert" class="inline-error">{{artifact.conflict||tr('提案已过期或来源不可用，请重新生成。')}}</p>
    <article v-for="(item,index) in changes" :key="item.block_id" class="paragraph-change">
      <UiCheckbox :model-value="selected.includes(index)" :disabled="busy||rejecting||expired||!!artifact.conflict||artifact.source_unavailable" @update:model-value="toggle(index)">{{tr('采纳第 {0} 段修改',item.position+1)}}</UiCheckbox>
      <div class="paragraph-before"><small>{{tr('原文')}}</small><p>{{item.before}}</p></div>
      <div class="paragraph-after"><small>{{tr('建议')}}</small><p>{{item.replacement}}</p></div>
      <small v-if="item.reason" class="muted">{{item.reason}}</small>
    </article>
    <p v-if="error" class="inline-error" role="alert">{{error}}</p>
    <div class="inline-actions">
      <template v-if="!rejecting">
        <UiButton :disabled="busy" @click="rejecting=true">{{tr('拒绝提案')}}</UiButton>
        <UiButton class="primary" :disabled="busy||!selected.length||expired||!!artifact.conflict||artifact.source_unavailable" @click="save()"><FilePenLine :size="16"/>{{tr('采纳 {0} 项并另存草稿',selected.length)}}</UiButton>
      </template>
      <template v-else>
        <UiButton :disabled="busy" @click="rejecting=false">{{tr('取消')}}</UiButton>
        <UiButton class="danger" :disabled="busy" @click="save(true)"><Check :size="15"/>{{tr('确认拒绝整份提案')}}</UiButton>
      </template>
    </div>
  </section>
</template>
