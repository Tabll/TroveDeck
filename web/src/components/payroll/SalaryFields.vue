<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, onScopeDispose, ref, watch } from 'vue'
import { Plus, Trash2, Wallet } from '@lucide/vue'
import { previewQuery } from '../../api'
import { benefitLabels, newBenefit, type SalaryConfig } from '../../payroll'
import AccountDialog from '../AccountDialog.vue'
import SalarySummary from './SalarySummary.vue'
const config = defineModel<SalaryConfig>({ required: true })
const props = defineProps<{ books: any[]; accounts: any[]; actual?: boolean; lockedBook?: boolean }>()
const emit = defineEmits<{ preview: [totals: any | null]; accountCreated: [] }>()
const extraAccounts = ref<any[]>([]), addingAccount = ref<string | null>(null), totals = ref<any>(null), loading = ref(false), error = ref(''), previewAttempt=ref(0)
const accounts = computed(() => [...props.accounts, ...extraAccounts.value.filter(a => !props.accounts.some(b => b.id === a.id))].filter(a => !a.archived && a.book_id === config.value.book_id))
const cash = computed(() => accounts.value.filter(a => a.kind === 'asset' && !a.benefit_kind))
const benefitAccounts = (kind: string) => accounts.value.filter(a => a.kind === 'asset' && a.currency === config.value.currency && a.benefit_kind === kind)
const overrideNet = computed({get:()=>config.value.net_override!==null,set:(enabled:boolean)=>{config.value.net_override=enabled?totals.value?.calculated_net||'':null;if(!enabled)config.value.adjustment_note=''}})
function toggle(kind: string, enabled: boolean) { if (enabled) config.value.benefits.push(newBenefit(kind)); else config.value.benefits = config.value.benefits.filter(b=>b.kind!==kind) }
function changeBook() { config.value.account_id=''; config.value.benefits.forEach(b=>b.credit_account_id=null); extraAccounts.value=[] }
function savedAccount(row: any) { extraAccounts.value.push(row); if (addingAccount.value==='cash') {config.value.account_id=row.id;config.value.currency=row.currency} else { const b=config.value.benefits.find(b=>b.kind===row.benefit_kind);if(b)b.credit_account_id=row.id };addingAccount.value=null;emit('accountCreated') }
watch(()=>config.value.account_id,id=>{const a=accounts.value.find(a=>a.id===id);if(a&&a.currency!==config.value.currency){config.value.currency=a.currency;config.value.benefits.forEach(b=>b.credit_account_id=null)}})
let timer:ReturnType<typeof setTimeout>|undefined, generation=0
watch([()=>JSON.stringify(config.value),previewAttempt],()=>{
  const current=++generation;clearTimeout(timer);totals.value=null;emit('preview',null);error.value=''
  if(!config.value.book_id||!config.value.account_id||config.value.base_salary===''){loading.value=false;return}
  loading.value=true
  timer=setTimeout(async()=>{try{const data=await previewQuery('finance_preview_salary',JSON.parse(JSON.stringify(config.value)));if(current===generation){totals.value=data;emit('preview',data)}}catch(e){if(current===generation)error.value=e instanceof Error?e.message:tr('金额暂时无法计算，请重试')}finally{if(current===generation)loading.value=false}},400)
},{immediate:true})
onScopeDispose(()=>{generation++;clearTimeout(timer)})
</script>
<template>
<div class="salary-fields">
<section class="salary-form-section"><div class="salary-section-heading"><span class="salary-step">01</span><div><h3>{{ tr('工资与收款') }}</h3><p>{{ tr('先填固定部分，每个月仍可单独调整。') }}</p></div></div>
<div class="form-grid"><UiField><template #label>{{ tr('工资所属账本') }}</template><UiSelect v-model="config.book_id" required :disabled="lockedBook" @change="changeBook" :options="books.map(b=>({value:b.id,label:b.name}))"/></UiField>
<UiField><template #label>{{ tr('实发工资收款账户') }}</template><div class="salary-select-action"><UiSelect v-model="config.account_id" required :options="cash.map(a=>({value:a.id,label:a.name+' · '+a.currency}))"/><UiButton type="button" class="icon-button" :aria-label="tr('新增工资收款账户')" :disabled="!config.book_id" @click="addingAccount='cash'"><Plus :size="16"/></UiButton></div></UiField>
<UiField><template #label>{{ tr('基本工资 · {0}', config.currency) }}</template><UiInput v-model="config.base_salary" inputmode="decimal" required placeholder="0.00"/></UiField><UiField><template #label>{{ tr('个人所得税 · {0}', config.currency) }}</template><UiInput v-model="config.tax" inputmode="decimal" required :placeholder="tr('按工资条填写')"/></UiField></div>
<div class="salary-line-groups"><section v-for="group in (['allowances','deductions'] as const)" :key="group" class="salary-line-group"><div class="panel-head plain"><h4>{{group==='allowances'?tr('补贴与其他收入'):tr('请假与其他扣款')}}</h4><UiButton type="button" class="text-button" :disabled="config[group].length>=30" @click="config[group].push({name:'',amount:''})"><Plus :size="14"/>{{group==='allowances'?tr('添加补贴'):tr('添加扣款')}}</UiButton></div>
<p v-if="!config[group].length" class="footnote">{{group==='allowances'?tr('餐补、交通补贴、奖金等，都可以自行命名。'):tr('请假、迟到或其他扣款，按当月实际填写。')}}</p>
<div v-for="(line,index) in config[group]" :key="index" class="salary-line"><UiInput v-model="line.name" :aria-label="tr('{0}名称 {1}', group==='allowances'?tr('补贴'):tr('扣款'), index+1)" required maxlength="80" :placeholder="tr('名称')"/><UiInput v-model="line.amount" :aria-label="tr('{0}金额 {1}', group==='allowances'?tr('补贴'):tr('扣款'), index+1)" inputmode="decimal" required placeholder="0.00"/><UiButton type="button" class="icon-button" :aria-label="tr('删除{0} {1}', group==='allowances'?tr('补贴'):tr('扣款'), index+1)" @click="config[group].splice(index,1)"><Trash2 :size="15"/></UiButton></div></section></div></section>
<section class="salary-form-section"><div class="salary-section-heading"><span class="salary-step">02</span><div><h3>{{ tr('公积金与社保') }}</h3><p>{{ tr('个人缴纳从工资中分配，单位缴纳单独记录。') }}</p></div></div>
<div class="salary-benefit-toggles"><UiCheckbox v-for="(label,kind) in benefitLabels" :key="kind" :model-value="config.benefits.some(b=>b.kind===kind)" @update:model-value="toggle(kind,!!$event)">{{label}}</UiCheckbox></div>
<section v-for="b in config.benefits" :key="b.kind" class="salary-benefit-config"><div class="salary-benefit-title"><h4>{{benefitLabels[b.kind]}}</h4><span class="badge">{{ tr('比例与金额一起留存') }}</span></div><div class="form-grid">
<UiField><template #label>{{ tr('{0}个人基数', benefitLabels[b.kind]) }}</template><UiInput v-model="b.employee_base" inputmode="decimal" required/></UiField><UiField><template #label>{{ tr('{0}个人比例 %', benefitLabels[b.kind]) }}</template><UiInput v-model="b.employee_rate" inputmode="decimal" required/></UiField>
<UiField><template #label>{{ tr('{0}单位基数', benefitLabels[b.kind]) }}</template><UiInput v-model="b.employer_base" inputmode="decimal" required/></UiField><UiField><template #label>{{ tr('{0}单位比例 %', benefitLabels[b.kind]) }}</template><UiInput v-model="b.employer_rate" inputmode="decimal" required/></UiField>
<template v-if="actual"><UiField><template #label>{{ tr('{0}个人实缴（可选）', benefitLabels[b.kind]) }}</template><UiInput :model-value="b.employee_amount_override||''" @update:model-value="b.employee_amount_override=$event||null" inputmode="decimal" :placeholder="tr('留空按基数 × 比例')"/></UiField><UiField><template #label>{{ tr('{0}单位实缴（可选）', benefitLabels[b.kind]) }}</template><UiInput :model-value="b.employer_amount_override||''" @update:model-value="b.employer_amount_override=$event||null" inputmode="decimal" :placeholder="tr('留空按基数 × 比例')"/></UiField></template>
</div><details class="salary-credit-settings" :open="!!b.credit_account_id||b.kind==='provident'"><summary><Wallet :size="15"/>{{ tr('个人账户余额与入账比例') }}</summary><p class="footnote">{{ tr('缴纳总额不等于个人账户余额。填写实际进入个人账户的比例；不入个人账户时填 0。') }}</p><div class="form-grid"><UiField><template #label>{{ tr('{0}个人缴纳入账比例 %', benefitLabels[b.kind]) }}</template><UiInput v-model="b.employee_credit_rate" inputmode="decimal" required/></UiField><UiField><template #label>{{ tr('{0}单位缴纳入账比例 %', benefitLabels[b.kind]) }}</template><UiInput v-model="b.employer_credit_rate" inputmode="decimal" required/></UiField><UiField class="span-2"><template #label>{{ tr('{0}个人资产账户', benefitLabels[b.kind]) }}</template><div class="salary-select-action"><UiSelect v-model="b.credit_account_id" :options="[{value:null,label:tr('不计入个人资产账户')},...benefitAccounts(b.kind).map(a=>({value:a.id,label:a.name+' · '+a.currency}))]"/><UiButton type="button" :disabled="!config.book_id" @click="addingAccount=b.kind"><Plus :size="15"/>{{ tr('设置已有余额') }}</UiButton></div></UiField></div></details>
</section><p class="footnote">{{ tr('缴纳比例、基数、个税和入账比例由你按实际情况填写，系统不预设地区政策。') }}</p></section>
<section class="salary-form-section"><div class="salary-section-heading"><span class="salary-step">03</span><div><h3>{{actual?tr('核对实发工资'):tr('预计实发工资')}}</h3><p>{{actual?tr('和工资条、银行到账金额核对后，再确认入账。'):tr('这里只生成待确认工资，发薪后再核对实际到账。')}}</p></div></div>
<template v-if="actual"><UiCheckbox v-model="overrideNet">{{ tr('手动调整本月实发工资') }}</UiCheckbox><div v-if="overrideNet" class="form-grid salary-override"><UiField><template #label>{{ tr('实际到手金额 · {0}', config.currency) }}</template><UiInput v-model="config.net_override" required inputmode="decimal"/></UiField><UiField><template #label>{{ tr('实发差额说明') }}</template><UiInput v-model="config.adjustment_note" required maxlength="1000" :placeholder="tr('例如：考勤差额、临时补发')"/></UiField></div></template>
<p v-if="loading" class="footnote" role="status">{{ tr('正在计算工资分配…') }}</p><div v-else-if="error" class="salary-preview-error" role="status">{{error}} <UiButton type="button" class="text-button" @click="previewAttempt++">{{ tr('重新计算') }}</UiButton></div><SalarySummary v-else-if="totals" :totals="totals" :currency="config.currency" pending/><p v-else class="footnote">{{ tr('填写收款账户与基本工资后，显示精确的工资分配预览。') }}</p>
<UiField><template #label>{{ tr('工资备注') }}</template><UiInput as="textarea" v-model="config.note" maxlength="4000" :placeholder="tr('记录本月工资或缴纳基数的说明')"/></UiField></section>
</div>
<AccountDialog v-if="addingAccount!==null" :book-id="config.book_id" :benefit-kind="addingAccount==='cash'?null:addingAccount" :currency="addingAccount==='cash'?undefined:config.currency" @close="addingAccount=null" @saved="savedAccount"/>
</template>
