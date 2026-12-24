<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { ArrowDownLeft } from '@lucide/vue'
import { moneyText } from '../../api'
import { benefitLabels } from '../../payroll'
defineProps<{ totals: any; currency: string; pending?: boolean }>()
</script>
<template>
<section class="salary-summary" :aria-label="tr('工资金额预览')"><div class="salary-net"><div><span class="eyebrow">{{pending ? 'READY FOR YOUR REVIEW' : 'PAYSLIP'}}</span><h3>{{pending ? tr('待核对实发工资') : tr('实发工资')}}</h3><strong>{{moneyText(totals.net_amount,currency)}}</strong></div><span class="salary-net-icon"><ArrowDownLeft :size="26"/></span></div>
<div class="salary-equation"><span>{{ tr('应发') }} <b>{{moneyText(totals.gross_amount,currency)}}</b></span><span>{{ tr('个人缴纳') }} <b>− {{totals.employee_amount}}</b></span><span>{{ tr('其他扣款') }} <b>− {{totals.deductions}}</b></span><span>{{ tr('个税') }} <b>− {{totals.tax}}</b></span></div>
<div class="salary-summary-detail"><span>{{ tr('按明细计算的实发') }}</span><b>{{moneyText(totals.calculated_net,currency)}}</b></div><div v-if="!/^0(?:\.0+)?$/.test(totals.adjustment)" class="salary-summary-detail salary-adjustment"><span>{{ tr('实发调差') }}</span><b>{{moneyText(totals.adjustment,currency)}}</b></div>
<div v-if="totals.benefits.length" class="salary-benefit-summary"><div v-for="b in totals.benefits" :key="b.kind"><strong>{{benefitLabels[b.kind]}}</strong><span>{{ tr('个人 {0} · 单位 {1}', b.employee_amount, b.employer_amount) }}</span><small>{{ tr('入个人账户：个人 {0} ＋ 单位 {1}', b.employee_credit, b.employer_credit) }}</small></div></div>
<div class="salary-summary-detail"><span>{{ tr('社保 / 公积金账户增加') }}</span><b>{{moneyText(totals.credited_amount,currency)}}</b></div>
<p class="footnote">{{ tr('{0}收款账户增加实发工资，社保与公积金直接分配入账。账本收入合计 {1}，不会再次从银行卡扣除缴纳。', pending?tr('确认后，'):'', moneyText(totals.ledger_income,currency)) }}</p>
</section>
</template>
