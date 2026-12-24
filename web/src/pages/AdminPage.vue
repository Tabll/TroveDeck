<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Bot, CreditCard, Database, Globe, Mic, ScanSearch, ShieldCheck, Users } from '@lucide/vue'
import { ui } from '../api'
import { adminSections, activeAdminSection } from '../adminNavigation'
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
const storageStatus = ref<InstanceType<typeof StorageStatus> | null>(null)
</script>

<template>
  <div v-if="!ui.user.admin" class="empty">
    <ShieldCheck :size="30"/><h1>{{ tr('仅管理员可访问') }}</h1>
    <p>{{ tr('系统配置由管理员统一管理。') }}</p>
    <RouterLink to="/settings">{{ tr('返回个人设置') }}</RouterLink>
  </div>
  <div v-else class="admin-workspace">
    <div class="page-heading">
      <div><h1>{{ tr('管理后台') }}</h1></div>
      <span class="admin-scope"><ShieldCheck :size="16"/>{{ tr('系统级设置') }}</span>
    </div>
    <nav class="admin-navigation" :aria-label="tr('管理后台分区')">
      <RouterLink v-for="item in adminSections" :key="item.id" :to="'/admin#' + item.id"
        :aria-current="section === item.id ? 'page' : undefined" :class="{ selected: section === item.id }">
        <component :is="icons[item.id]" :size="20" aria-hidden="true"/>
        <span><strong>{{ item.label }}</strong><small>{{ item.description }}</small></span>
      </RouterLink>
    </nav>
    <MembershipAdmin v-if="section === 'members'"/>
    <BillingAdmin v-else-if="section === 'billing'"/>
    <AssistantSettings v-else-if="section === 'assistant-config'"/>
    <WebToolsSettings v-else-if="section === 'web-tools'"/>
    <SpeechSettings v-else-if="section === 'speech-settings'"/>
    <EmbeddingSettings v-else-if="section === 'embedding-settings'"/>
    <template v-else>
      <StorageSettings @changed="storageStatus?.refresh()"/>
      <StorageStatus ref="storageStatus"/>
    </template>
  </div>
</template>
