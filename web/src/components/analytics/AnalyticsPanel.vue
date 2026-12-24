<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDownLeft, ArrowRight, ArrowUpRight, ChartNoAxesCombined, CircleHelp, Landmark, RefreshCw, Wallet } from '@lucide/vue'
import { query, today } from '../../api'
import { amountText, comparison, periodRange, rangeDays, shiftDate, type Statistics } from '../../analytics'
import { useReadState } from '../../readState'
import { benefitLabels } from '../../payroll'
import ChartCard from './ChartCard.vue'
import CartesianChart from './CartesianChart.vue'
import DonutChart from './DonutChart.vue'
import RankBars from './RankBars.vue'
import SpendingCalendar from './SpendingCalendar.vue'
import WaterfallChart from './WaterfallChart.vue'
import '../../analytics.css'

const props = defineProps<{ bookId: string; bookCurrency: string; currencies: string[] }>()
const emit = defineEmits<{ drill: [filters: { start: string; end: string; currency: string; account?: string }]; salary: [] }>()
const route = useRoute(), router = useRouter(), { state, run } = useReadState()
const data = ref<Statistics>(), preset = ref('month'), from = ref(''), through = ref(''), currency = ref('CNY')
const categoryKind = ref<'expense' | 'income'>('expense'), granularity = ref('day'), filterError = ref('')
const presets = computed(() => [{ value: 'month', label: tr('本月至今') }, { value: 'previous', label: tr('上月') }, { value: 'quarter', label: tr('近三个月') }, { value: 'year', label: tr('今年至今') }, { value: 'lastyear', label: tr('去年') }, { value: 'custom', label: tr('自定义') }])
const currencyOptions = computed(() => [...new Set([props.bookCurrency, ...props.currencies, 'CNY', 'USD', 'EUR', 'GBP', 'HKD', 'JPY', 'KRW', 'SGD', 'AUD', 'CAD', 'CHF', 'TWD', 'KWD'])].filter(Boolean).sort().map(value => ({ value, label: value })))
const periodLabel = computed(() => data.value ? `${data.value.start_date} — ${shiftDate(data.value.end_date_exclusive, -1)}` : '')
const trend = computed(() => (granularity.value === 'day' ? data.value?.daily : data.value?.monthly) || [])
const flowSeries = computed(() => [{ label: tr('收入'), color: 'var(--chart-sage)' }, { label: tr('净支出'), color: 'var(--chart-amber)' }])
const flowPoints = computed(() => trend.value.map(r => ({ label: r.date, values: [r.income, r.expense] })))
const wealthPoints = computed(() => trend.value.map(r => ({ label: r.date, values: [r.net_worth] })))
const categories = computed(() => data.value?.categories.filter(r => r.kind === categoryKind.value) || [])
const accountRows = computed(() => [...(data.value?.accounts || [])].sort((a, b) => Math.abs(Number(b.balance)) - Math.abs(Number(a.balance))).map(a => ({ id: a.id, name: a.name, amount: a.balance, detail: [a.kind === 'liability' ? tr('负债') : a.benefit_kind ? benefitLabels[a.benefit_kind] : tr('资产'), a.archived ? tr('已归档') : ''].filter(Boolean).join(' · ') })))
const metrics = computed(() => data.value ? [
  { key: 'income' as const, label: tr('期间收入'), icon: ArrowDownLeft, hint: tr('含工资实发与个人资产分配'), color: 'sage' },
  { key: 'expense' as const, label: tr('期间净支出'), icon: ArrowUpRight, hint: tr('发生 {0} · 抵减 {1}', amountText(data.value.totals.spending), amountText(data.value.totals.credits)), color: 'amber' },
  { key: 'net' as const, label: tr('期间结余'), icon: Wallet, hint: tr('收入 − 净支出'), color: 'blue' },
] : [])
const salarySteps = computed(() => {
  const s = data.value?.salary
  return s ? [{ label: tr('应发工资'), value: s.gross_amount, total: true }, { label: tr('个人缴纳'), value: negate(s.employee_amount) }, { label: tr('个税'), value: negate(s.tax) }, { label: tr('其他扣款'), value: negate(s.deductions) }, { label: tr('实发调整'), value: s.adjustment }, { label: tr('实发工资'), value: s.net_amount, total: true }] : []
})
const negate = (s: string) => Number(s) === 0 ? s : '-' + s
const contributionRows = computed(() => data.value?.salary.contributions.map(r => [benefitLabels[r.kind], amountText(r.employee), amountText(r.employer), amountText(r.credited)]) || [])
const contributionPoints = computed(() => data.value?.salary.contributions.map(r => ({ label: benefitLabels[r.kind], values: [r.employee, r.employer, r.credited] })) || [])

function choosePreset() {
  if (preset.value === 'custom') return
  const span = periodRange(preset.value, today()); from.value = span.from; through.value = span.through
  apply()
}
function validFilters() {
  const days = rangeDays(from.value, through.value)
  filterError.value = days < 1 || days > 366 || from.value < '1900-01-01' || !shiftDate(through.value, 1).match(/^\d{4}-/)
    ? tr('请选择有效的开始和结束日期，范围为 1–366 天；结束日期包含当天。') : ''
  return !filterError.value
}
async function apply() {
  if (!validFilters()) return
  const next = { ...route.query, tab: 'statistics', book: props.bookId === '*' ? 'all' : props.bookId, s_period: preset.value, s_from: from.value, s_through: through.value, s_currency: currency.value }
  if (Object.entries(next).every(([k, v]) => route.query[k] === v)) await load()
  else await router.replace({ query: next })
}
async function load() {
  if (!validFilters()) return
  const params = { book_id: props.bookId === '*' ? null : props.bookId, currency: currency.value, start_date: from.value, end_date: shiftDate(through.value, 1) }
  await run(() => query('finance_statistics', params), (result: Statistics) => { data.value = result; granularity.value = result.days > 62 ? 'month' : 'day' })
}
watch(() => [props.bookId, route.query.s_period, route.query.s_from, route.query.s_through, route.query.s_currency], () => {
  preset.value = presets.value.some(p => p.value === route.query.s_period) ? String(route.query.s_period) : 'month'
  const defaultRange = periodRange(preset.value, today())
  from.value = typeof route.query.s_from === 'string' ? route.query.s_from : defaultRange.from
  through.value = typeof route.query.s_through === 'string' ? route.query.s_through : defaultRange.through
  const requested = String(route.query.s_currency || '')
  currency.value = currencyOptions.value.some(c => c.value === requested) ? requested : props.bookCurrency || 'CNY'
  if (!validFilters()) { state.error = filterError.value; return }
  load()
}, { immediate: true })
function drill(date?: string, account?: string) {
  if (!data.value) return
  emit('drill', { start: date || data.value.start_date, end: date ? shiftDate(date, 1) : data.value.end_date_exclusive, currency: data.value.currency, account })
}
</script>
<template>
  <div class="analytics-panel">
    <form class="analytics-filters" @submit.prevent="apply"><UiField><template #label>{{ tr('统计期间') }}</template><UiSelect v-model="preset" :options="presets" @change="choosePreset"/></UiField><UiField><template #label>{{ tr('开始日期') }}</template><UiDatePicker v-model="from" required :today="today()" @change="preset = 'custom'"/></UiField><UiField><template #label>{{ tr('结束日期（含当天）') }}</template><UiDatePicker v-model="through" required :today="today()" @change="preset = 'custom'"/></UiField><UiField><template #label>{{ tr('统计币种') }}</template><UiSelect v-model="currency" :options="currencyOptions"/></UiField><UiButton class="primary" type="submit" :disabled="state.pending"><RefreshCw :size="15"/>{{ tr('更新统计') }}</UiButton></form>
    <p v-if="filterError" class="inline-error" role="alert">{{ filterError }}</p>
    <UiLoadState :state="state" :loading-text="tr('正在汇总完整账本，绘制统计图表…')" @retry="load">
      <template v-if="data">
        <div class="analytics-context"><span>{{ periodLabel }} <b>{{ data.currency }}</b></span><UiButton class="text-button" @click="drill()">{{ tr('查看期间明细') }}<ArrowRight :size="14"/></UiButton></div>
        <div class="analytics-hero"><section class="wealth-summary"><div class="wealth-top"><span>{{ tr('期末净资产') }}</span><Landmark :size="20" :stroke-width="1.5"/></div><strong class="wealth-value">{{ amountText(data.assets.net_worth, data.currency) }}</strong><p>{{ tr('截至 {0} · 含期初余额', shiftDate(data.end_date_exclusive, -1)) }}</p><div class="wealth-breakdown"><div><span>{{ tr('资产总额') }}</span><b>{{ amountText(data.assets.total, data.currency) }}</b></div><div><span>{{ tr('负债余额') }}</span><b>{{ amountText(data.assets.liabilities, data.currency) }}</b></div></div></section><div class="analytics-kpis"><section v-for="m in metrics" :key="m.key" :class="['analytics-kpi', 'kpi-' + m.color]"><div class="kpi-top"><span>{{ m.label }}</span><component :is="m.icon" :size="17"/></div><strong>{{ amountText(data.totals[m.key], data.currency) }}</strong><span class="kpi-comparison">{{ comparison(data.totals[m.key], data.previous[m.key]) }}</span><small>{{ m.hint }}</small></section></div></div>
        <div class="analytics-facts"><span><b>{{ data.record_count }}</b> {{ tr('笔收支记录') }}</span><span><b>{{ data.active_days }}</b> {{ tr('天发生消费') }}</span><span>{{ tr('日均净支出') }} <b>{{ amountText(data.daily_average, data.currency) }}</b></span><span>{{ tr('结余率') }} <b>{{ data.saving_rate === null ? '—' : data.saving_rate + '%' }}</b></span><small>{{ tr('对比等长上期：{0} — {1}', data.previous_start_date, shiftDate(data.previous_end_date_exclusive, -1)) }}</small></div>
        <div v-if="!data.record_count" class="analytics-empty-notice"><ChartNoAxesCombined :size="20"/><div><strong>{{ tr('这段时间还没有已记账的收支') }}</strong><p>{{ tr('可以调整日期，或先记一笔。已有期初余额仍会显示在资产中，待确认工资不计入收入。') }}</p></div></div>

        <div class="analytics-grid">
          <ChartCard class="analytics-wide" :title="tr('收支的节奏')" :subtitle="tr('收入与净支出对照，退款和冲销在发生日抵减')" :columns="[tr('日期'), tr('收入'), tr('净支出'), tr('结余')]" :rows="trend.map(r => [r.date, amountText(r.income), amountText(r.expense), amountText(r.net)])"><template #actions><div class="segmented chart-segment" :aria-label="tr('趋势粒度')"><UiButton :aria-pressed="granularity === 'day'" :class="{ selected: granularity === 'day' }" @click="granularity = 'day'">{{ tr('按日') }}</UiButton><UiButton :aria-pressed="granularity === 'month'" :class="{ selected: granularity === 'month' }" @click="granularity = 'month'">{{ tr('按月') }}</UiButton></div></template><CartesianChart :points="flowPoints" :series="flowSeries" :currency="data.currency" :label="tr('期间收支趋势')" :height="260"/><template #footer><span>{{ tr('收入 {0}', amountText(data.totals.income, data.currency)) }}</span><span>{{ tr('净支出 {0}', amountText(data.totals.expense, data.currency)) }}</span></template></ChartCard>
          <ChartCard :title="tr('钱花在哪里')" :subtitle="tr('构成按正向发生额；抵减与净额见数据表')" :columns="[tr('分类'), tr('发生额'), tr('抵减额'), tr('净额')]" :rows="categories.map(r => [r.name, amountText(r.gross), amountText(r.credits), amountText(r.amount)])"><template #actions><div class="segmented chart-segment" :aria-label="tr('分类类型')"><UiButton :aria-pressed="categoryKind === 'expense'" :class="{ selected: categoryKind === 'expense' }" @click="categoryKind = 'expense'">{{ tr('支出') }}</UiButton><UiButton :aria-pressed="categoryKind === 'income'" :class="{ selected: categoryKind === 'income' }" @click="categoryKind = 'income'">{{ tr('收入') }}</UiButton></div></template><DonutChart :items="data.composition[categoryKind].items" :total="data.composition[categoryKind].total" :currency="data.currency" :label="categoryKind === 'expense' ? tr('支出发生额') : tr('收入发生额')"/></ChartCard>

          <ChartCard class="analytics-wide" :title="tr('资产的轨迹')" :subtitle="tr('期末净资产走势，纵轴自适应；以实际刻度为准')" :columns="[tr('日期'), tr('期末净资产')]" :rows="trend.map(r => [r.date, amountText(r.net_worth)])"><CartesianChart :points="wealthPoints" :series="[{ label: tr('净资产'), color: 'var(--chart-blue)' }]" :currency="data.currency" :label="tr('净资产走势')" mode="line"/><template #footer><span>{{ tr('期初净资产 {0}', amountText(data.assets.opening_net_worth, data.currency)) }}</span><span>{{ tr('期末 {0}', amountText(data.assets.net_worth, data.currency)) }}</span></template></ChartCard>
          <ChartCard :title="tr('账户分布')" :subtitle="tr('期末账户余额，点击查看期间资金记录')" :columns="[tr('账户'), tr('类型'), tr('余额')]" :rows="accountRows.map(r => [r.name, r.detail, amountText(r.amount)])"><RankBars :items="accountRows" :currency="data.currency" interactive @select="drill(undefined, $event)"/><template #footer><span>{{ tr('公积金与社保个人账户余额') }}</span><strong>{{ amountText(data.assets.benefits, data.currency) }}</strong></template></ChartCard>

          <ChartCard :title="tr('消费日历')" :subtitle="tr('颜色越深，当天支出发生额越高；点击日期查看')"><SpendingCalendar :days="data.daily" :currency="data.currency" @select="drill($event)"/></ChartCard>
          <ChartCard :title="tr('常去的地方')" :subtitle="tr('按支出发生额排列的前 8 位商家，含手续费')" :columns="[tr('商家'), tr('发生额'), tr('笔数')]" :rows="data.merchants.map(r => [r.name, amountText(r.amount), r.count])"><RankBars :items="data.merchants.map(r => ({ ...r, detail: tr('{0} 笔记录', r.count) }))" :currency="data.currency"/><template #footer><span>{{ tr('退款、冲销抵减不计入此排行') }}</span></template></ChartCard>

          <div class="analytics-section-heading"><div><span class="eyebrow">SALARY & BENEFITS</span><h3>{{ tr('工资的每一份去向') }}</h3><p>{{ tr('{0} 份有效已确认工资 · 按发薪日期统计', data.salary.count) }}<span v-if="data.salary.pending_count"> {{ tr('· 另有 {0} 份待确认', data.salary.pending_count) }}</span></p></div><UiButton @click="emit('salary')">{{ tr('工资与社保') }}<ArrowRight :size="15"/></UiButton></div>
          <ChartCard :title="tr('从应发到实发')" :subtitle="tr('补贴已含在应发中，个人缴纳从工资分出')" :columns="[tr('项目'), tr('金额')]" :rows="salarySteps.map(r => [r.label, amountText(r.value)])"><template v-if="data.salary.count"><div class="salary-analytics-top"><span>{{ tr('实发工资') }}<strong>{{ amountText(data.salary.net_amount, data.currency) }}</strong></span><small>{{ tr('应发中含补贴') }}<br><b>{{ amountText(data.salary.allowances, data.currency) }}</b></small></div><WaterfallChart :items="salarySteps" :currency="data.currency"/></template><div v-else class="analytics-chart-empty"><Wallet :size="30" :stroke-width="1.3"/><strong>{{ tr('确认工资后，分配一目了然') }}</strong><p>{{ tr('工资预填不会提前计入统计。') }}</p></div><template #footer><span>{{ tr('账本工资收入 = 实发 + 个人资产入账') }}</span><strong>{{ amountText(data.salary.ledger_income, data.currency) }}</strong></template></ChartCard>
          <ChartCard :title="tr('公积金与社保缴纳')" :subtitle="tr('个人缴纳、单位缴纳与进入个人资产账户的金额')" :columns="[tr('项目'), tr('个人'), tr('单位'), tr('个人账户入账')]" :rows="contributionRows"><CartesianChart v-if="contributionPoints.length" :points="contributionPoints" :series="[{ label: tr('个人缴纳'), color: 'var(--chart-sage)' }, { label: tr('单位缴纳'), color: 'var(--chart-blue)' }, { label: tr('个人账户入账'), color: 'var(--chart-amber)' }]" :currency="data.currency" :label="tr('公积金与社保缴纳对比')"/><div v-else class="analytics-chart-empty"><Landmark :size="30" :stroke-width="1.3"/><strong>{{ tr('这里记录每月的积累') }}</strong><p>{{ tr('确认带缴纳配置的工资后自动统计。') }}</p></div><template #footer><span>{{ tr('个人账户入账为个人与单位的划入合计') }}</span><strong>{{ amountText(data.salary.credited_amount, data.currency) }}</strong></template></ChartCard>
        </div>
        <details class="analytics-method"><summary><CircleHelp :size="15"/>{{ tr('了解统计口径') }}</summary><ul><li>{{ tr('全部金额按当前账本和单一币种汇总，不自动换汇。日期采用业务日期；所选结束日期含当天。') }}</li><li>{{ tr('收支取完整正式分录，草稿不计入。转账与信用卡还款本金、期初余额、余额调整不计收支；转账手续费计入支出。') }}</li><li>{{ tr('退款与冲销按实际发生日抵减，因此净支出、收入与结余可以为负。构成、排行及消费热力展示正向发生额，抵减额独立列出。') }}</li><li>{{ tr('净资产为资产余额减负债余额，包含公积金和社保个人账户；不代表全部可支配现金；负债为负数表示溢缴或预存。走势图按所选日/月粒度展示期末余额，未包含所选结束日期以后的分录。') }}</li><li>{{ tr('增幅对比紧邻的等长上期；上期为零或负数时不计算百分比。日均净支出除以所选日历天数；结余率为结余除以收入，收入不大于零时显示横线。') }}</li><li>{{ tr('工资分析仅包含当前有效已确认工资，不含待确认、取消及整单冲销工资。收支趋势仍保留原交易及冲销日期的历史变化。缴纳中的单位统筹部分不会计入个人资产。') }}</li></ul></details>
      </template>
    </UiLoadState>
  </div>
</template>
