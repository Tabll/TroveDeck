<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Bot, CreditCard, Database, Globe, Mic, RefreshCw, ScanSearch, ShieldCheck, Users } from '@lucide/vue'
import { ui } from '../api'
import { adminSections, activeAdminSection } from '../adminNavigation'
import SettingsLayout from '../components/SettingsLayout.vue'
import BillingAdmin from '../components/BillingAdmin.vue'
import MembershipAdmin from '../components/MembershipAdmin.vue'
import AssistantSettings from '../components/AssistantSettings.vue'
import SpeechSettings from '../components/SpeechSettings.vue'
import WebToolsSettings from '../components/WebToolsSettings.vue'
import EmbeddingSettings from '../components/EmbeddingSettings.vue'
import StorageSettings from '../components/StorageSettings.vue'
import StorageStatus from '../components/StorageStatus.vue'

const route = useRoute()
const section = computed(() => activeAdminSection(route.hash))
const icons = { members: Users, billing: CreditCard, 'assistant-config': Bot, 'speech-settings': Mic, 'web-tools': Globe, 'embedding-settings': ScanSearch, 'storage-config': Database }
const sections = computed(() => adminSections.map(item => ({
  ...item,
  icon: icons[item.id],
  divider: item.id === 'assistant-config' || item.id === 'embedding-settings',
})))
// These sections expose the same read action as their desktop heading.
const refreshable = ref<{ reload: () => Promise<void>; busy: boolean; state: { pending: boolean } } | null>(null)
const storageStatus = ref<InstanceType<typeof StorageStatus> | null>(null)
</script>

<template>
  <div v-if="!ui.user.admin" class="empty">
    <ShieldCheck :size="30"/><h1>{{ tr('仅管理员可访问') }}</h1>
    <p>{{ tr('系统配置由管理员统一管理。') }}</p>
    <RouterLink to="/settings">{{ tr('返回个人设置') }}</RouterLink>
  </div>
  <SettingsLayout v-else class="admin-workspace" :title="tr('管理后台')" :navigation-label="tr('管理后台分区')"
    :sections="sections" :section="section">
    <template #actions>
      <span class="admin-scope"><ShieldCheck :size="16" aria-hidden="true"/>{{ tr('系统级设置') }}</span>
    </template>
    <template #mobile-actions>
      <UiButton v-if="refreshable" type="button" class="icon-button" :aria-label="tr('刷新')"
        :disabled="refreshable.busy || refreshable.state.pending" @click="refreshable.reload()">
        <RefreshCw :size="18" aria-hidden="true"/>
      </UiButton>
    </template>
    <MembershipAdmin ref="refreshable" v-if="section === 'members'"/>
    <BillingAdmin ref="refreshable" v-else-if="section === 'billing'"/>
    <AssistantSettings v-else-if="section === 'assistant-config'"/>
    <WebToolsSettings ref="refreshable" v-else-if="section === 'web-tools'"/>
    <SpeechSettings ref="refreshable" v-else-if="section === 'speech-settings'"/>
    <EmbeddingSettings v-else-if="section === 'embedding-settings'"/>
    <template v-else>
      <StorageSettings @changed="storageStatus?.refresh()"/>
      <StorageStatus ref="storageStatus"/>
    </template>
  </SettingsLayout>
</template>
