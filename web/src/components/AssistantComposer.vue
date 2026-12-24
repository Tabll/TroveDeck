<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, ArrowUp, Check, ChevronDown, ChevronRight, CirclePlus, ImagePlus, LoaderCircle, Mic, RotateCcw, SlidersHorizontal, ShieldCheck, Square, X, Zap } from '@lucide/vue'
import { api, ui } from '../api'
import { effortLabels, moduleLabels, type AssistantImage } from '../assistant'
import UiPopover from './ui/UiPopover.vue'
import AssistantEffortSlider from './AssistantEffortSlider.vue'
import { marks, type Mark } from '../assistantAppearance'
import AssistantMark from './AssistantMark.vue'
import AssistantSpeech from './AssistantSpeech.vue'
const props = defineProps<{mark:Mark; models:any[]; mcp:any[]; busy:boolean; active:any; restricted?:boolean;webAvailable?:boolean;speech?:any;contextKey?:string}>()
const emit = defineEmits<{send:[]; stop:[]; motion:[]; review:[]}>()
const expanded = ref(false)
const prompt = defineModel<string>({required:true})
const modelId = defineModel<string>('modelId',{required:true})
const effort = defineModel<string>('effort',{required:true})
const modules = defineModel<Record<string,boolean>>('modules',{required:true})
const externals = defineModel<Record<string,boolean>>('externals',{required:true})
const images = defineModel<AssistantImage[]>('images',{required:true})
const selected = computed(()=>props.models.find(m=>m.id===modelId.value))
const efforts = computed<string[]>(()=>selected.value?.reasoning_options || ['default'])
const effortOptions = computed(()=>efforts.value.map(value=>({value,label:effortLabels[value]||value})))
const effortSlider = ref<InstanceType<typeof AssistantEffortSlider>>()
const scopeCount = computed(()=>(props.restricted?[modules.value.knowledge,modules.value.todos]:Object.values(modules.value)).filter(Boolean).length+(props.restricted?0:Object.values(externals.value).filter(Boolean).length))
const canSend = computed(()=>!props.busy && !props.active && !!selected.value && (!!prompt.value.trim() || images.value.length>0) && images.value.every(i=>i.status==='ready') && (!images.value.length || selected.value.supports_images))
const menu = ref<'model'|'effort'|'scope'|null>(null)
const modelButton = ref<HTMLButtonElement>(), scopeButton = ref<HTMLButtonElement>(), textarea = ref<HTMLTextAreaElement>(), picker = ref<HTMLInputElement>()
const speechOpen = ref(false)
watch(()=>props.contextKey,()=>{speechOpen.value=false})
function insertSpeech(text:string){if(props.busy||props.active)return;prompt.value+=(prompt.value?'\n':'')+text;nextTick(focus)}
const drag = ref(false), error = ref(''), imageEstimate=ref<number|null>(null), estimateError=ref('')
watch(()=>[modelId.value,...images.value.map(i=>i.id+':'+i.status)],async(_,__,onCleanup)=>{
 let stale=false;onCleanup(()=>{stale=true});imageEstimate.value=null;estimateError.value=''
 const ready=images.value.filter(i=>i.status==='ready');if(!ready.length||!selected.value?.supports_images)return
 try{const result=await api('assistant/image-estimate',{method:'POST',body:JSON.stringify({connection_id:modelId.value,image_ids:ready.map(i=>i.id)})});if(!stale)imageEstimate.value=result.image_tokens}catch(e:any){if(!stale)estimateError.value=e.message}
})
let disposed = false
function closeMenu(){menu.value=null}
function toggle(which:'model'|'scope'){menu.value=menu.value===which?null:which}
function chooseModel(id:string){modelId.value=id;closeMenu();modelButton.value?.focus()}
function openEffort(){menu.value='effort';nextTick(()=>effortSlider.value?.focus())}
function resize(){const el=textarea.value;if(el){el.style.height='auto';el.style.height=Math.min(el.scrollHeight,240)+'px'}}
function focus(){textarea.value?.focus()}
watch(prompt,()=>nextTick(resize))
watch(()=>props.active,active=>{if(active){ closeMenu(); expanded.value = false }})
function send(){if(canSend.value)emit('send')}
function key(event:KeyboardEvent){if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing&&event.keyCode!==229){event.preventDefault();send()}}
function menuKeys(event:KeyboardEvent){
 if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key)||(event.target as HTMLElement).getAttribute('role')==='slider')return
 const buttons=[...(event.currentTarget as HTMLElement).querySelectorAll<HTMLButtonElement>('button:not(:disabled)')]
 const index=buttons.indexOf(document.activeElement as HTMLButtonElement)
 const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length
 event.preventDefault();buttons[next]?.focus()
}
function resetEffort(){effort.value=selected.value?.default_reasoning||'default'}
async function upload(id:string){
 const item=images.value.find(i=>i.id===id);if(!item?.file)return
 item.status='uploading';item.error=''
 try{
  const value=await api('assistant/images/'+id,{method:'PUT',body:item.file,headers:{'Content-Type':item.file.type||'application/octet-stream','X-File-Name':encodeURIComponent(item.name)}})
  const current=images.value.find(i=>i.id===id)
  if(!current||disposed){await api('assistant/images/'+id,{method:'DELETE'});return}
  Object.assign(current,value,{status:'ready',file:undefined})
 }catch(e:any){const current=images.value.find(i=>i.id===id);if(current){current.status='failed';current.error=e.message==='Failed to fetch'?tr('上传未确认，点击重试'):e.message}}
}
async function add(files:File[]){
 error.value=''
 if(props.busy||props.active)return
 if(!selected.value?.supports_images){error.value=tr('当前模型未开启图片支持，请先选择支持图片的模型。');return}
 for(const file of files){
  if(images.value.length>=4){error.value=tr('每条消息最多添加 4 张图片。');break}
  if(!['image/png','image/jpeg','image/webp','image/gif'].includes(file.type)){error.value=tr('请选择 PNG、JPEG、WebP 或静态 GIF 图片。');continue}
  if(!file.size||file.size>5*1024*1024){error.value=tr('每张图片需在 5 MiB 以内。');continue}
  const id=crypto.randomUUID(),item:AssistantImage={id,name:file.name||tr('粘贴的图片'),file,url:'',status:'uploading'}
  images.value=[...images.value,item]
  const reader=new FileReader()
  reader.onload=()=>{const current=images.value.find(i=>i.id===id);if(current&&current.status!=='ready')current.url=String(reader.result)}
  reader.readAsDataURL(file)
  await nextTick()
  void upload(id)
 }
}
function selectedFiles(event:Event){const input=event.target as HTMLInputElement;void add([...input.files||[]]);input.value=''}
function paste(event:ClipboardEvent){const files=[...event.clipboardData?.files||[]];if(files.length){event.preventDefault();void add(files)}}
function drop(event:DragEvent){event.preventDefault();drag.value=false;void add([...event.dataTransfer?.files||[]])}
function dragLeave(event:DragEvent){if(!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node|null))drag.value=false}
async function remove(id:string){
 const item=images.value.find(i=>i.id===id);if(!item||props.busy)return
 images.value=images.value.filter(i=>i.id!==id)
 try{await api('assistant/images/'+id,{method:'DELETE'})}catch{ui.error=tr('草稿图片已移除；服务器将在过期后清理未发送附件。')}
}
function clearImages(){const ids=images.value.map(i=>i.id);images.value=[];for(const id of ids)void api('assistant/images/'+id,{method:'DELETE'}).catch(()=>{})}
onBeforeUnmount(()=>{disposed=true;if(!props.busy)clearImages()})
defineExpose({focus,clearImages})
</script>
<template>
 <div class="assistant-compose-area">
  <form class="assistant-compose-card" :class="{'is-dragging':drag}" @submit.prevent="send" @dragover.prevent="drag=true" @dragleave="dragLeave" @drop="drop">
   <div v-if="images.length" class="assistant-attachments" :aria-label="tr('待发送图片')">
    <div v-for="item in images" :key="item.id" class="assistant-attachment" :class="{'has-error':item.status==='failed'}">
     <img v-if="item.url" :src="item.url" :alt="item.name"/><ImagePlus v-else :size="28"/>
     <button type="button" class="assistant-remove-image" :aria-label="tr('移除图片 ')+item.name" :disabled="busy" @click="remove(item.id)"><X :size="14"/></button>
     <span v-if="item.status==='uploading'" class="assistant-upload-status" role="status"><LoaderCircle :size="15" class="spinning"/>{{ tr('上传中') }}</span>
     <button v-else-if="item.status==='failed'" type="button" class="assistant-upload-status" :title="item.error" @click="upload(item.id)"><RotateCcw :size="14"/>{{ tr('重试') }}</button>
     <span class="assistant-attachment-name">{{item.name}}</span>
    </div>
   </div>
   <textarea ref="textarea" v-model="prompt" class="assistant-message-input" rows="1" maxlength="16000" :aria-label="tr('发送给助手的消息')" :placeholder="tr('提一个问题，或描述你想完成的事…')" :disabled="busy" @keydown="key" @paste="paste" @input="resize"/>
   <div v-if="error || (images.length && !selected?.supports_images)" class="assistant-compose-error" role="alert">{{error || tr('当前模型不支持图片。请切换模型或移除图片后发送。')}}</div>
   <p v-if="imageEstimate!==null" class="footnote">{{ tr('本条图片预计预占 {0} Token；文字、历史、工具与输出另计，按实际回报结算。', imageEstimate.toLocaleString()) }}</p>
   <p v-if="estimateError" class="footnote">{{ tr('图片预占暂不可预览：{0}', estimateError) }}</p>
   <p v-for="item in images.filter(i=>i.error)" :key="item.id" class="assistant-compose-error" role="alert">{{item.name}}：{{item.error}}</p>
   <div class="assistant-compose-toolbar">
    <input ref="picker" class="screen-reader" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple tabindex="-1" :aria-label="tr('选择图片文件')" @change="selectedFiles"/>
    <button type="button" class="assistant-quiet-button assistant-add-image" :disabled="busy||!!active" :aria-label="tr('添加图片')" :title="selected?.supports_images?tr('添加图片 · 也可粘贴或拖入'):tr('当前模型未开启图片支持')" @click="selected?.supports_images?picker?.click():error=tr('当前模型未开启图片支持，请先选择支持图片的模型。')"><CirclePlus :size="20"/></button>
    <button type="button" class="assistant-quiet-button assistant-mark-choice" :aria-label="tr('选择思考动效')" :title="tr('思考与工具动效')" @click="closeMenu(); emit('motion')">
      <AssistantMark :kind="mark" :size="17"/><span>{{ marks.find(item => item.id === mark)?.name }}</span><ChevronDown :size="13"/>
    </button>
    <button type="button" class="assistant-quiet-button assistant-more-options" :aria-label="tr('工具、资料与记忆')" :title="tr('工具、资料与记忆')" :aria-expanded="expanded" @click="expanded = !expanded">
      <SlidersHorizontal :size="17"/><span v-if="restricted" class="side-dot"/>
    </button>
    <div class="assistant-context-options" :class="{ expanded }">
    <button ref="scopeButton" type="button" class="assistant-quiet-button assistant-scope-button" :disabled="busy||!!active" :aria-label="tr('工具范围')" :title="tr('工具范围')" aria-haspopup="dialog" :aria-expanded="menu==='scope'" @click="toggle('scope')"><ShieldCheck :size="18"/><span>{{ tr('工具范围') }}</span><small>{{scopeCount}}</small></button>
    <slot name="context"/>
    </div>
    <div class="assistant-compose-spacer"/>
    <div class="assistant-model-controls">
    <button v-if="active?.state === 'awaiting_approval'" type="button" class="assistant-quiet-button assistant-review" @click="emit('review')">
      <ShieldCheck :size="16"/>{{ tr('待确认') }} </button>
    <button v-else ref="modelButton" type="button" class="assistant-quiet-button assistant-model-button" :disabled="busy||!!active||!models.length" :aria-label="tr('模型与思考级别')" :title="selected?.name || tr('暂无可用模型')" aria-haspopup="dialog" :aria-expanded="menu==='model'||menu==='effort'" @click="toggle('model')"><span class="assistant-model-name">{{selected?.name||tr('暂无可用模型')}}</span><span v-if="selected && effort!=='default'" class="assistant-effort-name">{{effortLabels[effort]||effort}}</span><ChevronDown :size="15"/></button>
    <button v-if="speech" type="button" class="assistant-quiet-button assistant-mic-button" :disabled="busy||!!active" :aria-label="tr('语音输入')" :title="tr('录音或音频转文字')" @click="closeMenu();speechOpen=true"><Mic :size="20"/></button>
    <button v-if="active" type="button" class="assistant-send-button" :disabled="busy" :aria-label="tr('停止生成')" @click="emit('stop')"><Square :size="17" fill="currentColor"/></button>
    <button v-else type="submit" class="assistant-send-button" :disabled="!canSend" :aria-label="tr('发送消息')"><LoaderCircle v-if="busy" class="spinning" :size="20"/><ArrowUp v-else :size="22"/></button></div>
   </div>
  </form>
  <AssistantSpeech v-if="speechOpen&&speech" :connection="speech" :remaining="16000-prompt.length-(prompt?1:0)" :disabled="busy||!!active" @close="speechOpen=false" @insert="insertSpeech"/>
  <div class="assistant-compose-caption"><span>{{active?.state==='awaiting_approval'?tr('请先允许或拒绝待审批操作'):tr('AI 可能出错，请核对重要信息。')}}</span><span class="assistant-key-hint">{{ tr('Enter 发送 · Shift + Enter 换行') }}</span></div>
 </div>
 <UiPopover :open="menu==='model'||menu==='effort'" :anchor="modelButton" :width="340" focus-panel side="top" align="end" @close="closeMenu">
  <section class="assistant-picker" role="dialog" :aria-label="menu==='effort'?tr('思考级别'):tr('选择模型')" @keydown="menuKeys">
   <template v-if="menu==='model'">
    <div class="assistant-picker-heading">{{ tr('选择模型') }}</div>
    <div class="assistant-model-list" role="listbox" :aria-label="tr('可用模型')">
     <button v-for="(m,index) in models" :key="m.id" type="button" role="option" class="assistant-picker-item" :aria-selected="m.id===modelId" :data-initial-focus="index===0?true:undefined" @click="chooseModel(m.id)"><span><strong>{{m.name}}</strong><small>{{m.supports_images?tr('文字与图片'):tr('文字')}}</small></span><Check v-if="m.id===modelId" :size="18"/></button>
    </div>
    <button type="button" class="assistant-picker-item assistant-effort-entry" @click="openEffort()"><Zap :size="17"/><span>{{ tr('思考级别') }}</span><small>{{effortLabels[effort]||effort}}</small><ChevronRight :size="16"/></button>
   </template>
   <template v-else>
    <div class="assistant-effort-heading"><button type="button" class="assistant-quiet-button" :aria-label="tr('返回模型选择')" @click="menu='model'"><ArrowLeft :size="18"/></button><strong>{{effortLabels[effort]||effort}}</strong><button type="button" class="assistant-quiet-button" :aria-label="tr('恢复模型默认思考级别')" @click="resetEffort"><RotateCcw :size="17"/></button></div>
    <p class="assistant-effort-model">{{selected?.name}}</p>
    <AssistantEffortSlider ref="effortSlider" v-model="effort" :options="effortOptions"/>
    <div class="assistant-effort-scale"><span>{{effortLabels[efforts[0]]}}</span><span>{{effortLabels[efforts.at(-1)!]}}</span></div>
    <p class="assistant-picker-note">{{ tr('更高的思考级别可能需要更长时间。选项由管理员按模型能力配置。') }}</p>
   </template>
  </section>
 </UiPopover>
 <UiPopover :open="menu==='scope'" :anchor="scopeButton" :width="350" focus-panel side="top" @close="closeMenu">
  <section class="assistant-picker assistant-scope-picker" role="dialog" :aria-label="tr('工具范围设置')">
   <div class="assistant-picker-heading">{{ tr('助手可以使用哪些工具？') }}</div>
   <div v-for="(label,id,index) in moduleLabels" :key="id" class="assistant-scope-option"><UiCheckbox v-model="modules[id]" :disabled="(restricted&&!(['knowledge','todos'].includes(id)))||(id==='web'&&!webAvailable)" :data-initial-focus="index===0?true:undefined">{{label}}<small v-if="id==='web'">{{restricted?tr('指定资料时不联网'):webAvailable?tr('每次外发先确认，按套餐计次'):tr('管理员尚未开放')}}</small></UiCheckbox></div>
   <template v-if="mcp.length"><div class="assistant-picker-heading assistant-scope-divider">{{ tr('外部 MCP') }}</div><div v-for="c in mcp" :key="c.id" class="assistant-scope-option"><UiCheckbox v-model="externals[c.id]" :disabled="restricted">{{c.name}}<small>{{ tr('{0} · {1} 个工具', c.visibility==='shared'?tr('系统共享'):tr('个人连接'), c.tools.length) }}</small></UiCheckbox></div></template>
   <p class="assistant-picker-note"><ShieldCheck :size="16"/>{{ tr('写入和外部工具调用需审批；成果提案只供审阅，由你确认后保存。') }}</p>
   <p v-if="restricted" class="assistant-picker-note">{{ tr('当前只读取指定资料；待办仅生成建议，不读取其他待办。外部 MCP 与其他业务读取暂停。') }}</p><p class="assistant-picker-note">{{ tr('消息、图片和所选工具的结果会发送给当前模型服务。') }}</p>
  </section>
 </UiPopover>
</template>
