<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ArrowUpRight, Crown, RefreshCw } from '@lucide/vue'
import { api, dateText, ui } from '../api'
import { bytes, quantity } from '../membership'
import { useReadState } from '../readState'
import BillingPanel from '../components/BillingPanel.vue'
import MemberUsage from '../components/MemberUsage.vue'
import SpeechUsageList from '../components/SpeechUsageList.vue'
import WebUsageList from '../components/WebUsageList.vue'
import UsageTable from '../components/UsageTable.vue'
const {state,run}=useReadState(), data=ref<any>(null), usage=ref<any>({items:[],total:0}),offset=ref(0)
async function load(){await run(()=>Promise.all([api('membership'),api('membership/usage?offset='+offset.value)]),([member,rows])=>{data.value=member;usage.value=rows})}
async function page(step:number){offset.value+=step;await load()}
onMounted(load)
</script>
<template>
 <div class="page-heading"><div><span class="eyebrow">MEMBERSHIP</span><h1>会员与用量</h1><p>了解你的权益，掌握每一份用量。</p></div><UiButton aria-label="刷新会员用量" @click="load"><RefreshCw :size="17"/>刷新</UiButton></div>
 <UiLoadState :state="state" @retry="load"><template v-if="data">
 <section class="member-banner"><div class="member-emblem"><Crown :size="28"/></div><div><span class="eyebrow">当前权益</span><h2>{{data.entitlement.plan.name}}</h2><p v-if="data.entitlement.kind==='vip'">有效期至 {{dateText(data.entitlement.expires_at)}}</p><p v-else-if="data.entitlement.kind==='legacy'">保留原有账户权益 · 管理员可按需调整</p><p v-else>{{data.entitlement.expired?'VIP 已到期，现使用免费套餐。':'免费开始，按需扩展。'}}</p></div><RouterLink v-if="ui.user.admin" class="ui-button" to="/admin">管理套餐与用户<ArrowUpRight :size="16"/></RouterLink><span v-else class="badge">开通或续期请联系管理员</span></section>
 <MemberUsage :value="data"/>
 <BillingPanel/>
 <p v-if="data.tokens.unresolved" class="notice warning">有 {{data.tokens.unresolved}} 次调用正在执行或等待核对。预占会占用额度；供应商未报告的用量不会按零处理。</p>
 <div class="section-label"><h2>可用套餐</h2><span class="muted">正式权益由管理员开通；支付正在沙盒验收</span></div>
 <div class="plan-grid"><section v-for="plan in data.plans" :key="plan.id" class="panel plan-card"><span class="eyebrow">{{plan.kind==='free'?'FREE':'VIP'}}</span><h3>{{plan.name}}</h3><p class="muted">{{plan.description||'为你的知识工作提供更多空间。'}}</p><div class="plan-primary">{{quantity(plan.limits.token_limit)}} <small>Token / {{plan.limits.cycle_days}} 天</small></div><ul><li>{{quantity(plan.limits.web_search_limit===undefined?0:plan.limits.web_search_limit)}} 次搜索 · {{quantity(plan.limits.web_fetch_limit===undefined?0:plan.limits.web_fetch_limit)}} 次抓取 / 周期</li><li>{{bytes(plan.limits.storage_bytes)}} 文档空间</li><li>{{bytes(plan.limits.assistant_storage_bytes)}} 助手附件</li><li>{{quantity(plan.limits.document_limit)}} 篇文档 · {{quantity(plan.limits.library_limit)}} 个资料库</li><li>单文件 {{bytes(plan.limits.file_bytes)}}</li><li>{{plan.limits.allowed_models===null?'全部已启用的助手模型':`${plan.limits.allowed_models.length} 个指定助手模型`}}</li></ul><span v-if="data.entitlement.plan.id===plan.id" class="badge">当前套餐</span></section></div>
 <div class="section-label"><h2>模型调用记录</h2><span class="muted">共 {{usage.total}} 次</span></div><section class="panel"><UsageTable :items="usage.items"/><div v-if="usage.total>50" class="panel-body toolbar"><UiButton :disabled="offset===0" @click="page(-50)">上一页</UiButton><span>{{offset+1}}–{{Math.min(offset+50,usage.total)}}</span><UiButton :disabled="offset+50>=usage.total" @click="page(50)">下一页</UiButton></div></section>
 <WebUsageList/>
 <SpeechUsageList/>
 <p class="footnote">联网按非空成功结果计次，管理测试单列，未知结果保留预占。Token 按供应商报告的输入与输出总量结算，本地检索模型暂不扣 Token。空间包含保留的文档版本及图片，彻底删除完成后释放。套餐变更或超额不会自动删除已有资料。</p>
 </template></UiLoadState>
</template>
