<script setup lang="ts">
import { tr } from '../i18n.ts'
import { ref, watch } from 'vue'
import { Globe, RefreshCw, X } from '@lucide/vue'
import { attempt, dateText } from '../api'
import { membershipMutation } from '../membershipApi'
import { quantity, usageLabels } from '../membership'
import { useUsageHistory } from '../usageHistory'
import UsagePagination from './UsagePagination.vue'
import UsageFilters from './UsageFilters.vue'
const props=defineProps<{admin?:boolean;ownerId?:string;refresh?:number}>()
const emit=defineEmits<{changed:[]}>()
const { state, data, offset, applied, heading, load, retry, page } = useUsageHistory(
  () => props.admin ? 'admin/web-tools/usage' : 'membership/web-usage',
  () => props.admin ? props.ownerId : undefined,
)
const operation = ref('all'), status = ref('all'), start = ref(''), end = ref('')
const charge=ref<any>(null),actual=ref('0'),reason=ref(''),busy=ref(false)
function apply() {
  return load(0, {
    operation: operation.value === 'all' ? '' : operation.value,
    state: status.value === 'all' ? '' : status.value,
    start: start.value, end: end.value,
  })
}
function reconcile(row:any){charge.value=row;actual.value='0';reason.value=''}
async function save(){busy.value=true;await attempt(async()=>{await membershipMutation('admin/web-tools/charges/'+charge.value.id+'/reconcile',{expected_version:charge.value.version,charged_count:Number(actual.value),reason:reason.value});charge.value=null;await load();emit('changed')},tr('联网次数已核对，调整记录已保存。'));busy.value=false}
watch(() => [props.ownerId, props.refresh], () => load(0), { immediate: true })
</script>
<template>
 <section class="panel web-usage-panel"><div class="panel-head"><div><h2 ref="heading" tabindex="-1"><Globe v-if="!ownerId" :size="18" aria-hidden="true"/>{{ tr('联网调用记录') }}</h2><p class="footnote">{{ tr('次数独立于模型 Token；统计不展示搜索词和网址。日期筛选按 UTC 自然日。') }}</p></div><UiButton class="icon-button" :aria-label="tr('刷新联网用量')" :disabled="state.pending" @click="load()"><RefreshCw :size="17"/></UiButton></div>
 <UsageFilters :admin="admin" :applied="applied" :pending="state.pending" :apply="apply"
    @clear="operation = 'all'; status = 'all'; start = ''; end = ''">
    <UiField><template #label>{{ tr('操作') }}</template><UiSelect v-model="operation" :options="[{value:'all',label:tr('搜索与抓取')},{value:'search',label:tr('网页搜索')},{value:'fetch',label:tr('网页抓取')}]"/></UiField>
    <UiField><template #label>{{ tr('状态') }}</template><UiSelect v-model="status" :options="[{value:'all',label:tr('全部状态')},{value:'reserved',label:tr('预占中')},{value:'unknown',label:tr('待核对')},{value:'settled',label:tr('已结算')},{value:'adjusted',label:tr('已人工核对')}]"/></UiField>
    <UiField><template #label>{{ tr('开始日期') }}</template><UiDatePicker v-model="start"/></UiField>
    <UiField><template #label>{{ tr('结束日期') }}</template><UiDatePicker v-model="end"/></UiField>
  </UsageFilters>
 <UiLoadState :state="state" @retry="retry"><template v-if="data"><div class="web-usage-summary panel-body"><span class="usage-count">{{ tr('共 {0} 次调用', data.total) }}</span><div v-for="(label,op) in {search:tr('搜索'),fetch:tr('抓取')}" :key="op"><strong>{{ label }} {{ tr('{0} 次', quantity(data.totals[op].confirmed)) }}</strong><span> {{ tr('· 预占 {0} · 待核对 {1}', data.totals[op].held, data.totals[op].unknown) }}</span><small v-if="admin&&data.daily" class="muted">{{ tr('今日全站占用 {0} 次（含测试）', data.daily[op].used) }}</small></div></div><p v-if="!data.items.length" class="empty">{{ tr('没有符合条件的联网记录。') }}</p>
 <div v-for="row in data.items" :key="row.id" class="usage-entry"><div><strong>{{row.operation==='search'?tr('网页搜索'):tr('网页抓取')}}</strong><span v-if="row.purpose==='admin_test'" class="badge">{{ tr('管理测试') }}</span><p class="row-meta"><template v-if="admin">{{row.user_name}} · </template>{{ tr('{0} · 连接 v{1}', dateText(row.created_at), row.connection_version) }}</p><small class="muted">{{row.http_status?'HTTP '+row.http_status+' · ':''}}{{row.result_count===null?tr('未取得完整结果'):tr('{0} 个可用结果', row.result_count)}}<template v-if="row.error_code"> · {{row.error_code==='not_dispatched'?tr('未发送'):row.state==='unknown'?tr('请按供应商记录核对'):tr('请求未完成')}}</template></small></div><div class="usage-entry-total"><strong>{{ ['reserved', 'unknown'].includes(row.state) ? tr('预占 1 次') : tr('{0} 次', row.charged_count) }}</strong><span class="badge" :class="{warning:row.state==='unknown'}">{{usageLabels[row.state]}}</span><UiButton v-if="admin&&['reserved','unknown'].includes(row.state)" @click="reconcile(row)">{{ tr('核对') }}</UiButton></div></div><UsagePagination :offset="offset" :total="data.total" :pending="state.pending" @page="page"/></template></UiLoadState>
 </section>
 <div v-if="charge" class="modal-backdrop"><UiDialog as="form" :aria-label="tr('核对联网次数')" @submit.prevent="save"><div class="modal-head"><h2>{{ tr('核对联网次数') }}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭联网核对')" :disabled="busy" @click="charge=null"><X :size="20"/></UiButton></div><div class="modal-body form-stack"><p>{{charge.operation==='search'?tr('搜索'):tr('抓取')}} · {{dateText(charge.created_at)}}</p><p class="footnote">{{ tr('请依据供应商的实际记录填写。结果未知不会自动重试；进行中的预占需满一小时才能人工核对。') }}</p><UiField><template #label>{{ tr('实际计入次数') }}</template><UiSelect v-model="actual" :options="[{value:'0',label:tr('0 次 · 未取得可计费结果')},{value:'1',label:tr('1 次 · 已取得非空结果')}]"/></UiField><UiField><template #label>{{ tr('核对依据') }}</template><UiInput v-model="reason" as="textarea" minlength="2" maxlength="500" rows="3" required/></UiField></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="charge=null">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy">{{ tr('确认结算') }}</UiButton></div></UiDialog></div>
</template>
