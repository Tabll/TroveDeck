<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { ChartPie, CreditCard, Crown, Globe, Mic, Sparkles } from '@lucide/vue'
import { tr } from '../i18n'
import SettingsLayout from '../components/SettingsLayout.vue'
import MembershipSummary from '../components/MembershipSummary.vue'
import BillingPanel from '../components/BillingPanel.vue'
import ModelUsageList from '../components/ModelUsageList.vue'
import WebUsageList from '../components/WebUsageList.vue'
import SpeechUsageList from '../components/SpeechUsageList.vue'
import '../membershipPage.css'

const route = useRoute()
const sections = computed(() => [
  { id: 'overview', label: tr('用量概览'), icon: ChartPie },
  { id: 'plans', label: tr('可用套餐'), icon: Crown },
  { id: 'billing', label: tr('订阅与账单'), icon: CreditCard },
  { id: 'models', label: tr('模型调用记录'), icon: Sparkles, divider: true },
  { id: 'web', label: tr('联网调用记录'), icon: Globe },
  { id: 'speech', label: tr('语音识别记录'), icon: Mic },
])
</script>

<template>
  <SettingsLayout class="membership-workspace" :title="tr('会员与用量')" :navigation-label="tr('会员与用量分类')"
    :sections="sections" :section="route.hash.slice(1)" v-slot="{ current }">
    <MembershipSummary v-if="current === 'overview' || current === 'plans'" :plans="current === 'plans'"/>
    <BillingPanel v-else-if="current === 'billing'"/>
    <ModelUsageList v-else-if="current === 'models'"/>
    <WebUsageList v-else-if="current === 'web'"/>
    <SpeechUsageList v-else-if="current === 'speech'"/>
  </SettingsLayout>
</template>
