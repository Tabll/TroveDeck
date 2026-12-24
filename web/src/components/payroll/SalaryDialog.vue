<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, onMounted, reactive, ref } from 'vue'
import { Check, FileCheck2, Save, X } from '@lucide/vue'
import { attempt, command, dateText, moneyText, query, today, ui } from '../../api'
import { yearLabel, monthLabel } from '../../calendarText'
import { benefitLabels, newSalary, salaryStates } from '../../payroll'
import { cloneDefinition } from '../../schedule'
import { useReadState } from '../../readState'
import SalaryFields from './SalaryFields.vue'
import SalarySummary from './SalarySummary.vue'
const props = defineProps<{ id?: string; bookId?: string }>(), emit = defineEmits<{ close: []; changed: [] }>()
const {state,run}=useReadState(), salary=ref<any>(null), books=ref<any[]>([]), accounts=ref<any[]>([]), totals=ref<any>(null), busy=ref(false), changing=ref(false), reason=ref(''), reversalDate=ref(today())
const form=reactive({title:tr('每月工资'),period:today().slice(0,7),pay_date:today(),config:newSalary(props.bookId==='*'?'':props.bookId)})
const editable=computed(()=>!salary.value||salary.value.state==='pending')
const year=computed({get:()=>form.period.slice(0,4),set:(value:string)=>form.period=value+'-'+form.period.slice(5)})
const month=computed({get:()=>form.period.slice(5),set:(value:string)=>form.period=form.period.slice(0,4)+'-'+value})
const payload=computed(()=>({...cloneDefinition(form),salary_id:salary.value?.id||null,expected_version:salary.value?.version||null}))
async function load(){await run(async()=>{const [a,b,c]=await Promise.all([query('finance_list_books'),query('finance_list_accounts'),props.id?query('finance_get_salary',{salary_id:props.id}):Promise.resolve(null)]);return {a,b,c}},({a,b,c})=>{books.value=a.items;accounts.value=b.items;salary.value=c;if(c)Object.assign(form,cloneDefinition({title:c.title,period:c.period,pay_date:c.pay_date,config:c.config}));else if(!form.config.book_id)form.config.book_id=a.items[0]?.id||''})}
async function refreshAccounts(){await attempt(async()=>{accounts.value=(await query('finance_list_accounts')).items});emit('changed')}
async function save(confirm=false){if(busy.value)return;busy.value=true;await attempt(async()=>{const result=await command(confirm?'finance_confirm_salary':'finance_save_salary',payload.value);salary.value=result;ui.message=confirm?tr('工资已确认：实发到账，公积金与社保同步分配。'):tr('工资已保存为待确认，尚未计入任何账户。');emit('changed');if(!confirm)emit('close')});busy.value=false}
async function change(){busy.value=true;await attempt(async()=>{salary.value=await command('finance_change_salary',{salary_id:salary.value.id,expected_version:salary.value.version,operation:salary.value.state==='pending'?'cancel':'reverse',reason:reason.value,business_date:salary.value.state==='confirmed'?reversalDate.value:null});changing.value=false;ui.message=salary.value.state==='canceled'?tr('待确认工资已取消。'):tr('工资与社保分配已整单冲销。');emit('changed')});busy.value=false}
onMounted(load)
</script>
<template>
<div class="modal-backdrop" @click.self="!busy&&emit('close')"><UiDialog as="form" class="modal salary-modal" :aria-label="tr('工资单')" @submit.prevent="save(false)">
<div class="modal-head"><div><span class="eyebrow">YOUR MONTHLY PAYSLIP</span><h2>{{salary?tr('{0}工资', salaryStates[salary.state]):tr('预填一笔工资')}}</h2></div><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭工资单')" :disabled="busy" @click="emit('close')"><X :size="20"/></UiButton></div>
<div class="modal-body"><UiLoadState :state="state" @retry="load"><template v-if="editable"><div class="salary-callout"><FileCheck2 :size="22"/><p>{{ tr('先预填，再核对。确认前可以随时修改，不影响账户余额；每个月的差异留在当月工资单。') }}</p></div>
<div class="form-grid salary-identity"><UiField class="span-2"><template #label>{{ tr('工资名称') }}</template><UiInput v-model="form.title" required maxlength="200" :placeholder="tr('例如：公司工资')"/></UiField><UiField><template #label>{{ tr('工资所属月份') }}</template><div class="salary-period-select"><UiSelect v-model="year" :aria-label="tr('工资所属年份')" :options="Array.from({length:201},(_,i)=>({value:String(2000+i),label:yearLabel(2000+i)}))"/><UiSelect v-model="month" :aria-label="tr('工资所属月份')" :options="Array.from({length:12},(_,i)=>({value:String(i+1).padStart(2,'0'),label:monthLabel(i+1)}))"/></div></UiField><UiField><template #label>{{ tr('发薪 / 入账日期') }}</template><UiDatePicker v-model="form.pay_date" required :today="today()"/></UiField></div>
<SalaryFields v-model="form.config" :books="books" :accounts="accounts" actual :locked-book="!!salary" @preview="totals=$event" @account-created="refreshAccounts"/>
</template><template v-else-if="salary"><div class="salary-receipt-heading"><span class="badge" :class="{green:salary.state==='confirmed'}">{{salaryStates[salary.state]}}</span><h2>{{salary.period}} · {{salary.title}}</h2><p>{{salary.pay_date}} · {{accounts.find(a=>a.id===salary.config.account_id)?.name||tr('收款账户')}}</p></div>
<SalarySummary :totals="salary.totals" :currency="salary.currency"/>
<section class="salary-statement"><h3>{{ tr('工资明细') }}</h3><div class="status-line"><span>{{ tr('基本工资') }}</span><strong>{{moneyText(salary.config.base_salary,salary.currency)}}</strong></div><template v-for="group in ['allowances','deductions']" :key="group"><div v-for="(line,index) in salary.config[group]" :key="group+index" class="status-line"><span>{{line.name}} <small class="muted">{{group==='allowances'?tr('补贴 / 收入'):tr('扣款')}}</small></span><strong>{{moneyText(line.amount,salary.currency)}}</strong></div></template>
<div v-for="b in salary.config.benefits" :key="b.kind" class="salary-rate-record"><h4>{{benefitLabels[b.kind]}}</h4><span>{{ tr('个人基数 {0} × {1}%', b.employee_base, b.employee_rate) }}</span><span>{{ tr('单位基数 {0} × {1}%', b.employer_base, b.employer_rate) }}</span><small v-if="b.employee_amount_override!==null||b.employer_amount_override!==null">{{ tr('实际缴纳已按本月工资条校正，原基数和比例仍保留。') }}</small><small>{{ tr('个人 / 单位缴纳入账比例：{0}% / {1}%', b.employee_credit_rate, b.employer_credit_rate) }}</small></div>
<p v-if="salary.config.adjustment_note" class="details-text">{{ tr('实发差额说明：{0}', salary.config.adjustment_note) }}</p><p v-if="salary.config.note" class="details-text">{{salary.config.note}}</p><p v-if="salary.confirmed_at" class="footnote">{{ tr('确认时间：{0}', dateText(salary.confirmed_at)) }}</p><p v-if="salary.change_reason" class="footnote">{{salary.state==='reversed'?tr('冲销'):tr('取消')}}：{{salary.change_reason}} {{salary.reversal_date?' · '+salary.reversal_date:''}}</p>
<div class="toolbar"><RouterLink v-for="t in salary.transactions" :key="t.id" class="button-link" :to="'/finance?id='+t.id">{{t.kind==='reversal'?tr('查看冲销分录'):tr('查看工资分配分录')}}</RouterLink></div></section>
</template>
<div v-if="changing" class="salary-change-box form-stack"><h3>{{salary.state==='pending'?tr('取消这笔工资'):tr('整单冲销工资')}}</h3><p class="footnote">{{salary.state==='pending'?tr('取消后保留记录且不入账，不影响工资计划的下个月。'):tr('同时撤销实发工资与公积金、社保账户的本次分配，保留原记录；其他期次不受影响。')}}</p><UiField v-if="salary.state==='confirmed'"><template #label>{{ tr('冲销日期') }}</template><UiDatePicker v-model="reversalDate" required :today="today()"/></UiField><UiField><template #label>{{ tr('处理原因') }}</template><UiInput v-model="reason" maxlength="1000"/></UiField><div class="toolbar"><UiButton type="button" :disabled="busy" @click="changing=false">{{ tr('返回') }}</UiButton><UiButton type="button" class="danger" :disabled="busy||!reason.trim()" @click="change">{{salary.state==='pending'?tr('确认取消工资'):tr('确认整单冲销')}}</UiButton></div></div>
</UiLoadState></div>
<div class="modal-foot"><template v-if="state.ready"><UiButton v-if="salary&&['pending','confirmed'].includes(salary.state)" type="button" class="text-button" :disabled="busy" @click="changing=!changing">{{salary.state==='pending'?tr('取消本期工资'):tr('整单冲销')}}</UiButton><UiButton v-if="editable" type="submit" :disabled="busy||!totals"><Save :size="15"/>{{ tr('保存待确认') }}</UiButton><UiButton v-if="salary?.state==='pending'" type="button" class="primary" :disabled="busy||!totals" @click="save(true)"><Check :size="16"/>{{ tr('确认实发并入账') }}</UiButton><UiButton v-else-if="!editable" type="button" class="primary" @click="emit('close')">{{ tr('完成') }}</UiButton></template></div>
</UiDialog></div>
</template>
