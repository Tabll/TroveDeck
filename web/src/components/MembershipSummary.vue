<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ArrowUpRight, ChartPie, Check, Crown, RefreshCw, TriangleAlert } from '@lucide/vue'
import { api, dateText, ui } from '../api'
import { tr } from '../i18n'
import { bytes, planDescription, planName, quantity } from '../membership'
import { durationText } from '../speech'
import { useReadState } from '../readState'
import MemberUsage from './MemberUsage.vue'

defineProps<{ plans: boolean }>()
const { state, run } = useReadState()
const data = ref<any>(null)

// The same response includes the current grant and the catalog. Keep them in sync.
async function load() {
  await run(() => api('membership'), value => { data.value = value })
}
onMounted(load)
</script>

<template>
  <UiLoadState :state="state" @retry="load">
    <template v-if="data">
      <template v-if="!plans">
        <section class="panel member-banner">
          <div class="member-emblem"><Crown :size="24" aria-hidden="true"/></div>
          <div class="member-benefits">
            <span class="eyebrow">{{ tr('当前权益') }}</span>
            <h2>{{ planName(data.entitlement.plan, data.entitlement.kind) }}</h2>
            <p v-if="data.entitlement.kind === 'vip'">{{ tr('有效期至 {0}', dateText(data.entitlement.expires_at)) }}</p>
            <p v-else-if="data.entitlement.kind === 'legacy'">{{ tr('保留原有账户权益 · 管理员可按需调整') }}</p>
            <p v-else>{{ data.entitlement.expired ? tr('VIP 已到期，现使用免费套餐。') : tr('免费开始，按需扩展。') }}</p>
          </div>
          <RouterLink v-if="ui.user.admin" class="button-link" to="/admin#members">
            {{ tr('管理套餐与用户') }}<ArrowUpRight :size="16" aria-hidden="true"/>
          </RouterLink>
          <span v-else class="muted">{{ tr('开通或续期请联系管理员') }}</span>
        </section>
        <p v-if="data.tokens.unresolved" class="notice warning">
          <TriangleAlert :size="17" aria-hidden="true"/>
          {{ tr('有 {0} 次调用正在执行或等待核对。预占会占用额度；供应商未报告的用量不会按零处理。', data.tokens.unresolved) }}
        </p>
      </template>

      <section class="panel">
        <div class="panel-head">
          <div v-if="plans">
            <h2><Crown :size="18" aria-hidden="true"/>{{ tr('可用套餐') }}</h2>
            <p class="footnote">{{ tr('正式权益由管理员开通；支付正在沙盒验收') }}</p>
          </div>
          <div v-else>
            <h2><ChartPie :size="18" aria-hidden="true"/>{{ tr('用量概览') }}</h2>
            <p class="footnote">{{ tr('每 {0} 天', data.entitlement.limits.cycle_days) }} · {{ tr('下次重置 {0}', dateText(data.entitlement.period_end)) }}</p>
          </div>
          <UiButton type="button" class="icon-button" :disabled="state.pending"
            :aria-label="plans ? tr('刷新可用套餐') : tr('刷新会员用量')" @click="load">
            <RefreshCw :size="17" aria-hidden="true"/>
          </UiButton>
        </div>
        <template v-if="plans">
          <div v-if="data.plans.length" class="panel-body plan-grid">
            <article v-for="plan in data.plans" :key="plan.id" class="plan-card" :class="{ current: data.entitlement.plan.id === plan.id }">
              <div class="plan-kind">
                <span class="eyebrow">{{ plan.kind === 'free' ? 'FREE' : 'VIP' }}</span>
                <span v-if="data.entitlement.plan.id === plan.id" class="badge"><Check :size="14" aria-hidden="true"/>{{ tr('当前套餐') }}</span>
              </div>
              <h3>{{ planName(plan) }}</h3>
              <p class="muted">{{ planDescription(plan) || tr('为你的知识工作提供更多空间。') }}</p>
              <div class="plan-primary">{{ quantity(plan.limits.token_limit) }} <small>{{ tr('Token / {0} 天', plan.limits.cycle_days) }}</small></div>
              <ul>
                <li>{{ tr('{0} 次搜索 · {1} 次抓取 / 周期', quantity(plan.limits.web_search_limit === undefined ? 0 : plan.limits.web_search_limit), quantity(plan.limits.web_fetch_limit === undefined ? 0 : plan.limits.web_fetch_limit)) }}</li>
                <li>{{ tr('语音识别 · {0}', plan.limits.asr_seconds_limit === null ? tr('不限') : durationText(plan.limits.asr_seconds_limit || 0)) }}</li>
                <li>{{ tr('{0} 文档空间', bytes(plan.limits.storage_bytes)) }}</li>
                <li>{{ tr('{0} 助手附件', bytes(plan.limits.assistant_storage_bytes)) }}</li>
                <li>{{ tr('{0} 篇文档 · {1} 个资料库', quantity(plan.limits.document_limit), quantity(plan.limits.library_limit)) }}</li>
                <li>{{ tr('单文件 {0}', bytes(plan.limits.file_bytes)) }}</li>
                <li>{{ plan.limits.allowed_models === null ? tr('全部已启用的助手模型') : tr('{0} 个指定助手模型', plan.limits.allowed_models.length) }}</li>
              </ul>
            </article>
          </div>
          <p v-else class="empty">{{ tr('暂无可用套餐。') }}</p>
        </template>
        <MemberUsage v-else :value="data" overview/>
      </section>
      <p v-if="!plans" class="footnote">{{ tr('联网按非空成功结果计次，管理测试单列，未知结果保留预占。Token 按供应商报告的输入与输出总量结算，本地检索模型暂不扣 Token。空间包含保留的文档版本及图片，彻底删除完成后释放。套餐变更或超额不会自动删除已有资料。') }}</p>
    </template>
  </UiLoadState>
</template>
