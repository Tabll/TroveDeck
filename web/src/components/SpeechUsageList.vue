<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { Mic, RefreshCw, X } from '@lucide/vue'
import { api, attempt, dateText } from '../api'
import { membershipMutation } from '../membershipApi'
import { useReadState } from '../readState'
import { durationText } from '../speech'
const props = defineProps<{ admin?: boolean; ownerId?: string; refresh?: number }>(), emit = defineEmits<{ changed: [] }>()
const { state, run } = useReadState(), data = ref<any>(null), offset = ref(0), filter = ref(''), start = ref(''), end = ref('')
const charge = ref<any>(null), actual = ref(0), reason = ref(''), busy = ref(false)
const labels: Record<string,string> = { reserved: '预占中', unknown: '结果未知', settled: '已结算', adjusted: '已核对' }
async function load(reset = false) {
  if (reset) offset.value = 0
  const query = new URLSearchParams({ offset: String(offset.value) })
  if (props.ownerId) query.set('owner_id', props.ownerId)
  if (filter.value) query.set('state', filter.value)
  if (start.value) query.set('start', start.value.slice(0,10))
  if (end.value) query.set('end', end.value.slice(0,10))
  await run(() => api((props.admin ? 'admin/speech/usage' : 'membership/speech-usage') + '?' + query), value => { data.value = value })
}
function reconcile(row: any) { charge.value = row; actual.value = row.reserved_seconds; reason.value = '' }
async function save() {
  busy.value = true
  await attempt(async () => {
    await membershipMutation(`admin/speech/charges/${charge.value.id}/reconcile`, { expected_version: charge.value.version, charged_seconds: Number(actual.value), reason: reason.value })
    charge.value = null; await load(); emit('changed')
  }, '语音识别用量已核对。')
  busy.value = false
}
onMounted(() => load()); watch(() => [props.refresh, props.ownerId], () => load(true))
</script>
<template>
 <section class="panel web-usage-panel"><div class="panel-head"><h2><Mic :size="18"/>语音识别记录</h2><UiButton class="icon-button" aria-label="刷新语音记录" @click="load()"><RefreshCw :size="17"/></UiButton></div>
  <form class="panel-body web-usage-filters speech-usage-filters" @submit.prevent="load(true)"><UiField><template #label>状态</template><UiSelect v-model="filter" aria-label="识别状态" :options="[{value:'',label:'全部状态'},...Object.entries(labels).map(([value,label])=>({value,label}))]"/></UiField><UiField><template #label>开始日期（UTC）</template><UiDatePicker v-model="start"/></UiField><UiField><template #label>结束日期（UTC）</template><UiDatePicker v-model="end"/></UiField><UiButton>筛选</UiButton><UiButton type="button" @click="filter='';start='';end='';load(true)">清除</UiButton></form>
  <p class="panel-body footnote">按已验证的音频时长向上取整计秒；成功返回空文字仍计时。未知结果不自动重试，计量记录不包含音频或识别正文。</p>
  <UiLoadState :state="state" @retry="load()"><template v-if="data"><div class="panel-body web-usage-summary"><div><strong>已确认 {{durationText(data.totals.confirmed)}}</strong><span> · 预占 {{durationText(data.totals.held)}} · 未知 {{data.totals.unknown}} 条</span><small v-if="admin&&data.daily" class="muted">今日全站占用 {{durationText(data.daily.used)}}（含测试）</small></div></div>
   <p v-if="!data.items.length" class="empty">没有符合条件的识别记录。</p>
   <div v-for="row in data.items" :key="row.id" class="usage-entry"><div><strong>语音识别 · {{durationText(row.duration_ms/1000)}}</strong><span v-if="row.purpose==='admin_test'" class="badge">管理测试</span><p class="row-meta"><template v-if="admin">{{row.user_name}} · </template>{{dateText(row.created_at)}} · 连接 v{{row.connection_version}}</p><small class="muted">{{row.http_status?'HTTP '+row.http_status+' · ':''}}{{row.error_code==='not_dispatched'?'未发送':row.state==='unknown'?'请依据供应商记录核对':row.error_code?'未取得完整结果':'音频不保存'}}</small><small v-if="admin&&row.provider_request_id" class="speech-request-id muted">供应商请求 {{row.provider_request_id}}</small></div><div class="usage-entry-total"><strong>{{['reserved','unknown'].includes(row.state)?'预占 '+row.reserved_seconds:row.charged_seconds}} <small>秒</small></strong><span class="badge" :class="{warning:row.state==='unknown'}">{{labels[row.state]}}</span><UiButton v-if="admin&&['reserved','unknown'].includes(row.state)" @click="reconcile(row)">核对</UiButton></div></div>
   <div class="panel-body pagination"><span class="muted">共 {{data.total}} 次调用</span><div><UiButton :disabled="offset===0" @click="offset-=50;load()">上一页</UiButton><UiButton :disabled="offset+50>=data.total" @click="offset+=50;load()">下一页</UiButton></div></div>
  </template></UiLoadState>
 </section>
 <div v-if="charge" class="modal-backdrop"><UiDialog as="form" aria-label="核对识别时长" @submit.prevent="save"><div class="modal-head"><h2>核对识别时长</h2><UiButton type="button" class="icon-button" aria-label="关闭语音核对" :disabled="busy" @click="charge=null"><X :size="20"/></UiButton></div><div class="modal-body form-stack"><p>{{dateText(charge.created_at)}} · 预占 {{charge.reserved_seconds}} 秒</p><p class="footnote">请依据供应商记录填写，不能超过此次音频的预占时长。进行中的预占需满一小时才可核对。</p><UiField><template #label>实际计入秒数</template><UiInput v-model.number="actual" type="number" min="0" :max="charge.reserved_seconds" required/></UiField><UiField><template #label>核对依据</template><UiInput v-model="reason" as="textarea" minlength="2" maxlength="500" rows="3" required/></UiField></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="charge=null">取消</UiButton><UiButton class="primary" :disabled="busy">确认结算</UiButton></div></UiDialog></div>
</template>
