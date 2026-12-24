<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { CalendarDays, Check, Clock3, Repeat2, Wallet, X } from '@lucide/vue'
import { attempt, command, previewQuery, query, today, ui } from '../../api'
import { formatTimestamp } from '../../datetime'
import { useReadState } from '../../readState'
import { cloneDefinition } from '../../schedule'
import { newSalary } from '../../payroll'
import SalaryFields from '../payroll/SalaryFields.vue'
import SalarySummary from '../payroll/SalarySummary.vue'
const props = defineProps<{ schedule?: any; date?: string; kind?: string; bookId?: string }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const { state, run } = useReadState()
const books = ref<any[]>([]), accounts = ref<any[]>([]), lists = ref<any[]>([]), busy = ref(false), preview = ref<any>(null)
const d = reactive<any>(cloneDefinition(props.schedule?.definition || {
 title: '', description: '', location: '', color: 'sage', start_at: (props.date || today()) + 'T09:00:00', timezone: ui.user?.timezone || 'Asia/Shanghai', all_day: false, duration_minutes: 60,
 repeat: props.kind === 'salary' ? 'monthly' : 'none', interval: 1, until_date: null, missed_policy: 'catch_up', action_kind: props.kind || 'event', list_id: null, salary_advance_days:7, salary_period_offset:-1,
}))
const entry = reactive<any>({ book_id: props.bookId || '', account_id: '', currency: 'CNY', kind: 'expense', amount: '', counter_account_id: null, category: tr('定时记账'), ...d.entry })
const salary = ref<any>(cloneDefinition(d.salary || newSalary(props.bookId || ''))), salaryPreview = ref<any>(null)
const ownedAccounts = computed(() => accounts.value.filter(x => x.book_id === entry.book_id))
const targets = computed(() => ownedAccounts.value.filter(x => x.id !== entry.account_id && x.currency === entry.currency))
const automatic = computed(() => d.action_kind !== 'event')
const payload = computed(() => ({ ...d, start_at: d.all_day ? d.start_at.slice(0,10) + 'T00:00:00' : d.start_at, duration_minutes: Number(d.duration_minutes), interval: d.action_kind === 'salary' ? 1 : Number(d.interval), repeat: d.action_kind === 'salary' ? 'monthly' : d.repeat, until_date: d.until_date || null,
 list_id: d.action_kind === 'todo' ? d.list_id : null,
 entry: d.action_kind==='entry' ? { ...entry, amount: String(entry.amount), counter_account_id: d.action_kind === 'entry' && entry.kind === 'transfer' ? entry.counter_account_id : null } : null,
 salary: d.action_kind === 'salary' ? salary.value : null, salary_advance_days:Number(d.salary_advance_days??7), salary_period_offset:Number(d.salary_period_offset??-1),
}))
watch(payload, () => { preview.value = null }, { deep: true })
watch(() => entry.account_id, id => { const account = accounts.value.find(x => x.id === id); if (account) entry.currency = account.currency })
watch(() => d.all_day, allDay => { d.start_at = allDay ? d.start_at.slice(0,10) : d.start_at.slice(0,10) + 'T09:00:00' })
watch(() => d.action_kind, kind => { if (kind !== 'event') d.all_day = false; if (kind === 'salary') { d.repeat = 'monthly'; d.interval = 1 } })
function changeBook() { entry.account_id = ''; entry.counter_account_id = null; }
async function load() { await run(async () => { const [a,b,c] = await Promise.all([query('finance_list_books'),query('finance_list_accounts'),query('todo_list_lists')]); return {a,b,c} }, ({a,b,c}) => {
 books.value=a.items; accounts.value=b.items; lists.value=c.items.filter((x:any)=>!x.archived)
 if (!entry.book_id) entry.book_id=books.value[0]?.id || ''
 if (!salary.value.book_id) salary.value.book_id=books.value[0]?.id || ''
 if (!d.list_id) d.list_id=lists.value[0]?.id || null
}) }
async function check() { busy.value=true; await attempt(async()=>{preview.value=await previewQuery('calendar_preview',payload.value)}); busy.value=false }
async function save() { busy.value=true; await attempt(async()=>{
 await command('calendar_save_schedule',{schedule_id:props.schedule?.id || null,expected_version:props.schedule?.version || null,definition:payload.value})
 ui.message=props.schedule?.paused?tr('修改已保存，计划保持暂停。'):d.action_kind==='salary'?tr('工资计划已保存，只会预填待确认工资。'):automatic.value?tr('计划已保存，按设置的时间自动执行。'):tr('日程已保存。'); emit('saved')
}); busy.value=false }
onMounted(load)
</script>
<template>
<div class="modal-backdrop" @click.self="!busy && emit('close')"><UiDialog as="form" class="modal schedule-modal" :aria-label="tr('日程与自动计划')" @submit.prevent="save">
 <div class="modal-head"><div><span class="eyebrow">MAKE TIME FOR WHAT MATTERS</span><h2>{{schedule?tr('编辑计划'):kind==='salary'?tr('每月自动预填工资'):tr('安排新的日程')}}</h2></div><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭')" :disabled="busy" @click="emit('close')"><X :size="20"/></UiButton></div>
 <div class="modal-body"><UiLoadState :state="state" @retry="load"><div class="form-stack">
 <div class="schedule-intro"><span class="schedule-emblem"><CalendarDays :size="24"/></span><div><strong>{{ tr('让日常有序发生') }}</strong><p>{{ tr('时间、行动与账本，在这里连接。') }}</p></div></div>
 <div class="form-grid"><UiField class="span-2"><template #label>{{ tr('名称') }}</template><UiInput v-model="d.title" required maxlength="200" :placeholder="tr('例如：每月工资、房租、读书时间')"/></UiField>
 <UiField><template #label>{{ tr('日程类型') }}</template><UiSelect v-model="d.action_kind" :disabled="!!schedule || kind==='salary'" :options="[{value:'event',label:tr('手动日程')},{value:'todo',label:tr('自动创建待办')},{value:'entry',label:tr('自动记账')},{value:'salary',label:tr('每月预填工资')}]"/></UiField>
 <UiField><template #label>{{ tr('标记颜色') }}</template><UiSelect v-model="d.color" :options="[{value:'sage',label:tr('松绿')},{value:'blue',label:tr('雾蓝')},{value:'amber',label:tr('暖金')},{value:'rose',label:tr('豆沙')}]"/></UiField>
 <UiField><template #label>{{d.action_kind==='salary'?tr('首次预计发薪时间'):automatic?tr('首次执行时间'):tr('开始时间')}}</template><UiDatePicker v-model="d.start_at" :with-time="!d.all_day" :today="today()" required/></UiField>
 <UiField><template #label>{{ tr('时区') }}</template><UiSelect v-model="d.timezone" editable required :options="['Asia/Shanghai','Asia/Hong_Kong','Asia/Tokyo','Europe/London','America/New_York','America/Los_Angeles','UTC'].map(value=>({value,label:value}))"/></UiField>
 <UiCheckbox v-if="!automatic" v-model="d.all_day">{{ tr('全天日程') }}</UiCheckbox>
 <UiField v-if="!automatic && !d.all_day"><template #label>{{ tr('持续分钟') }}</template><UiInput v-model="d.duration_minutes" type="number" min="1" max="10080" required/></UiField>
 <UiField v-if="!automatic"><template #label>{{ tr('地点') }}</template><UiInput v-model="d.location" maxlength="200" :placeholder="tr('可选')"/></UiField>
 <UiField><template #label>{{ tr('重复规则') }}</template><UiSelect v-model="d.repeat" :disabled="d.action_kind==='salary'" :options="[{value:'none',label:tr('仅一次')},{value:'daily',label:tr('按天')},{value:'weekly',label:tr('按周')},{value:'monthly',label:tr('按月')}]"/></UiField>
 <UiField v-if="d.repeat!=='none' && d.action_kind!=='salary'"><template #label>{{ tr('每隔 {0}', d.repeat==='daily'?tr('几天'):d.repeat==='weekly'?tr('几周'):tr('几个月')) }}</template><UiInput v-model="d.interval" type="number" min="1" max="120" required/></UiField>
 <UiField v-if="d.repeat!=='none'"><template #label>{{ tr('结束日期（含当天，可选）') }}</template><UiDatePicker v-model="d.until_date" :today="today()"/></UiField>
 <UiField v-if="automatic"><template #label>{{ tr('离线或暂停后错过的期次') }}</template><UiSelect v-model="d.missed_policy" :options="[{value:'catch_up',label:tr('逐期补记，保留原业务日期')},{value:'latest',label:tr('仅执行最近一期，其他留痕跳过')}]"/></UiField>
 <UiField v-if="d.action_kind==='todo'"><template #label>{{ tr('创建到待办清单') }}</template><UiSelect v-model="d.list_id" required :options="lists.map(x=>({value:x.id,label:x.name}))"/></UiField>
 </div>
 <p class="footnote">{{ tr('夏令时跳过的时刻顺延，重复出现的时刻只执行一次。') }}</p>
 <p v-if="d.repeat==='monthly'" class="footnote"><Repeat2 :size="14"/> {{ tr('按首次日期的日号执行；当月没有这一天时落到月末，下月仍沿用原日号。') }}</p>
 <template v-if="d.action_kind==='salary'"><div class="form-grid"><UiField><template #label>{{ tr('提前几天预填工资') }}</template><UiInput v-model="d.salary_advance_days" type="number" min="0" max="28" required/></UiField><UiField><template #label>{{ tr('工资所属月份') }}</template><UiSelect v-model="d.salary_period_offset" :options="[{value:-1,label:tr('发薪日的上个月')},{value:0,label:tr('发薪日的当月')}]"/></UiField></div><p class="salary-callout">{{ tr('每月按预计发薪日提前生成工资单，只有你核对并确认后才记账。请假、临时补贴和实发差额在当月工资单调整。') }}</p><SalaryFields v-model="salary" :books="books" :accounts="accounts" @preview="salaryPreview=$event" @account-created="load"/></template>
 <template v-if="d.action_kind==='entry'"><div class="section-divider"/><h3 class="inline-heading"><Wallet :size="18"/>{{ tr('账本联动') }}</h3><div class="form-grid">
 <UiField><template #label>{{ tr('账本') }}</template><UiSelect v-model="entry.book_id" required @change="changeBook" :options="books.map(x=>({value:x.id,label:x.name}))"/></UiField><UiField><template #label>{{entry.kind==='income'?tr('收款账户'):tr('扣款账户')}}</template><UiSelect v-model="entry.account_id" required :options="ownedAccounts.map(x=>({value:x.id,label:x.name+' · '+x.currency}))"/></UiField>
 <UiField><template #label>{{ tr('操作') }}</template><UiSelect v-model="entry.kind" :options="[{value:'expense',label:tr('记录支出')},{value:'income',label:tr('记录收入')},{value:'transfer',label:tr('同币种账户转账')}]"/></UiField><UiField><template #label>{{ tr('金额 · {0}', entry.currency) }}</template><UiInput v-model="entry.amount" required inputmode="decimal" placeholder="0.00"/></UiField><UiField v-if="entry.kind==='transfer'"><template #label>{{ tr('转入账户') }}</template><UiSelect v-model="entry.counter_account_id" required :options="targets.map(x=>({value:x.id,label:x.name}))"/></UiField><UiField><template #label>{{ tr('分类') }}</template><UiInput v-model="entry.category" required maxlength="120"/></UiField></div><p v-if="!ownedAccounts.length" class="inline-error">{{ tr('请先到账本添加资金账户，再设置自动记账。') }}</p></template>
 <UiField><template #label>{{ tr('备注') }}</template><UiInput as="textarea" v-model="d.description" maxlength="4000" :placeholder="tr('可填写安排说明，或计划适用情况')"/></UiField>
 <p v-if="schedule && automatic" class="contribution-note">{{ tr('修改后从下一个未来期次生效，已生成的工资单与已执行记录保持原样；失败期次仍按原快照重试。需要变更失败期次时，先跳过，再新建核对后的计划。') }}</p>
 <p v-else-if="automatic" class="contribution-note">{{ tr('保存后启用。若首次时间已过去，将按错过期次规则处理。这里仅更新账本或待办，不会向银行发起划款。') }}</p>
 <div v-if="preview" class="schedule-preview"><h3><Check :size="17"/> {{ tr('计划预览') }}</h3><SalarySummary v-if="preview.amounts" :totals="preview.amounts" :currency="salary.currency" pending/><p class="footnote">{{ tr('以下为规则的前五个时间点，按 {0} 显示。', d.timezone) }}</p><div v-for="(value,index) in preview.occurrences" :key="value" class="preview-date"><Clock3 :size="14"/><span>{{d.action_kind==='salary'?tr('预计发薪：'):''}}{{formatTimestamp(value,d.timezone)}}<small v-if="d.action_kind==='salary'" class="muted"> {{ tr('· 预填 {0}', formatTimestamp(preview.prefill_at[index],d.timezone)) }}</small></span></div></div>
 </div></UiLoadState></div>
 <div class="modal-foot"><UiButton type="button" :disabled="busy||!state.ready" @click="check">{{ d.action_kind==='salary'?tr('预览工资与时间'):tr('预览执行时间') }}</UiButton><UiButton class="primary" :disabled="busy||!state.ready||(d.action_kind==='salary'&&!salaryPreview)">{{busy?tr('正在保存…'):schedule?tr('保存修改'):automatic?tr('保存并启用'):tr('保存日程')}}</UiButton></div>
</UiDialog></div>
</template>
