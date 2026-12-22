<script setup lang="ts">
import { Check, ShieldCheck, Wrench, X } from '@lucide/vue'
import { dateText } from '../api'
import { stateLabel } from '../assistant'
import AssistantChangePreview from './AssistantChangePreview.vue'
defineProps<{block:any; disabled?:boolean}>()
defineEmits<{decide:[block:any,allow:boolean]}>()
</script>
<template>
 <section class="assistant-tool" :class="{'needs-approval':block.state==='pending'}">
  <div class="assistant-tool-head"><ShieldCheck v-if="block.preview.approval" :size="18"/><Wrench v-else :size="18"/><strong>{{block.preview.label}}</strong><span class="badge">{{stateLabel[block.state] || block.state}}</span></div>
  <template v-if="block.state==='pending'"><p>{{block.preview.risk}}</p><ul v-if="block.preview.targets.length" class="assistant-targets"><li v-for="target in block.preview.targets" :key="target.id">{{target.title}} <small>{{target.id}}</small></li></ul><p class="footnote">仅允许这一次操作 · 有效期至 {{dateText(block.approval_expires_at)}}</p></template>
  <AssistantChangePreview v-if="block.preview.diff" :diff="block.preview.diff"/>
  <details :open="block.state==='pending'&&!block.preview.diff"><summary>调用参数</summary><pre>{{JSON.stringify(block.arguments,null,2)}}</pre></details>
  <details v-if="block.result"><summary>执行结果</summary><pre>{{JSON.stringify(block.result,null,2)}}</pre></details>
  <p v-if="block.progress" class="footnote">{{block.progress.message || '工具正在处理'}} · {{block.progress.progress}}{{block.progress.total ? ' / '+block.progress.total : ''}}</p>
  <div v-if="block.state==='pending'" class="assistant-approval-actions"><UiButton :disabled="disabled" @click="$emit('decide',block,false)"><X :size="16"/>拒绝</UiButton><UiButton class="primary" :disabled="disabled" @click="$emit('decide',block,true)"><Check :size="16"/>{{block.name.includes('purge')?'允许彻底删除':'允许此操作'}}</UiButton></div>
  <p v-if="block.state==='unknown'" class="inline-error">操作可能已经生效。请到对应服务核对结果，不要直接重复执行。</p>
 </section>
</template>
