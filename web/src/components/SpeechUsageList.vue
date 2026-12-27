<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref, watch } from 'vue'
import { Mic, RefreshCw, X } from '@lucide/vue'
import { attempt, dateText } from '../api'
import { membershipMutation } from '../membershipApi'
import { useUsageHistory } from '../usageHistory'
import UsagePagination from './UsagePagination.vue'
import UsageFilters from './UsageFilters.vue'
import { durationText } from '../speech'
const props = defineProps<{ admin?: boolean; ownerId?: string; refresh?: number }>(), emit = defineEmits<{ changed: [] }>()
const { state, data, offset, applied, heading, load, retry, page } = useUsageHistory(
  () => props.admin ? 'admin/speech/usage' : 'membership/speech-usage',
  () => props.admin ? props.ownerId : undefined,
)
const filter = ref(''), start = ref(''), end = ref('')
const charge = ref<any>(null), actual = ref(0), reason = ref(''), busy = ref(false)
const labels = computed<Record<string,string>>(() => ({ reserved: tr('预占中'), unknown: tr('结果未知'), settled: tr('已结算'), adjusted: tr('已核对') }))
function apply() {
  return load(0, { state: filter.value, start: start.value?.slice(0, 10), end: end.value?.slice(0, 10) })
}
function reconcile(row: any) { charge.value = row; actual.value = row.reserved_seconds; reason.value = '' }
async function save() {
  busy.value = true
  await attempt(async () => {
    await membershipMutation(`admin/speech/charges/${charge.value.id}/reconcile`, { expected_version: charge.value.version, charged_seconds: Number(actual.value), reason: reason.value })
    charge.value = null; await load(); emit('changed')
  }, tr('语音识别用量已核对。'))
  busy.value = false
}
watch(() => [props.ownerId, props.refresh], () => load(0), { immediate: true })
</script>
<template>
 <section class="panel web-usage-panel"><div class="panel-head"><h2 ref="heading" tabindex="-1"><Mic :size="18" aria-hidden="true"/>{{ tr('语音识别记录') }}</h2><UiButton class="icon-button" :aria-label="tr('刷新语音记录')" :disabled="state.pending" @click="load()"><RefreshCw :size="17"/></UiButton></div>
  <UsageFilters speech :admin="admin" :applied="applied" :pending="state.pending" :apply="apply"
    @clear="filter = ''; start = ''; end = ''">
    <UiField><template #label>{{ tr('状态') }}</template><UiSelect v-model="filter" :aria-label="tr('识别状态')" :options="[{value:'',label:tr('全部状态')},...Object.entries(labels).map(([value,label])=>({value,label}))]"/></UiField>
    <UiField><template #label>{{ tr('开始日期（UTC）') }}</template><UiDatePicker v-model="start"/></UiField>
    <UiField><template #label>{{ tr('结束日期（UTC）') }}</template><UiDatePicker v-model="end"/></UiField>
  </UsageFilters>
  <p class="panel-body footnote">{{ tr('按已验证的音频时长向上取整计秒；成功返回空文字仍计时。未知结果不自动重试，计量记录不包含音频或识别正文。') }}</p>
  <UiLoadState :state="state" @retry="retry"><template v-if="data"><div class="panel-body web-usage-summary"><span class="usage-count">{{ tr('共 {0} 次调用', data.total) }}</span><div><strong>{{ tr('已确认 {0}', durationText(data.totals.confirmed)) }}</strong><span> {{ tr('· 预占 {0} · 未知 {1} 条', durationText(data.totals.held), data.totals.unknown) }}</span><small v-if="admin&&data.daily" class="muted">{{ tr('今日全站占用 {0}（含测试）', durationText(data.daily.used)) }}</small></div></div>
   <p v-if="!data.items.length" class="empty">{{ tr('没有符合条件的识别记录。') }}</p>
   <div v-for="row in data.items" :key="row.id" class="usage-entry"><div><strong>{{ tr('语音识别 · {0}', durationText(row.duration_ms/1000)) }}</strong><span v-if="row.purpose==='admin_test'" class="badge">{{ tr('管理测试') }}</span><p class="row-meta"><template v-if="admin">{{row.user_name}} · </template>{{ tr('{0} · 连接 v{1}', dateText(row.created_at), row.connection_version) }}</p><small class="muted">{{row.http_status?'HTTP '+row.http_status+' · ':''}}{{row.error_code==='not_dispatched'?tr('未发送'):row.state==='unknown'?tr('请依据供应商记录核对'):row.error_code?tr('未取得完整结果'):tr('音频不保存')}}</small><small v-if="admin&&row.provider_request_id" class="speech-request-id muted">{{ tr('供应商请求 {0}', row.provider_request_id) }}</small></div><div class="usage-entry-total"><strong>{{['reserved','unknown'].includes(row.state)?tr('预占 ')+row.reserved_seconds:row.charged_seconds}} <small>{{ tr('秒') }}</small></strong><span class="badge" :class="{warning:row.state==='unknown'}">{{labels[row.state]}}</span><UiButton v-if="admin&&['reserved','unknown'].includes(row.state)" @click="reconcile(row)">{{ tr('核对') }}</UiButton></div></div>
   <UsagePagination :offset="offset" :total="data.total" :pending="state.pending" @page="page"/>
  </template></UiLoadState>
 </section>
 <div v-if="charge" class="modal-backdrop"><UiDialog as="form" :aria-label="tr('核对识别时长')" @submit.prevent="save"><div class="modal-head"><h2>{{ tr('核对识别时长') }}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭语音核对')" :disabled="busy" @click="charge=null"><X :size="20"/></UiButton></div><div class="modal-body form-stack"><p>{{ tr('{0} · 预占 {1} 秒', dateText(charge.created_at), charge.reserved_seconds) }}</p><p class="footnote">{{ tr('请依据供应商记录填写，不能超过此次音频的预占时长。进行中的预占需满一小时才可核对。') }}</p><UiField><template #label>{{ tr('实际计入秒数') }}</template><UiInput v-model.number="actual" type="number" min="0" :max="charge.reserved_seconds" required/></UiField><UiField><template #label>{{ tr('核对依据') }}</template><UiInput v-model="reason" as="textarea" minlength="2" maxlength="500" rows="3" required/></UiField></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="charge=null">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy">{{ tr('确认结算') }}</UiButton></div></UiDialog></div>
</template>
