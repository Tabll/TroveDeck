<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, assistantMutation, attempt, dateText } from '../api'
const props=defineProps<{conversationId:string;info:any;busy:boolean}>()
const emit=defineEmits<{compact:[]}>()
const data=ref<any>(null),pins=ref(''),saving=ref(false),error=ref('')
const labels:Record<string,string>={goal:'当前目标',agreements:'关键约定',decisions:'已定方案',completed:'已完成',pending:'未完成与待核对',questions:'待澄清',next_steps:'下一步'}
async function load(){try{data.value=await api(`assistant/conversations/${props.conversationId}/context`);pins.value=data.value.pins}catch(e:any){error.value=e.message}}
async function save(rebuild=false){saving.value=true;await attempt(async()=>{await assistantMutation(`conversations/${props.conversationId}/context`,{pins:pins.value,rebuild,expected_version:data.value.version},'PUT');await load();if(rebuild)emit('compact')});saving.value=false}
onMounted(load)
</script>
<template>
 <div class="form-stack context-panel">
  <p v-if="error" role="alert">{{error}} <UiButton @click="load">重试</UiButton></p>
  <template v-if="data">
   <div v-if="info?.input_estimate" class="context-budget"><strong>{{info.input_estimate.toLocaleString()}} <small>/ {{info.input_limit.toLocaleString()}} 估算输入 Token</small></strong><div class="context-meter" aria-hidden="true"><span :style="{width:Math.min(100,100*info.input_estimate/info.input_limit)+'%'}"/></div><p class="footnote">{{info.capacity_verified?'已按管理员设置的窗口预留输出与安全余量。':'管理员尚未填写窗口容量，当前使用 131072 Token 的兼容预算，不代表模型真实上限，请管理员填写供应商容量。'}}图片为近似估算，实际计费以供应商报告为准。</p></div>
   <UiField><template #label>本对话重点与纠正</template><UiInput v-model="pins" as="textarea" rows="4" maxlength="2000" placeholder="原样保留的关键约定，例如：本阶段只设计，不执行删除。"/></UiField>
   <div class="memory-actions"><UiButton :disabled="busy||saving" @click="save()">保存重点</UiButton><UiButton :disabled="busy||saving||!data.compaction_allowed||!data.summary_target?.available" @click="save(true)">从原始记录重新整理</UiButton></div>
   <p class="footnote">重点单独保留，不参与摘要压缩。整理模型：{{data.summary_target?.name||'当前对话模型'}}，调用计入套餐。{{data.summary_target?.separate?'需要整理的历史会发送给此模型。':''}}所有敏感操作仍需逐次审批。</p>
   <div class="section-label"><h3>工作摘要</h3><span class="muted">已覆盖 {{data.covered_turns}} 轮</span></div>
   <p v-if="!data.valid" class="muted">来源已变化，旧摘要已停用。</p><p v-else-if="!data.summary" class="muted">尚未生成摘要。接近上下文预算时会自动整理，原始消息仍保留。</p>
   <template v-else><div v-for="(label,key) in labels" :key="key" class="context-summary-item"><h4>{{label}}</h4><ul v-if="Array.isArray(data.summary[key])"><li v-for="(item,index) in data.summary[key]" :key="index">{{item}}</li></ul><p v-else>{{data.summary[key]||'—'}}</p></div><p class="footnote">更新 {{dateText(data.updated_at)}} · 摘要可能有遗漏；可在上方填写纠正并重新整理。</p><details><summary>查看覆盖的原始消息标识</summary><p class="code-box">{{data.source_ids.join('\n')}}</p></details></template>
  </template>
 </div>
</template>
