<script setup lang="ts">
import { tr, serviceText } from '../../i18n.ts'
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowUpRight, Building2, CalendarClock, FileCheck2, HeartPulse, Plus, ShieldCheck } from '@lucide/vue'
import { moneyText, query, today } from '../../api'
import { benefitLabels, salaryStates } from '../../payroll'
import { useReadState } from '../../readState'
import AccountDialog from '../AccountDialog.vue'
import PlanCard from '../calendar/PlanCard.vue'
import ScheduleDetail from '../calendar/ScheduleDetail.vue'
import ScheduleEditor from '../calendar/ScheduleEditor.vue'
import SalaryDialog from './SalaryDialog.vue'
const props=defineProps<{bookId:string}>(), emit=defineEmits<{changed:[]}>()
const {state,run}=useReadState(),plans=ref<any[]>([]),salaries=ref<any[]>([]),accounts=ref<any[]>([]),stats=ref<any>({totals:[]}),total=ref(0),offset=ref(0),filter=ref('')
const editor=ref(false),salaryEditor=ref(false),salaryId=ref(''),planId=ref(''),accountKind=ref<string|null>(null)
const from=ref(today().slice(0,4)+'-01-01'),until=ref((Number(today().slice(0,4))+1)+'-01-01')
const kinds=[{key:'provident',icon:Building2},{key:'pension',icon:ShieldCheck},{key:'medical',icon:HeartPulse}]
const relevant=computed(()=>plans.value.filter(p=>props.bookId==='*'||p.definition.salary.book_id===props.bookId))
const canCreate=computed(()=>state.ready&&!!props.bookId&&props.bookId!=='*')
async function load(){const book=props.bookId,params={book_id:book==='*'?null:book||null,start_date:from.value,end_date:until.value};await run(async()=>{const[a,b,c,d]=await Promise.all([query('calendar_list_schedules'),query('finance_list_salaries',{...params,state:filter.value||null,limit:20,offset:offset.value}),query('finance_contributions',params),query('finance_list_accounts')]);return{a,b,c,d}},({a,b,c,d})=>{plans.value=a.items.filter((p:any)=>p.action_kind==='salary');salaries.value=b.items;total.value=b.total;stats.value=c;accounts.value=d.items.filter((a:any)=>a.benefit_kind&&(book==='*'||a.book_id===book))})}
async function changed(){await load();emit('changed')}
function createSalary(){salaryId.value='';salaryEditor.value=true}
watch(()=>props.bookId,()=>{offset.value=0;load()});onMounted(load)
</script>
<template>
<section class="payroll-panel"><div class="payroll-heading"><div><span class="eyebrow">EARN · REVIEW · GROW</span><h2>{{ tr('每份收入，都有清晰的去向。') }}</h2><p>{{ tr('工资先预填，发薪后确认。实发、公积金与社保，一次核对。') }}</p></div><div class="toolbar"><UiButton :disabled="!canCreate" @click="editor=true"><CalendarClock :size="16"/>{{ tr('每月自动预填') }}</UiButton><UiButton class="primary" :disabled="!canCreate" @click="createSalary"><Plus :size="16"/>{{ tr('预填工资') }}</UiButton></div></div>
<UiLoadState :state="state" @retry="load"><div class="payroll-filter-bar"><UiField><template #label>{{ tr('发薪开始日期') }}</template><UiDatePicker v-model="from" required :today="today()" @change="offset=0;load()"/></UiField><UiField><template #label>{{ tr('结束日期（不含）') }}</template><UiDatePicker v-model="until" required :today="today()" @change="offset=0;load()"/></UiField><UiField><template #label>{{ tr('工资状态') }}</template><UiSelect v-model="filter" @change="offset=0;load()" :options="[{value:'',label:tr('全部工资')},...Object.entries(salaryStates).map(([value,label])=>({value,label}))]"/></UiField></div>
<section class="panel payroll-list"><div class="panel-head"><h3>{{ tr('我的工资单') }}</h3><span class="count">{{ tr('{0} 份', total) }}</span></div><div v-if="!salaries.length" class="empty"><FileCheck2 :size="32"/><h3>{{filter?tr('没有符合条件的工资'):tr('从一份工资单开始')}}</h3><p>{{ tr('填写固定工资、补贴和缴纳比例，') }}<br>{{ tr('等发薪后核对实发金额，再确认入账。') }}</p><UiButton :disabled="!canCreate" @click="createSalary">{{ tr('预填一笔工资') }}</UiButton></div>
<UiButton v-for="s in salaries" :key="s.id" class="salary-list-row" @click="salaryId=s.id;salaryEditor=true"><span class="salary-row-icon"><FileCheck2 :size="21"/></span><span class="salary-row-main"><strong>{{s.period}} · {{s.title}}</strong><small>{{ tr('发薪 {0}', s.pay_date) }} <span>{{ tr('个人缴纳 {0}', moneyText(s.totals.employee_amount,s.currency)) }}</span></small></span><span class="badge" :class="{orange:s.state==='pending',green:s.state==='confirmed'}">{{salaryStates[s.state]}}</span><span class="salary-row-money"><strong>{{moneyText(s.totals.net_amount,s.currency)}}</strong><small>{{s.state==='pending'?tr('预计实发 · 待核对'):tr('实发工资')}}</small></span><ArrowUpRight :size="16"/></UiButton>
<div v-if="total>20" class="pagination"><UiButton :disabled="offset===0" @click="offset-=20;load()">{{ tr('上一页') }}</UiButton><span>{{offset+1}}–{{Math.min(offset+20,total)}} / {{total}}</span><UiButton :disabled="offset+20>=total" @click="offset+=20;load()">{{ tr('下一页') }}</UiButton></div></section>
<div class="salary-benefits-heading"><div><h3>{{ tr('公积金与社保账户') }}</h3><p class="footnote">{{ tr('已有余额作为期初资产保存，和本期缴纳分开记录。') }}</p></div></div><div class="benefit-grid"><section v-for="kind in kinds" :key="kind.key" class="benefit-card" :class="'benefit-'+kind.key"><div class="benefit-card-top"><span class="plan-icon"><component :is="kind.icon" :size="22"/></span><h3>{{benefitLabels[kind.key]}}</h3></div>
<div v-for="a in accounts.filter(a=>a.benefit_kind===kind.key)" :key="a.id" class="benefit-balance"><small>{{ tr('{0} · 当前余额', a.name) }}</small><strong>{{moneyText(a.balance,a.currency)}}</strong></div><div v-if="!accounts.some(a=>a.benefit_kind===kind.key)" class="benefit-zero"><strong>—</strong><span>{{ tr('还未设置个人账户余额') }}</span></div>
<UiButton class="text-button benefit-add" :disabled="!canCreate" @click="accountKind=kind.key"><Plus :size="14"/>{{accounts.some(a=>a.benefit_kind===kind.key)?tr('添加账户 / 期初余额'):tr('设置已有余额')}}</UiButton>
<div v-for="t in stats.totals.filter((t:any)=>t.kind===kind.key)" :key="t.currency" class="benefit-totals salary-contribution-totals"><div><span>{{ tr('本期个人缴纳') }}</span><b>{{moneyText(t.employee_amount,t.currency)}}</b></div><div><span>{{ tr('本期单位缴纳') }}</span><b>{{moneyText(t.employer_amount,t.currency)}}</b></div><div><span>{{ tr('个人缴纳入账') }}</span><b>{{moneyText(t.employee_credit,t.currency)}}</b></div><div><span>{{ tr('单位缴纳入账') }}</span><b>{{moneyText(t.employer_credit,t.currency)}}</b></div></div><p v-if="!stats.totals.some((t:any)=>t.kind===kind.key)" class="footnote">{{ tr('所选期间尚无已确认缴纳。') }}</p>
</section></div><p class="footnote">{{ tr('{0}。当前余额包含期初及全部已记账分录，不随日期筛选变化。', serviceText(stats.basis)) }}</p>
<section class="payroll-plans"><div class="panel-head plain"><h3>{{ tr('工资预填计划') }}</h3><span class="count">{{ tr('{0} 个', relevant.length) }}</span></div><div v-if="relevant.length" class="plan-grid"><PlanCard v-for="p in relevant" :key="p.id" :item="p" @open="planId=p.id"/></div><div v-else class="salary-plan-empty"><CalendarClock :size="22"/><div><strong>{{ tr('让下个月的工资，提前准备好。') }}</strong><p>{{ tr('按发薪日提前生成待确认工资单，系统不会自动确认入账。') }}</p></div><UiButton :disabled="!canCreate" @click="editor=true">{{ tr('设置每月预填') }}</UiButton></div></section>
</UiLoadState></section>
<SalaryDialog v-if="salaryEditor" :id="salaryId||undefined" :book-id="bookId" @close="salaryEditor=false" @changed="changed"/>
<ScheduleEditor v-if="editor" kind="salary" :book-id="bookId" @close="editor=false" @saved="editor=false;changed()"/>
<ScheduleDetail v-if="planId" :id="planId" @close="planId=''" @changed="changed"/>
<AccountDialog v-if="accountKind" :book-id="bookId" :benefit-kind="accountKind" @close="accountKind=null" @saved="accountKind=null;changed()"/>
</template>
