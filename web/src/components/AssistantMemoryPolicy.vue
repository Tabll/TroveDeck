<script setup lang="ts">
import { Brain } from '@lucide/vue'
import { tr } from '../i18n.ts'
import { onMounted, ref } from 'vue'
import { api, assistantMutation, attempt } from '../api'
const data=ref<any>(null),models=ref<any[]>([]),busy=ref(false),error=ref('')
async function load(){try{data.value=await api('assistant/memory-policy');models.value=(await api('assistant/connections?admin=true')).items.filter((m:any)=>m.kind==='model'&&m.enabled)}catch(e:any){error.value=e.message}}
async function save(){busy.value=true;await attempt(async()=>{data.value=await assistantMutation('memory-policy',{memory_allowed:data.value.memory_allowed,compaction_allowed:data.value.compaction_allowed,summary_connection_id:data.value.summary_connection_id||null,expected_version:data.value.version},'PUT')},tr('记忆与上下文策略已保存。'));busy.value=false}
onMounted(load)
</script>
<template><section class="panel"><div class="panel-head"><h2><Brain :size="18" aria-hidden="true"/>{{ tr('记忆与上下文策略') }}</h2></div><form v-if="data" class="panel-body form-stack" @submit.prevent="save"><UiCheckbox v-model="data.memory_allowed">{{ tr('允许用户开启长期记忆') }}</UiCheckbox><UiCheckbox v-model="data.compaction_allowed">{{ tr('允许自动整理长对话') }}</UiCheckbox><UiField><template #label>{{ tr('上下文整理模型') }}</template><UiSelect v-model="data.summary_connection_id" :options="[{value:null,label:tr('使用当前对话模型（默认）')},...models.map(m=>({value:m.id,label:m.name}))]"/></UiField><p class="footnote">{{ tr('指定其他模型后，对话历史会发送给该连接；用户套餐必须允许使用它。记忆建议始终使用当前对话模型。管理员仅管理策略和用量，不能查看其他用户的记忆正文。') }}</p><UiButton class="primary" :disabled="busy">{{ tr('保存系统策略') }}</UiButton></form><div v-else class="panel-body">{{error||tr('正在读取…')}}<UiButton v-if="error" @click="load">{{ tr('重试') }}</UiButton></div></section></template>
