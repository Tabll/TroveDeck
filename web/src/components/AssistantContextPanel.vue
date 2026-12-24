<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed } from 'vue'
import { onMounted, ref } from 'vue'
import { api, assistantMutation, attempt, dateText } from '../api'
const props=defineProps<{conversationId:string;info:any;busy:boolean}>()
const emit=defineEmits<{compact:[]}>()
const data=ref<any>(null),pins=ref(''),saving=ref(false),error=ref('')
const labels = computed<Record<string,string>>(() => ({goal:tr('当前目标'),agreements:tr('关键约定'),decisions:tr('已定方案'),completed:tr('已完成'),pending:tr('未完成与待核对'),questions:tr('待澄清'),next_steps:tr('下一步')}))
async function load(){try{data.value=await api(`assistant/conversations/${props.conversationId}/context`);pins.value=data.value.pins}catch(e:any){error.value=e.message}}
async function save(rebuild=false){saving.value=true;await attempt(async()=>{await assistantMutation(`conversations/${props.conversationId}/context`,{pins:pins.value,rebuild,expected_version:data.value.version},'PUT');await load();if(rebuild)emit('compact')});saving.value=false}
onMounted(load)
</script>
<template>
 <div class="form-stack context-panel">
  <p v-if="error" role="alert">{{error}} <UiButton @click="load">{{ tr('重试') }}</UiButton></p>
  <template v-if="data">
   <div v-if="info?.input_estimate" class="context-budget"><strong>{{info.input_estimate.toLocaleString()}} <small>{{ tr('/ {0} 估算输入 Token', info.input_limit.toLocaleString()) }}</small></strong><div class="context-meter" aria-hidden="true"><span :style="{width:Math.min(100,100*info.input_estimate/info.input_limit)+'%'}"/></div><p class="footnote">{{ tr('{0}图片为近似估算，实际计费以供应商报告为准。', info.capacity_verified?tr('已按管理员设置的窗口预留输出与安全余量。'):tr('管理员尚未填写窗口容量，当前使用 131072 Token 的兼容预算，不代表模型真实上限，请管理员填写供应商容量。')) }}</p></div>
   <UiField><template #label>{{ tr('本对话重点与纠正') }}</template><UiInput v-model="pins" as="textarea" rows="4" maxlength="2000" :placeholder="tr('原样保留的关键约定，例如：本阶段只设计，不执行删除。')"/></UiField>
   <div class="memory-actions"><UiButton :disabled="busy||saving" @click="save()">{{ tr('保存重点') }}</UiButton><UiButton :disabled="busy||saving||!data.compaction_allowed||!data.summary_target?.available" @click="save(true)">{{ tr('从原始记录重新整理') }}</UiButton></div>
   <p class="footnote">{{ tr('重点单独保留，不参与摘要压缩。整理模型：{0}，调用计入套餐。{1}所有敏感操作仍需逐次审批。', data.summary_target?.name||tr('当前对话模型'), data.summary_target?.separate?tr('需要整理的历史会发送给此模型。'):'') }}</p>
   <div class="section-label"><h3>{{ tr('工作摘要') }}</h3><span class="muted">{{ tr('已覆盖 {0} 轮', data.covered_turns) }}</span></div>
   <p v-if="!data.valid" class="muted">{{ tr('来源已变化，旧摘要已停用。') }}</p><p v-else-if="!data.summary" class="muted">{{ tr('尚未生成摘要。接近上下文预算时会自动整理，原始消息仍保留。') }}</p>
   <template v-else><div v-for="(label,key) in labels" :key="key" class="context-summary-item"><h4>{{label}}</h4><ul v-if="Array.isArray(data.summary[key])"><li v-for="(item,index) in data.summary[key]" :key="index">{{item}}</li></ul><p v-else>{{data.summary[key]||'—'}}</p></div><p class="footnote">{{ tr('更新 {0} · 摘要可能有遗漏；可在上方填写纠正并重新整理。', dateText(data.updated_at)) }}</p><details><summary>{{ tr('查看覆盖的原始消息标识') }}</summary><p class="code-box">{{data.source_ids.join('\n')}}</p></details></template>
  </template>
 </div>
</template>
