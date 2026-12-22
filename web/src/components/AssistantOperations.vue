<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { api, assistantMutation, attempt, dateText } from '../api'
import { stateLabel, tokenText } from '../assistant'
const props=defineProps<{models:any[]}>()
const days=ref(7),model=ref(''),data=ref<any>(null),error=ref(''),busy=ref(false),editing=ref(false),form=reactive<any>({})
let timer:ReturnType<typeof setInterval>|undefined,seq=0
const seconds=(value:any)=>value==null?'暂无样本':Number(value).toFixed(2)+' 秒'
async function load(){const current=++seq;try{const result=await api('assistant/operations?days='+days.value+(model.value?'&connection_id='+encodeURIComponent(model.value):''));if(current!==seq)return;data.value=result;error.value='';if(!editing.value)Object.assign(form,result.policy)}catch(e:any){if(current===seq)error.value=e.message}}
async function save(){busy.value=true;await attempt(async()=>{const {version,...value}=form;await assistantMutation('operations/policy',{...value,expected_version:version},'PUT');editing.value=false;await load()},'运行限制已保存。正在执行的请求不会强行中断。');busy.value=false}
watch([days,model],load);onMounted(()=>{void load();timer=setInterval(()=>{if(!document.hidden)void load()},30000)});onUnmounted(()=>{seq++;clearInterval(timer)})
</script>
<template><section class="panel"><div class="panel-head"><div><h2>助手运行监控</h2><p class="footnote">仅统计运行与用量元数据，不展示用户正文。</p></div><UiButton @click="load">刷新</UiButton></div><div class="panel-body form-stack">
 <div class="form-grid"><UiField><template #label>统计时段</template><UiSelect v-model="days" :options="[1,7,30,90].map(value=>({value,label:'最近 '+value+' 天'}))"/></UiField><UiField><template #label>模型</template><UiSelect v-model="model" :options="[{value:'',label:'全部模型'},...props.models.filter(m=>m.kind==='model').map(m=>({value:m.id,label:m.name}))]"/></UiField></div>
 <p v-if="error" class="inline-error">{{error}}</p>
 <template v-if="data"><div class="ops-cards"><div v-for="(label,key) in {running:'全站执行中',queued:'全站等待中',awaiting_approval:'全站待审批'}" :key="key"><span>{{label}}</span><strong>{{data.current[key]||0}}</strong></div><div><span>全站用量待核对</span><strong>{{data.unresolved.calls}}</strong><small>保留预占 {{tokenText(data.unresolved.held_tokens)}}</small></div></div>
  <div class="ops-cards"><div><span>首个增量 P50 / P95</span><strong>{{seconds(data.latency.first_event_p50_seconds)}}</strong><small>{{seconds(data.latency.first_event_p95_seconds)}} · {{data.latency.samples}} 个新样本</small></div><div><span>平均排队时间</span><strong>{{seconds(data.latency.queue_average_seconds)}}</strong></div><div><span>平均总时长</span><strong>{{seconds(data.latency.duration_average_seconds)}}</strong><small>包含工具与人工审批等待</small></div></div>
  <p class="footnote">历史版本未记录延迟的请求不补造数据。首个增量含思考、文字或工具事件；平均排队按首次开始计算。</p>
  <div class="assistant-checks"><span v-for="(count,state) in data.states" :key="state" class="badge">{{stateLabel[state]||state}} {{count}}</span></div>
  <h3>模型调用与 Token</h3><p class="footnote">数值为已报告部分之和；未报告不会补零。缓存读写已包含在输入，思考包含在输出。</p>
  <div v-for="item in data.models" :key="item.connection_id+item.purpose+item.model" class="ops-model"><strong>{{item.model}}</strong><span class="muted">{{({answer:'回答',context:'上下文整理',memory:'记忆建议',capability:'能力测试'} as Record<string,string>)[item.purpose]||item.purpose}} · {{item.calls}} 次调用</span><dl><div v-for="(label,key) in {input_tokens:'输入',output_tokens:'输出',cache_read_tokens:'缓存读',cache_write_tokens:'缓存写',reasoning_tokens:'思考',total_tokens:'合计'}" :key="key"><dt>{{label}}</dt><dd>{{tokenText(item[key])}}</dd></div></dl><small class="muted">{{item.incomplete}} 次报告不完整 · {{item.unknown}} 次合计未知</small></div><p v-if="!data.models.length" class="muted">此时段暂无模型调用。</p>
  <details><summary>每日运行、工具与错误分布</summary><div v-for="day in data.daily" :key="day.date" class="ops-line"><span>{{dateText(day.date)}}（UTC 日界）</span><span>{{day.total}} 次 · 完成 {{day.completed}} · 失败 {{day.failed}}</span></div><p v-for="(count,state) in data.tools" :key="state" class="footnote">工具 {{stateLabel[state]||state}}：{{count}}</p><p v-for="(count,code) in data.errors" :key="code" class="footnote">{{code}}：{{count}}</p></details>
  <form class="form-stack" @submit.prevent="save"><h3>运行限制</h3><div class="form-grid"><UiField v-for="field in [{key:'max_running',label:'同时执行上限',max:16,min:1},{key:'max_queued',label:'等待队列上限',max:200,min:1},{key:'user_requests_per_minute',label:'每账户每分钟新请求',max:120,min:1},{key:'queue_timeout_seconds',label:'最长等待秒数',max:600,min:15}]" :key="field.key"><template #label>{{field.label}}</template><UiInput v-model.number="form[field.key]" type="number" :min="field.min" :max="field.max" required @update:model-value="editing=true"/></UiField></div><p class="footnote">每账户同时保留一项进行中任务。新请求达到上限会明确拒绝，不会发送模型请求；审批后续跑仍受并发限制。排队超时不自动重试。</p><UiButton class="primary" :disabled="busy||!editing">保存运行限制</UiButton></form>
  <small class="muted">更新于 {{dateText(data.generated_at)}} · 页面可见时每 30 秒刷新</small>
 </template><p v-else-if="!error" role="status">正在读取运行概况…</p>
</div></section></template>
<style scoped>
.ops-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}.ops-cards>div{display:flex;flex-direction:column;gap:8px;border:1px solid var(--border);padding:16px;border-radius:14px}.ops-cards span,.ops-cards small{color:var(--muted)}.ops-cards strong{font-size:20px;font-weight:550}.ops-model{border:1px solid var(--border);border-radius:12px;padding:16px;display:flex;flex-direction:column;gap:8px}.ops-model dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(90px,1fr));gap:12px;margin:6px 0}.ops-model dt{color:var(--muted);font-size:12px}.ops-model dd{margin:4px 0}.ops-line{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;padding:8px 0;border-bottom:1px solid var(--border)}
</style>
