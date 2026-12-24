<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { X } from '@lucide/vue'
import { api, assistantMutation, attempt, dateText } from '../api'
import { activeStates, effortLabels, stateLabel } from '../assistant'
const props=defineProps<{model:any}>(),emit=defineEmits<{close:[]}>()
const labels = computed<Record<string,string>>(() => ({text:tr('文字与 SSE'),tools:tr('工具往返'),images:tr('图片识别'),reasoning:tr('思考摘要'),structured:tr('JSON 输出')}))
const states = computed<Record<string,string>>(() => ({queued:tr('等待测试'),running:tr('测试中'),passed:tr('通过'),failed:tr('未通过'),unverified:tr('未证实'),skipped:tr('未执行')}))
const reasons = computed<Record<string,string>>(() => ({run_ended:tr('执行已结束，此项未完成'),verified:tr('样例已核对'),unexpected_response:tr('返回内容未符合测试约定'),summary_not_exposed:tr('未收到可展示摘要；不代表模型未思考'),image_disabled:tr('此配置未开启图片'),reasoning_not_requested:tr('选择一个开启思考的级别后可测')}))
const selected=ref(['text','tools','structured',...(props.model.supports_images?['images']:[])]),effort=ref(props.model.default_reasoning||'default')
const reports=ref<any[]>([]),run=ref<any>(null),busy=ref(false),error=ref('')
const effortOptions=computed(()=>((props.model.reasoning_options||['default']) as string[]).map(value=>({value,label:effortLabels[value]})))
const active=computed(()=>run.value&&activeStates.includes(run.value.state))
let timer:ReturnType<typeof setTimeout>|undefined,disposed=false
async function load(){try{const result=await api(`assistant/connections/${props.model.id}/capabilities`);reports.value=result.items;if(!run.value&&result.active_run)run.value=result.active_run}catch(e:any){error.value=e.message}}
async function poll(){if(disposed||!run.value)return;try{run.value=await api('assistant/runs/'+run.value.id);await load();error.value=''}catch(e:any){error.value=e.message}if(!disposed&&active.value)timer=setTimeout(poll,1500)}
async function start(){busy.value=true;await attempt(async()=>{const c=await api('assistant/conversations',{method:'POST',body:JSON.stringify({id:crypto.randomUUID(),title:tr('能力测试 · ')+props.model.name})});run.value=await assistantMutation('runs',{conversation_id:c.id,connection_id:props.model.id,expected_connection_version:props.model.version,prompt:tr('模型能力测试 · ')+props.model.name,modules:[],external_ids:[],probe:true,use_memory:false,reasoning:effort.value,capability_checks:selected.value});await poll()});busy.value=false}
async function stop(){await attempt(async()=>{await api('assistant/runs/'+run.value.id+'/stop',{method:'POST'});await poll()})}
function toggle(key:string,value:boolean){selected.value=value?[...selected.value,key]:selected.value.filter(k=>k!==key)}
onMounted(async()=>{await load();if(active.value)void poll()});onUnmounted(()=>{disposed=true;clearTimeout(timer)})
</script>
<template>
 <div class="modal-backdrop" @click.self="emit('close')"><UiDialog class="modal modal-wide" :aria-label="tr('模型能力测试')">
  <div class="modal-head"><div><h2>{{ tr('模型能力测试') }}</h2><p class="footnote">{{ tr('{0} · 配置 v{1}', model.name, model.version) }}</p></div><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭能力测试')" @click="emit('close')"><X :size="20"/></UiButton></div>
  <div class="modal-body form-stack">
   <p class="footnote">{{ tr('仅发送合成样例，不读取对话、记忆或业务资料。工具测试只回传本地常量，不执行真实工具。每项 1 次、工具往返 2 次，最多 6 次模型调用，按实际用量计入当前账户；输出上限沿用此模型配置。点击开始即调用所配置的服务，关闭此窗口不会停止测试。') }}</p>
   <div class="assistant-checks"><UiCheckbox v-for="(label,key) in labels" :key="key" :model-value="selected.includes(key)" :disabled="active||busy||(key==='images'&&!model.supports_images)" @update:model-value="toggle(key,!!$event)">{{label}}</UiCheckbox></div>
   <UiField><template #label>{{ tr('测试思考级别') }}</template><UiSelect v-model="effort" :disabled="active||busy" :options="effortOptions"/></UiField>
   <p class="footnote">{{ tr('JSON 项只检验输出是否为指定 JSON，不宣称支持强制 Schema。SSE 项检验流协议与增量事件，不保证首字延迟。结果仅代表此次配置与样例，修改配置后需重新测试。') }}</p>
   <p v-if="error" class="inline-error">{{error}}</p><p v-if="run" role="status">{{stateLabel[run.state]}}<span v-if="run.error"> · {{run.error}}</span></p>
   <article v-for="item in reports" :key="item.id" class="capability-report"><strong>{{dateText(item.created_at)}} · v{{item.connection_version}}</strong><span class="badge">{{item.current?tr('当前配置'):tr('旧配置')}}</span><p class="footnote">{{ tr('执行状态：{0}', stateLabel[item.state]) }}</p>
    <div v-for="(result,key) in item.report.checks" :key="key" class="capability-result"><strong>{{labels[key]}}</strong><span :class="{'inline-error':result.state==='failed'}">{{states[result.state]}}</span><small class="muted">{{reasons[result.reason]||result.reason||((!activeStates.includes(item.state)&&['queued','running'].includes(result.state))?tr('执行已结束，此项未完成'):'')}}</small><small v-for="call in result.calls" :key="call.usage_id" class="muted">{{ tr('{0} 个增量事件 · {1}', call.stream_events, call.usage_complete?tr('输入/输出用量完整'):tr('用量不完整')) }}<template v-if="call.missing_usage_fields.length"> {{ tr('· 未提供 {0}', call.missing_usage_fields.join(' / ')) }}</template></small></div>
   </article><p v-if="!reports.length" class="muted">{{ tr('尚无能力测试报告。') }}</p>
  </div><div class="modal-foot"><UiButton v-if="active" class="danger" @click="stop">{{ tr('停止测试') }}</UiButton><UiButton :disabled="busy||active||!selected.length" class="primary" @click="start">{{busy?tr('正在创建…'):tr('开始能力测试')}}</UiButton></div>
 </UiDialog></div>
</template>
<style scoped>
.capability-report{border:1px solid var(--border);border-radius:14px;padding:18px}.capability-report>.badge{margin-left:10px}.capability-result{display:grid;grid-template-columns:1fr auto;gap:6px;padding:12px 0;border-top:1px solid var(--border)}.capability-result small{grid-column:1/-1;overflow-wrap:anywhere}
</style>
