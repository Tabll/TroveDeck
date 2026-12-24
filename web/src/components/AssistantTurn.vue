<script setup lang="ts">
import { tr, serviceText, toolLabel } from '../i18n.ts'
import { computed, onUnmounted, ref, watch } from 'vue'
import { ArrowUpRight, Brain, BookmarkPlus, Check, CircleAlert, Copy, FileText, ListChecks, X } from '@lucide/vue'
import { dateText, ui } from '../api'
import { activeStates, stateLabel, tokenText, turnTokenUsage } from '../assistant'
import { describeActivity } from '../assistantActivity'
import type { Layout, Mark } from '../assistantAppearance'
import { artifactState, scopeLabel } from '../assistantResults'
import AssistantMarkdown from './AssistantMarkdown.vue'
import AssistantTool from './AssistantTool.vue'
import AssistantTrace from './AssistantTrace.vue'

const props = defineProps<{ run: any; usage: any[]; busy: boolean; layout: Layout; mark: Mark; disconnected?: boolean }>()
const emit=defineEmits<{decide:[block:any,allow:boolean];saveMemory:[seed:any];memory:[];usedMemories:[run:any];source:[id:string];artifact:[id:string]}>()
const working=computed(()=>activeStates.includes(props.run.state))
const presentation=computed(()=>describeActivity(props.run))
const tokenUsage=computed(()=>turnTokenUsage(props.usage))
const usageText=computed(()=>tokenUsage.value.total==null?tr('Token 未提供'):`${tokenText(tokenUsage.value.total)} Token${tokenUsage.value.incomplete?tr(' · 未完整'):''}`)

const image = ref<any>(null)
const copied = ref('')
let resetCopy: ReturnType<typeof setTimeout> | undefined
const choice = ref<boolean>()
const expanded = computed({
  get: () => choice.value ?? ((presentation.value.live && props.layout !== 'quiet') || presentation.value.failures > 0),
  set: value => { choice.value = value },
})
const receipts = computed(() => props.run.blocks.filter((block: any) => block.kind === 'tool' &&
  block.preview?.approval && ['approved', 'executing', 'completed', 'denied', 'expired', 'failed', 'canceled'].includes(block.state)))
const status = computed(() => props.disconnected ? tr('连接中断') : presentation.value.summary)
watch(() => props.run.id, () => { choice.value = undefined })
async function copy(value: string, kind: string) {
  try {
    await navigator.clipboard.writeText(value)
    copied.value = kind
    clearTimeout(resetCopy)
    resetCopy = setTimeout(() => { copied.value = '' }, 1700)
  } catch { ui.error = tr('复制未完成，请手动选择文字复制。') }
}
onUnmounted(() => clearTimeout(resetCopy))
</script>
<template>
 <article class="assistant-turn" :data-run-id="run.id">
  <div class="assistant-user-block">
   <div v-if="run.images?.length" class="assistant-sent-images"><button v-for="item in run.images" :key="item.id" type="button" :aria-label="tr('查看图片 ')+item.name" @click="image=item"><img :src="item.url" :alt="item.name" loading="lazy"/></button></div>
   <div v-if="run.prompt" class="assistant-user-message">{{run.prompt}}</div>
   <div class="assistant-message-meta"><span v-if="run.source_scope?.mode&&run.source_scope.mode!=='all'">{{scopeLabel(run.source_scope)}}</span><time>{{dateText(run.created_at)}}</time><button v-if="run.prompt" type="button" class="assistant-quiet-button" :aria-label="tr('复制我的消息')" @click="copy(run.prompt,'user')"><Check v-if="copied==='user'" :size="15"/><Copy v-else :size="15"/></button><button v-if="run.prompt&&!working" type="button" class="assistant-quiet-button" :aria-label="tr('将我的消息保存为记忆')" @click="emit('saveMemory',{content:run.prompt,source_run_id:run.id})"><BookmarkPlus :size="15"/></button></div>
  </div>
  <div class="assistant-answer">

   <AssistantTrace v-model:expanded="expanded" :layout="layout" :mark="mark" :summary="status"
     :rows="presentation.rows" :running="presentation.live && !disconnected"
     :warn="presentation.pending || presentation.unknown || !!presentation.failures || disconnected" @inspect="choice = true">
     <template #default="{ index }">
       <AssistantTool v-if="presentation.activity[index].kind === 'tool'" :block="presentation.activity[index]" disabled/>
       <pre v-else-if="presentation.activity[index].kind === 'tool_stream'">{{ presentation.activity[index].text }}</pre>
       <AssistantMarkdown v-else :text="presentation.activity[index].text ?? ''" :sources="run.sources" @source="emit('source', $event)"/>
     </template>
   </AssistantTrace>
   <div class="assistant-answer-body">
    <span v-if="working" class="screen-reader" role="status">{{ status }}</span>
    <div v-for="receipt in receipts" :key="receipt.id" class="assistant-receipt" :class="receipt.state" role="status">
      <Check v-if="receipt.state === 'completed'" :size="16"/>
      <CircleAlert v-else-if="receipt.state === 'failed'" :size="16"/>
      <span>{{ toolLabel(receipt.preview.label, receipt.name) }} · {{ stateLabel[receipt.state] }}</span>
    </div>
    <AssistantTool v-for="block in presentation.attention" :key="block.key" :block="block"
      :disabled="busy || disconnected || run.state !== 'awaiting_approval'" @decide="(b, a) => emit('decide', b, a)"/>
    <AssistantMarkdown v-for="block in presentation.final" :key="block.key" :text="block.text ?? ''"
      :class="{ 'is-writing': presentation.live && !disconnected }" :sources="run.sources" @source="emit('source', $event)"/>
    <p v-if="run.notice" class="footnote">{{ serviceText(run.notice) }}</p>
    <p v-if="run.error" class="inline-error" role="alert">{{ serviceText(run.error) }}</p>
   <div v-if="run.memory_candidate||run.context_info?.candidate_id" class="memory-hint"><Brain :size="16"/>{{ tr('有一条记忆建议等待确认') }}<UiButton @click="emit('memory')">{{ tr('查看并决定') }}</UiButton></div>

    <div v-if="run.artifacts?.length" class="assistant-turn-artifacts">
      <button v-for="item in run.artifacts" :key="item.id" type="button" class="assistant-artifact-card" @click="emit('artifact', item.id)">
        <ListChecks v-if="item.kind === 'todos'" :size="20"/><FileText v-else :size="20"/>
        <span><strong>{{ item.title }}</strong><small>{{ tr('{0} · 查看成果', artifactState[item.state] || item.state) }}</small></span>
        <ArrowUpRight :size="16"/>
      </button>
    </div>
   <div v-if="!working" class="assistant-answer-footer">
    <span>{{run.model?.name}} · {{stateLabel[run.state]}}</span>
    <div class="assistant-answer-actions">
     <button v-if="presentation.final.length" type="button" class="assistant-quiet-button" :aria-label="tr('复制助手回复')" @click="copy(presentation.final.map((b:any)=>b.text).join('\n\n'),'answer')"><Check v-if="copied==='answer'" :size="15"/><Copy v-else :size="15"/></button>
     <button v-if="run.context_info?.memories?.length" type="button" class="assistant-quiet-button" :aria-label="tr('查看本次使用的记忆')" @click="emit('usedMemories',run)"><Brain :size="15"/><span>{{run.context_info.memories.length}}</span></button>
     <span v-if="usage.length" class="assistant-token-total"><span class="screen-reader">{{ tr('本次问答用量：') }}</span>{{usageText}}</span>
    </div>
   </div>
  </div>
  </div>
 </article>
 <div v-if="image" class="modal-backdrop" @click.self="image=null"><UiDialog class="modal assistant-image-viewer" :aria-label="tr('对话图片预览')"><div class="modal-head"><h2>{{image.name}}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭图片预览')" @click="image=null"><X :size="20"/></UiButton></div><div class="modal-body"><img :src="image.url" :alt="image.name"/></div></UiDialog></div>
</template>
