<script setup lang="ts">
import { ArrowDownLeft } from '@lucide/vue'
import { moneyText } from '../../api'
import { benefitLabels } from '../../payroll'
defineProps<{ totals: any; currency: string; pending?: boolean }>()
</script>
<template>
<section class="salary-summary" aria-label="工资金额预览"><div class="salary-net"><div><span class="eyebrow">{{pending ? 'READY FOR YOUR REVIEW' : 'PAYSLIP'}}</span><h3>{{pending ? '待核对实发工资' : '实发工资'}}</h3><strong>{{moneyText(totals.net_amount,currency)}}</strong></div><span class="salary-net-icon"><ArrowDownLeft :size="26"/></span></div>
<div class="salary-equation"><span>应发 <b>{{moneyText(totals.gross_amount,currency)}}</b></span><span>个人缴纳 <b>− {{totals.employee_amount}}</b></span><span>其他扣款 <b>− {{totals.deductions}}</b></span><span>个税 <b>− {{totals.tax}}</b></span></div>
<div class="salary-summary-detail"><span>按明细计算的实发</span><b>{{moneyText(totals.calculated_net,currency)}}</b></div><div v-if="!/^0(?:\.0+)?$/.test(totals.adjustment)" class="salary-summary-detail salary-adjustment"><span>实发调差</span><b>{{moneyText(totals.adjustment,currency)}}</b></div>
<div v-if="totals.benefits.length" class="salary-benefit-summary"><div v-for="b in totals.benefits" :key="b.kind"><strong>{{benefitLabels[b.kind]}}</strong><span>个人 {{b.employee_amount}} · 单位 {{b.employer_amount}}</span><small>入个人账户：个人 {{b.employee_credit}} ＋ 单位 {{b.employer_credit}}</small></div></div>
<div class="salary-summary-detail"><span>社保 / 公积金账户增加</span><b>{{moneyText(totals.credited_amount,currency)}}</b></div>
<p class="footnote">{{pending?'确认后，':''}}收款账户增加实发工资，社保与公积金直接分配入账。账本收入合计 {{moneyText(totals.ledger_income,currency)}}，不会再次从银行卡扣除缴纳。</p>
</section>
</template>
