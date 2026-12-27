<script setup lang="ts">
import { tr } from '../i18n.ts'
import { onMounted, ref } from 'vue'
import { ArrowUpRight, CreditCard, RefreshCw, ShieldCheck } from '@lucide/vue'
import { api, attempt, dateText, moneyText } from '../api'
import { billingLabel, sandboxDestination } from '../billing'
import { membershipMutation } from '../membershipApi'
import { useReadState } from '../readState'
const {state,run}=useReadState(),data=ref<any>(null),busy=ref(false),selected=ref<any>(null),offset=ref(0)
async function load(){await run(()=>api('billing?offset='+offset.value),value=>{data.value=value})}
async function act(path:string,body:object={}){busy.value=true;await attempt(async()=>{const result=await membershipMutation(path,body);await load();return result});busy.value=false}
async function openOrder(id:string){busy.value=true;await attempt(async()=>{const row=await api('billing/orders/'+id);const url=sandboxDestination(row.checkout_url);if(!url)throw new Error(tr('订单暂未就绪，请先核对状态。'));window.location.assign(url)});busy.value=false}
async function checkout(){if(busy.value)return;busy.value=true;await attempt(async()=>{const row=await membershipMutation('billing/checkout',{product_id:selected.value.id});selected.value=null;await load();if(row.state==='ready')await openOrder(row.id)});busy.value=false}
async function portal(id:string){busy.value=true;await attempt(async()=>{const result=await membershipMutation('billing/subscriptions/'+id+'/portal',{});const url=sandboxDestination(result.url);if(!url)throw new Error(tr('管理地址无效'));window.location.assign(url)});busy.value=false}
onMounted(load)
</script>
<template>
 <section class="panel billing-panel" :aria-label="tr('订阅与账单')"><div class="panel-head"><h2><CreditCard :size="18" aria-hidden="true"/>{{ tr('订阅与账单') }}</h2><UiButton type="button" class="icon-button" :aria-label="tr('刷新账单')" :disabled="busy || state.pending" @click="load"><RefreshCw :size="17" aria-hidden="true"/></UiButton></div>
 <UiLoadState :state="state" @retry="load"><div v-if="data" class="panel-body form-stack">
  <div class="billing-notice"><ShieldCheck :size="19"/><div><strong>{{ tr('真实收款尚未开启') }}</strong><p>{{data.sandbox_enabled?tr('此账户已开启沙盒测试。测试订单、续订和退款单独记录，不增加正式付费权益。'):tr('当前可使用免费或管理员已授予的套餐。支付服务仍在沙盒验收阶段。')}}</p></div></div>
  <div v-if="data.products.length" class="billing-products"><article v-for="p in data.products" :key="p.id"><span class="eyebrow">{{ tr('{0} · 沙盒', p.provider==='apple'?'APPLE':tr('网页')) }}</span><h3>{{p.name}}</h3><p>{{moneyText(p.amount,p.currency)}} / {{p.months===12?tr('年'):tr('月')}}</p><small>{{ tr('额度{0}重置', p.quota_mode==='month'?tr('按订阅起始日逐月'):tr('每 {0} 天', p.snapshot.limits.cycle_days)) }}</small><UiButton v-if="p.provider==='paddle'" :disabled="busy" @click="selected=p">{{ tr('测试开通') }}<ArrowUpRight :size="15"/></UiButton><p v-else class="footnote">{{ tr('请在 iOS 客户端打开「订阅与账单」，以 Apple 显示的价格为准。') }}</p></article></div>
  <div v-for="sub in data.subscriptions" :key="sub.id" class="billing-record"><div><strong>{{sub.snapshot.plan.name}}</strong><span class="badge">{{ tr('沙盒 · {0}', billingLabel(sub.status)) }}</span><p>{{sub.provider==='apple'?'Apple':tr('网页')}} · {{sub.auto_renew===false?tr('续订已关闭'):sub.auto_renew?tr('自动续订'):tr('续订状态待核对')}}</p><small>{{ tr('{0} 至 {1}', dateText(sub.period_start), dateText(sub.period_end)) }}</small><p v-if="sub.grace_end">{{ tr('宽限期至 {0}', dateText(sub.grace_end)) }}</p><p v-if="sub.last_error" class="inline-error">{{ tr('上次核对未完成：{0}', sub.last_error) }}</p></div><div class="toolbar"><UiButton :disabled="busy||!data.sandbox_enabled" @click="act('billing/subscriptions/'+sub.id+'/refresh')">{{ tr('核对状态') }}</UiButton><UiButton :disabled="busy||!data.sandbox_enabled" @click="portal(sub.id)">{{ tr('管理续订') }}</UiButton></div></div>
  <template v-if="data.orders.length"><h3>{{ tr('最近订单') }}</h3><div v-for="order in data.orders" :key="order.id" class="billing-record"><div><strong>{{order.snapshot.name}}</strong><span class="badge">{{billingLabel(order.state)}}</span><p>{{dateText(order.created_at)}}</p><small class="billing-id">{{order.id}}</small></div><div class="toolbar"><UiButton v-if="order.state==='ready'&&data.sandbox_enabled" :disabled="busy" @click="openOrder(order.id)">{{ tr('继续沙盒支付') }}</UiButton><UiButton v-if="data.sandbox_enabled" :disabled="busy" @click="act('billing/orders/'+order.id+'/refresh')">{{ tr('核对') }}</UiButton></div></div></template>
  <template v-if="data.transactions.length"><h3>{{ tr('交易记录') }}</h3><div v-for="tx in data.transactions" :key="tx.id" class="billing-record"><div><strong>{{moneyText(tx.amount,tx.currency)}}</strong><span class="badge">{{billingLabel(tx.state)}}</span><p>{{tx.provider==='apple'?'Apple':tr('网页')}} · {{dateText(tx.created_at)}}</p><small v-if="Number(tx.refunded_amount)">{{ tr('退款 {0}', moneyText(tx.refunded_amount,tx.currency)) }}</small><small class="billing-id">{{tx.external_id}}</small></div><small>{{ tr('沙盒') }}</small></div><div v-if="data.total>50" class="toolbar billing-pagination"><UiButton :disabled="offset===0" @click="offset-=50;load()">{{ tr('上一页') }}</UiButton><span>{{offset+1}}–{{Math.min(offset+50,data.total)}} / {{data.total}}</span><UiButton :disabled="offset+50>=data.total" @click="offset+=50;load()">{{ tr('下一页') }}</UiButton></div></template>
  <p v-else class="muted">{{ tr('尚无交易记录。') }}</p><p class="footnote">{{ tr('取消续订不会立即结束已确认的订阅期限。支付页面返回成功后，仍以服务器验签和渠道核对结果为准。退款从原购买渠道申请。') }}</p>
 </div></UiLoadState></section>
 <div v-if="selected" class="modal-backdrop"><UiDialog :aria-label="tr('确认沙盒订阅')"><div class="modal-head"><h2>{{ tr('测试开通 {0}', selected.name) }}</h2></div><div class="modal-body form-stack"><p>{{ tr('{0} / {1}，自动续订。最终测试金额以渠道结算页为准。', moneyText(selected.amount,selected.currency), selected.months===12?tr('年'):tr('月')) }}</p><p>{{ tr('将跳转到 Paddle 沙盒收银台，请仅使用渠道提供的测试卡，不要输入真实银行卡。') }}</p><p class="footnote">{{ tr('此操作仅用于测试，不开通正式付费权益。') }}</p></div><div class="modal-foot"><UiButton :disabled="busy" @click="selected=null">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy" @click="checkout">{{ tr('进入沙盒支付') }}</UiButton></div></UiDialog></div>
</template>
<style scoped>
.billing-panel { overflow-wrap: anywhere }
.billing-panel h3 { font-size: 15px; line-height: 1.5 }
.billing-panel .form-stack > h3 { padding-top: 12px }
.billing-panel .toolbar { margin: 0; gap: 8px }
.billing-notice {
  display: flex;
  gap: 10px;
  padding: 16px;
  background: var(--surface-soft);
  border-radius: var(--radius-control);
  font-size: 13px;
  line-height: 1.6;
}
.billing-notice svg { flex: none; color: var(--accent); margin-top: 1px }
.billing-notice p { margin: 4px 0 0; color: var(--text-secondary) }
.billing-products { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr)); gap: 12px }
.billing-products article {
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.billing-products :is(h3, p, .eyebrow) { margin: 0 }
.billing-products .ui-button { margin-top: auto }
.billing-record {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 4px 0 16px;
  border-bottom: 1px solid var(--border);
  font-size: 14px;
  line-height: 1.6;
}
.billing-record > div:first-child { min-width: 0; flex: 1 }
.billing-record .toolbar { justify-content: flex-end; max-width: 50% }
.billing-record .ui-button { max-width: 100%; white-space: normal }
.billing-record strong { margin-right: 10px }
.billing-record p { margin: 4px 0; color: var(--text-secondary) }
.billing-record .badge { white-space: normal; font-size: 11px }
.billing-record small, .billing-products small { font-size: 12px; line-height: 1.6; color: var(--muted) }
.billing-id { display: block }
.billing-pagination { justify-content: flex-end; color: var(--muted); font-size: 12px }
@container settings-panel (max-width: 600px) {
  .billing-record { align-items: flex-start; flex-direction: column }
  .billing-record .toolbar { justify-content: flex-start; width: 100%; max-width: none }
  .billing-record .toolbar:empty { display: none }
  .billing-record .ui-button, .billing-pagination .ui-button { flex: 1 0 auto }
}
@container settings-panel (max-width: 405px) {
  .billing-pagination span { order: -1; flex-basis: 100% }
}
</style>
