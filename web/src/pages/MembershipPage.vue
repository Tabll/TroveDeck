<script setup lang="ts">
import { tr } from '../i18n.ts'
import { onMounted, ref } from 'vue'
import { ArrowUpRight, Crown, RefreshCw } from '@lucide/vue'
import { api, dateText, ui } from '../api'
import { bytes, quantity, planName, planDescription } from '../membership'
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
 <div class="page-heading"><div><h1>{{ tr('会员与用量') }}</h1></div><UiButton :aria-label="tr('刷新会员用量')" @click="load"><RefreshCw :size="17"/>{{ tr('刷新') }}</UiButton></div>
 <UiLoadState :state="state" @retry="load"><template v-if="data">
 <section class="member-banner"><div class="member-emblem"><Crown :size="28"/></div><div><span class="eyebrow">{{ tr('当前权益') }}</span><h2>{{planName(data.entitlement.plan, data.entitlement.kind)}}</h2><p v-if="data.entitlement.kind==='vip'">{{ tr('有效期至 {0}', dateText(data.entitlement.expires_at)) }}</p><p v-else-if="data.entitlement.kind==='legacy'">{{ tr('保留原有账户权益 · 管理员可按需调整') }}</p><p v-else>{{data.entitlement.expired?tr('VIP 已到期，现使用免费套餐。'):tr('免费开始，按需扩展。')}}</p></div><RouterLink v-if="ui.user.admin" class="ui-button" to="/admin">{{ tr('管理套餐与用户') }}<ArrowUpRight :size="16"/></RouterLink><span v-else class="badge">{{ tr('开通或续期请联系管理员') }}</span></section>
 <MemberUsage :value="data"/>
 <BillingPanel/>
 <p v-if="data.tokens.unresolved" class="notice warning">{{ tr('有 {0} 次调用正在执行或等待核对。预占会占用额度；供应商未报告的用量不会按零处理。', data.tokens.unresolved) }}</p>
 <div class="section-label"><h2>{{ tr('可用套餐') }}</h2><span class="muted">{{ tr('正式权益由管理员开通；支付正在沙盒验收') }}</span></div>
 <div class="plan-grid"><section v-for="plan in data.plans" :key="plan.id" class="panel plan-card"><span class="eyebrow">{{plan.kind==='free'?'FREE':'VIP'}}</span><h3>{{planName(plan)}}</h3><p class="muted">{{planDescription(plan)||tr('为你的知识工作提供更多空间。')}}</p><div class="plan-primary">{{quantity(plan.limits.token_limit)}} <small>{{ tr('Token / {0} 天', plan.limits.cycle_days) }}</small></div><ul><li>{{ tr('{0} 次搜索 · {1} 次抓取 / 周期', quantity(plan.limits.web_search_limit===undefined?0:plan.limits.web_search_limit), quantity(plan.limits.web_fetch_limit===undefined?0:plan.limits.web_fetch_limit)) }}</li><li>{{ tr('{0} 文档空间', bytes(plan.limits.storage_bytes)) }}</li><li>{{ tr('{0} 助手附件', bytes(plan.limits.assistant_storage_bytes)) }}</li><li>{{ tr('{0} 篇文档 · {1} 个资料库', quantity(plan.limits.document_limit), quantity(plan.limits.library_limit)) }}</li><li>{{ tr('单文件 {0}', bytes(plan.limits.file_bytes)) }}</li><li>{{plan.limits.allowed_models===null?tr('全部已启用的助手模型'):tr('{0} 个指定助手模型', plan.limits.allowed_models.length)}}</li></ul><span v-if="data.entitlement.plan.id===plan.id" class="badge">{{ tr('当前套餐') }}</span></section></div>
 <div class="section-label"><h2>{{ tr('模型调用记录') }}</h2><span class="muted">{{ tr('共 {0} 次', usage.total) }}</span></div><section class="panel"><UsageTable :items="usage.items"/><div v-if="usage.total>50" class="panel-body toolbar"><UiButton :disabled="offset===0" @click="page(-50)">{{ tr('上一页') }}</UiButton><span>{{offset+1}}–{{Math.min(offset+50,usage.total)}}</span><UiButton :disabled="offset+50>=usage.total" @click="page(50)">{{ tr('下一页') }}</UiButton></div></section>
 <WebUsageList/>
 <SpeechUsageList/>
 <p class="footnote">{{ tr('联网按非空成功结果计次，管理测试单列，未知结果保留预占。Token 按供应商报告的输入与输出总量结算，本地检索模型暂不扣 Token。空间包含保留的文档版本及图片，彻底删除完成后释放。套餐变更或超额不会自动删除已有资料。') }}</p>
 </template></UiLoadState>
</template>
