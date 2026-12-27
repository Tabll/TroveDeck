<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, reactive, ref } from 'vue'
import { Brain, Check, Pencil, Plus, Trash2, X } from '@lucide/vue'
import { api, query as queryApi, assistantMutation, attempt, dateText } from '../api'
const props=defineProps<{seed?:{content:string;source_run_id?:string}}>()
const emit=defineEmits<{changed:[]}>()
const data=ref<any>(null), error=ref(''), busy=ref(false), query=ref(''), filter=ref('all'), libraries=ref<any[]>([])
const selected=ref<string[]>([]), editing=ref<any>(undefined), confirmation=ref<any>(null)
const form=reactive({content:'',category:'preference',library_id:'',expires_at:''})
const categories = computed(() => [{value:'preference',label:tr('个人偏好')},{value:'convention',label:tr('长期约定')},{value:'background',label:tr('背景信息')}])
const visible=computed(()=>data.value?.items.filter((item:any)=>(filter.value==='all'||item.state===filter.value)&&item.content.toLowerCase().includes(query.value.toLowerCase()))||[])
async function load(){error.value='';try{data.value=await api('assistant/memories');libraries.value=(await queryApi('kb_list_libraries')).items;selected.value=selected.value.filter(id=>data.value.items.some((item:any)=>item.id===id))}catch(e:any){error.value=e.message}}
async function settings(enabled:boolean,suggestions:boolean){busy.value=true;await attempt(async()=>{await assistantMutation('memory-settings',{enabled,suggestions,expected_version:data.value.settings.version},'PUT');await load();emit('changed')});busy.value=false}
function edit(item:any=null){editing.value=item;Object.assign(form,{content:item?.content||props.seed?.content||'',category:item?.category||'preference',library_id:item?.library_id||'',expires_at:item?.expires_at?new Date(Date.parse(item.expires_at)-new Date().getTimezoneOffset()*60000).toISOString().slice(0,16):''})}
async function save(){busy.value=true;await attempt(async()=>{await assistantMutation('memories'+(editing.value?'/'+editing.value.id:''),{...form,library_id:form.library_id||null,expires_at:form.expires_at?new Date(form.expires_at).toISOString():null,source_run_id:editing.value?.source_run_id||props.seed?.source_run_id||null,expected_version:editing.value?.version},editing.value?'PUT':'POST');editing.value=undefined;await load();emit('changed')});busy.value=false}
function ask(operation:string,items:any[]){confirmation.value={operation,items}}
async function confirm(){busy.value=true;await attempt(async()=>{const action=confirmation.value;if(action.operation==='clear')await assistantMutation('memories/clear',{confirm:true,expected_epoch:data.value.settings.epoch});else await assistantMutation('memories/batch',{operation:action.operation,confirm:true,items:action.items.map((i:any)=>({id:i.id,expected_version:i.version}))});confirmation.value=null;selected.value=[];await load();emit('changed')});busy.value=false}
onMounted(async()=>{await load();if(props.seed)edit()})
</script>
<template>
 <section id="ai-memory" class="panel memory-panel">
  <div class="panel-head"><div><h2><Brain :size="18" aria-hidden="true"/>{{ tr('AI 记忆') }}</h2><p class="footnote">{{ tr('让助手记住你的偏好，由你决定保留什么。') }}</p></div><UiButton :disabled="busy||!data" @click="edit()"><Plus :size="16"/>{{ tr('添加记忆') }}</UiButton></div>
  <div v-if="error" class="panel-body" role="alert">{{error}} <UiButton @click="load">{{ tr('重新读取') }}</UiButton></div>
  <div v-else-if="!data" class="empty">{{ tr('正在读取记忆…') }}</div>
  <template v-else>
   <div class="panel-body form-stack">
    <div class="memory-preferences">
      <UiCheckbox :model-value="data.settings.enabled" :disabled="busy||!data.allowed" @update:model-value="settings(!!$event,data.settings.suggestions)">{{ tr('在新请求中使用我的长期记忆') }}</UiCheckbox>
      <UiCheckbox :model-value="data.settings.suggestions" :disabled="busy||!data.settings.enabled" @update:model-value="settings(data.settings.enabled,!!$event)">{{ tr('从新消息中建议记忆，保存前由我确认') }}</UiCheckbox>
    </div>
    <p class="footnote">{{ tr('默认关闭，仅你可查看和编辑。建议提取会使用当前模型并计入套餐用量。关闭或删除后停止用于新请求；原始聊天内容仍保留。修改会停止正在使用旧上下文的执行。') }}</p>
    <p v-if="!data.allowed" class="footnote">{{ tr('管理员已暂停长期记忆；你仍可管理和删除现有内容。') }}</p>
    <div class="memory-filter"><UiInput v-model="query" :aria-label="tr('搜索记忆')" :placeholder="tr('搜索偏好与约定…')"/><UiSelect v-model="filter" :aria-label="tr('记忆状态')" :options="[{value:'all',label:tr('全部记忆')},{value:'active',label:tr('已确认')},{value:'pending',label:tr('待确认')}]"/></div>
    <div class="memory-batch"><span class="footnote">{{ tr('{0} / {1} 条 · {2} / {3} KiB', data.usage.count, data.limits.count, Math.ceil(data.usage.bytes/1024), Math.ceil(data.limits.bytes/1024)) }}</span><UiButton v-if="selected.length" class="danger" :disabled="busy" @click="ask('delete',data.items.filter((i:any)=>selected.includes(i.id)))">{{ tr('删除所选 {0} 条', selected.length) }}</UiButton><UiButton v-else class="quiet" :disabled="busy||!data.items.length" @click="ask('clear',data.items)">{{ tr('清空全部') }}</UiButton></div>
   </div>
   <div v-if="!visible.length" class="empty"><Brain :size="26"/><h3>{{query?tr('没有匹配的记忆'):tr('让有用的约定留下来')}}</h3><p>{{ tr('例如：回答先给结论，涉及步骤时使用清单。') }}</p></div>
   <div v-for="item in visible" :key="item.id" class="row memory-row">
    <UiCheckbox :model-value="selected.includes(item.id)" :aria-label="tr('选择此记忆')" @update:model-value="selected=$event?[...selected,item.id]:selected.filter(id=>id!==item.id)"/>
    <div class="row-main"><div class="memory-content">{{item.content}}</div><p class="row-meta">{{item.state==='pending'?tr('待确认 · '):''}}{{categories.find(c=>c.value===item.category)?.label}} · {{item.library_id?(libraries.find(l=>l.id===item.library_id)?.name||tr('指定资料库')):tr('全局')}}<span v-if="item.state==='active'&&!item.available"> {{ tr('· 已失效') }}</span></p><small class="muted">{{dateText(item.updated_at)}}<template v-if="item.expires_at"> {{ tr('· 到期 {0}', dateText(item.expires_at)) }}</template></small><RouterLink v-if="item.source_conversation_id" class="memory-source" :to="'/assistant?conversation='+item.source_conversation_id">{{ tr('查看来源对话') }}</RouterLink></div>
    <div class="memory-actions"><template v-if="item.state==='pending'"><UiButton :disabled="busy" @click="ask('approve',[item])"><Check :size="15"/>{{ tr('允许保存') }}</UiButton><UiButton :disabled="busy" @click="ask('reject',[item])">{{ tr('拒绝') }}</UiButton></template><UiButton class="icon-button" :aria-label="tr('编辑记忆')" :disabled="busy" @click="edit(item)"><Pencil :size="16"/></UiButton><UiButton class="icon-button danger" :aria-label="tr('删除记忆')" :disabled="busy" @click="ask('delete',[item])"><Trash2 :size="16"/></UiButton></div>
   </div>
  </template>
 </section>
 <div v-if="editing!==undefined" class="modal-backdrop"><UiDialog as="form" class="modal" :aria-label="tr('编辑 AI 记忆')" @submit.prevent="save"><div class="modal-head"><h2>{{editing?tr('编辑记忆'):tr('保存为记忆')}}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭记忆编辑')" :disabled="busy" @click="editing=undefined"><X :size="20"/></UiButton></div><div class="modal-body form-stack"><UiField><template #label>{{ tr('希望助手记住什么') }}</template><UiInput v-model="form.content" as="textarea" rows="5" required maxlength="4000" :placeholder="tr('清楚、具体的一条长期偏好或约定')"/></UiField><UiField><template #label>{{ tr('类型') }}</template><UiSelect v-model="form.category" :options="categories"/></UiField><UiField><template #label>{{ tr('使用范围') }}</template><UiSelect v-model="form.library_id" :options="[{value:'',label:tr('全局偏好')},...libraries.map(l=>({value:l.id,label:l.name}))]"/></UiField><UiField><template #label>{{ tr('有效期（可留空，设备时区）') }}</template><UiDatePicker v-model="form.expires_at" with-time/></UiField><p class="footnote">{{ tr('指定资料库的记忆仅在对话中明确选择该资料库时使用。请勿保存密码、密钥或恢复材料。') }}</p></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="editing=undefined">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy">{{editing?.state==='pending'?tr('保存候选修改'):tr('确认保存')}}</UiButton></div></UiDialog></div>
 <div v-if="confirmation" class="modal-backdrop"><UiDialog class="modal" :aria-label="tr('确认记忆操作')"><div class="modal-head"><h2>{{confirmation.operation==='approve'?tr('允许保存记忆？'):confirmation.operation==='reject'?tr('拒绝此记忆建议？'):tr('删除记忆？')}}</h2></div><div class="modal-body"><p>{{ tr('本次涉及 {0} 条记忆。', confirmation.items.length) }}</p><p class="muted">{{confirmation.operation==='approve'?tr('确认后，开启记忆的对话可使用这些内容。'):tr('移除后不再用于新请求，也不会从同一条历史消息自动恢复。聊天原文和已有备份仍按原有保留策略管理。')}}</p></div><div class="modal-foot"><UiButton :disabled="busy" @click="confirmation=null">{{ tr('取消') }}</UiButton><UiButton :class="confirmation.operation==='approve'?'primary':'danger'" :disabled="busy" @click="confirm">{{confirmation.operation==='approve'?tr('允许保存'):tr('确认操作')}}</UiButton></div></UiDialog></div>
</template>
