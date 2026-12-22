<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Brain, BookmarkPlus, Check, ChevronDown, Copy, LoaderCircle, Sparkles, Wrench, X } from '@lucide/vue'
import { dateText, ui } from '../api'
import { activeStates, runDuration, stateLabel, tokenText, turnPresentation, turnTokenUsage } from '../assistant'
import { scopeLabel } from '../assistantResults'
import AssistantMarkdown from './AssistantMarkdown.vue'
import AssistantTool from './AssistantTool.vue'
const props=defineProps<{run:any;usage:any[];busy:boolean}>()
const emit=defineEmits<{decide:[block:any,allow:boolean];saveMemory:[seed:any];memory:[];usedMemories:[run:any];source:[id:string];artifact:[id:string]}>()
const working=computed(()=>activeStates.includes(props.run.state))
const presentation=computed(()=>turnPresentation(props.run))
const tokenUsage=computed(()=>turnTokenUsage(props.usage))
const usageText=computed(()=>tokenUsage.value.total==null?'Token 未提供':`${tokenText(tokenUsage.value.total)} Token${tokenUsage.value.incomplete?' · 未完整':''}`)
const expanded=ref(working.value),image=ref<any>(null),copied=ref('')
const summary=computed(()=>{
 if(working.value)return stateLabel[props.run.state]
 const tools=props.run.blocks.filter((b:any)=>b.kind==='tool').length
 return [runDuration(props.run)&&`用时 ${runDuration(props.run)}`,tools&&`${tools} 次工具调用`].filter(Boolean).join(' · ')||'执行记录'
})
watch(working,value=>{expanded.value=value})
async function copy(value:string,kind:string){try{await navigator.clipboard.writeText(value);copied.value=kind}catch{ui.error='复制未完成，请手动选择文字复制。'}}
</script>
<template>
 <article class="assistant-turn">
  <div class="assistant-user-block">
   <div v-if="run.images?.length" class="assistant-sent-images"><button v-for="item in run.images" :key="item.id" type="button" :aria-label="'查看图片 '+item.name" @click="image=item"><img :src="item.url" :alt="item.name" loading="lazy"/></button></div>
   <div v-if="run.prompt" class="assistant-user-message">{{run.prompt}}</div>
   <div class="assistant-message-meta"><span v-if="run.source_scope?.mode&&run.source_scope.mode!=='all'">{{scopeLabel(run.source_scope)}}</span><time>{{dateText(run.created_at)}}</time><button v-if="run.prompt" type="button" class="assistant-quiet-button" aria-label="复制我的消息" @click="copy(run.prompt,'user')"><Check v-if="copied==='user'" :size="15"/><Copy v-else :size="15"/></button><button v-if="run.prompt&&!working" type="button" class="assistant-quiet-button" aria-label="将我的消息保存为记忆" @click="emit('saveMemory',{content:run.prompt,source_run_id:run.id})"><BookmarkPlus :size="15"/></button></div>
  </div>
  <div class="assistant-answer">
   <div v-if="presentation.activity.length" class="assistant-activity">
    <button type="button" class="assistant-activity-toggle" :aria-expanded="expanded" @click="expanded=!expanded"><LoaderCircle v-if="working" :size="16" class="spinning"/><span>{{summary}}</span><ChevronDown :size="15" :class="{'is-open':expanded}"/></button>
    <div v-if="expanded" class="assistant-activity-content">
     <template v-for="block in presentation.activity" :key="block.key">
      <AssistantMarkdown v-if="block.kind==='text'" :text="block.text" :sources="run.sources" @source="emit('source',$event)"/>
      <details v-else-if="block.kind==='reasoning'" class="assistant-reasoning" :open="working"><summary><Sparkles :size="16"/>思考摘要<ChevronDown class="assistant-detail-chevron" :size="14"/></summary><AssistantMarkdown :text="block.text" :sources="run.sources" @source="emit('source',$event)"/></details>
      <details v-else-if="block.kind==='tool_stream'" class="assistant-tool-detail" :open="working"><summary><Wrench :size="16"/>正在准备工具 <span>{{block.name}}</span><ChevronDown class="assistant-detail-chevron" :size="14"/></summary><pre>{{block.text}}</pre></details>
      <details v-else-if="block.kind==='tool'" class="assistant-tool-detail"><summary><Wrench :size="16"/><span>{{block.preview.label}}</span><small>{{stateLabel[block.state]||block.state}}</small><ChevronDown class="assistant-detail-chevron" :size="14"/></summary><AssistantTool :block="block" :disabled="busy" @decide="(b,a)=>emit('decide',b,a)"/></details>
     </template>
    </div>
   </div>
   <AssistantTool v-for="block in presentation.attention" :key="block.key" :block="block" :disabled="busy" @decide="(b,a)=>emit('decide',b,a)"/>
   <AssistantMarkdown v-for="block in presentation.final" :key="block.key" :text="block.text" :sources="run.sources" @source="emit('source',$event)"/>
   <p v-if="run.notice" class="footnote">{{run.notice}}</p>
   <p v-if="run.error" class="inline-error" role="alert">{{run.error}}</p>
   <div v-if="['queued','running'].includes(run.state)" class="assistant-working" role="status"><span/>{{run.context_info?.state==='compacting'?'正在整理上下文…':run.state==='queued'?'正在准备…':'正在回复…'}}</div>
   <div v-if="run.memory_candidate||run.context_info?.candidate_id" class="memory-hint"><Brain :size="16"/>有一条记忆建议等待确认<UiButton @click="emit('memory')">查看并决定</UiButton></div>
   <div v-if="run.artifacts?.length" class="assistant-turn-artifacts"><button v-for="item in run.artifacts" :key="item.id" type="button" class="assistant-artifact-card" @click="emit('artifact',item.id)"><BookmarkPlus :size="18"/><span><strong>{{item.title}}</strong><small>{{item.state==='proposed'?'成果已准备 · 点击审阅':item.state==='adopted'?'已保存 · 查看结果':'查看成果状态'}}</small></span></button></div>
   <div v-if="!working" class="assistant-answer-footer">
    <span>{{run.model.name}} · {{stateLabel[run.state]}}</span>
    <div class="assistant-answer-actions">
     <button v-if="presentation.final.length" type="button" class="assistant-quiet-button" aria-label="复制助手回复" @click="copy(presentation.final.map((b:any)=>b.text).join('\n\n'),'answer')"><Check v-if="copied==='answer'" :size="15"/><Copy v-else :size="15"/></button>
     <button v-if="run.context_info?.memories?.length" type="button" class="assistant-quiet-button" aria-label="查看本次使用的记忆" @click="emit('usedMemories',run)"><Brain :size="15"/><span>{{run.context_info.memories.length}}</span></button>
     <span v-if="usage.length" class="assistant-token-total"><span class="screen-reader">本次问答用量：</span>{{usageText}}</span>
    </div>
   </div>
  </div>
 </article>
 <div v-if="image" class="modal-backdrop" @click.self="image=null"><UiDialog class="modal assistant-image-viewer" aria-label="对话图片预览"><div class="modal-head"><h2>{{image.name}}</h2><UiButton class="icon-button" aria-label="关闭图片预览" @click="image=null"><X :size="20"/></UiButton></div><div class="modal-body"><img :src="image.url" :alt="image.name"/></div></UiDialog></div>
</template>
