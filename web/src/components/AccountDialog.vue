<script setup lang="ts">
import { tr } from '../i18n.ts'
import { reactive, ref } from 'vue'
import { Wallet, X } from '@lucide/vue'
import { attempt, command, today, ui } from '../api'
import { benefitLabels } from '../payroll'
const props = defineProps<{ bookId: string; benefitKind?: string | null; currency?: string }>()
const emit = defineEmits<{ close: []; saved: [account: any] }>()
const busy = ref(false)
const form = reactive({ name: props.benefitKind ? tr('{0}个人账户', benefitLabels[props.benefitKind]) : '', kind: 'asset', currency: props.currency || 'CNY', benefit_kind: props.benefitKind || null, opening_balance: '0', opening_date: today() })
async function save() {
  busy.value = true
  await attempt(async () => {
    const row = await command('finance_create_account', { ...form, kind: form.benefit_kind ? 'asset' : form.kind, book_id: props.bookId })
    ui.message = tr('账户及期初余额已保存；期初余额不计入本期工资或缴纳。')
    emit('saved', { ...row, balance: form.opening_balance })
  })
  busy.value = false
}
</script>
<template>
<Teleport to="body"><div class="modal-backdrop" @click.self="!busy && emit('close')"><UiDialog as="form" class="modal compact-modal" :aria-label="tr('添加账户与期初余额')" @submit.prevent="save">
  <div class="modal-head"><h2>{{benefitKind ? tr('{0}账户', benefitLabels[benefitKind]) : tr('添加资金账户')}}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭账户窗口')" :disabled="busy" @click="emit('close')"><X :size="20"/></UiButton></div>
  <div class="modal-body form-stack"><div class="salary-callout"><Wallet :size="20"/><p>{{ tr('从现在的余额开始。填写启用工资记账前的已有余额，后续每笔入账会在此基础上累计。') }}</p></div>
    <UiField><template #label>{{ tr('账户名称') }}</template><UiInput v-model="form.name" required maxlength="120"/></UiField>
    <div class="form-grid"><UiField><template #label>{{ tr('账户用途') }}</template><UiSelect v-model="form.benefit_kind" :disabled="!!benefitKind" :options="[{value:null,label:tr('普通资金账户')},...Object.entries(benefitLabels).map(([value,label])=>({value,label:tr('{0}个人账户', label)}))]"/></UiField>
      <UiField v-if="!form.benefit_kind"><template #label>{{ tr('类型') }}</template><UiSelect v-model="form.kind" :options="[{value:'asset',label:tr('资产（银行 / 现金 / 支付）')},{value:'liability',label:tr('负债（信用卡）')}]"/></UiField>
      <UiField><template #label>{{ tr('币种') }}</template><UiSelect v-model="form.currency" :disabled="!!currency" :options="['CNY','USD','EUR','GBP','HKD','JPY','SGD','AUD','CAD','CHF','TWD','KWD','KRW'].map(value=>({value,label:value}))"/></UiField>
      <UiField><template #label>{{!form.benefit_kind && form.kind==='liability' ? tr('已有欠款 / 期初欠款') : tr('已有余额 / 期初余额')}}</template><UiInput v-model="form.opening_balance" inputmode="decimal" required placeholder="0.00"/></UiField>
      <UiField><template #label>{{ tr('期初日期') }}</template><UiDatePicker v-model="form.opening_date" required :today="today()"/></UiField></div>
    <p class="footnote">{{ tr('填写个人账户实际余额。历年缴纳总额与当前余额可能不同，不用补录以前的工资。') }}</p>
  </div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="emit('close')">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy">{{ tr('保存账户与余额') }}</UiButton></div>
</UiDialog></div></Teleport>
</template>
