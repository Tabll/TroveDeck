<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Brain, Globe, History, LayoutGrid, Link2, LogOut, MoreHorizontal, Palette, Paperclip, Plug, ShieldCheck, SlidersHorizontal, UserRound } from '@lucide/vue'
import type { Layout, Mark } from '../assistantAppearance'
import { api, attempt, ui } from '../api'
import { tr } from '../i18n.ts'
import UiPopover from '../components/ui/UiPopover.vue'
import InterfaceSettings from '../components/InterfaceSettings.vue'
import ProfileSettings from '../components/ProfileSettings.vue'
import AppearanceSettings from '../components/AppearanceSettings.vue'
import AssistantMemoryPanel from '../components/AssistantMemoryPanel.vue'
import AssistantAttachments from '../components/AssistantAttachments.vue'
import AssistantSettings from '../components/AssistantSettings.vue'
import McpClientSettings from '../components/McpClientSettings.vue'
import AccountSecurity from '../components/AccountSecurity.vue'
import SettingsActivity from '../components/SettingsActivity.vue'
import SettingsLayout from '../components/SettingsLayout.vue'

defineProps<{ layout: Layout }>()
const emit = defineEmits<{ logout: [] }>()
const mark = defineModel<Mark>('mark', { required: true })
const reduced = defineModel<boolean>('reduced', { required: true })
const route = useRoute()

// Both navigation controls use the same stable personal URLs and translated labels.
const sections = computed(() => [
  { id: 'general', label: tr('通用设置'), icon: SlidersHorizontal },
  { id: 'profile', label: tr('个人资料'), icon: UserRound },
  { id: 'appearance', label: tr('外观'), icon: Palette },
  { id: 'ai-memory', label: tr('AI 记忆'), icon: Brain, divider: true },
  { id: 'assistant-attachments', label: tr('附件空间'), icon: Paperclip },
  { id: 'personal-mcp', label: tr('外部 MCP'), icon: Plug },
  { id: 'mcp-clients', label: tr('MCP 客户端'), icon: Link2 },
  { id: 'security', label: tr('账户安全'), icon: ShieldCheck, divider: true },
  { id: 'activity', label: tr('最近操作'), icon: History },
])
const section = computed(() => route.hash === '#recovery-email' ? 'security' : route.hash.slice(1))
const more = ref(false), anchor = ref<HTMLElement>()
watch([anchor, () => route.hash], () => { more.value = false })
function logout() {
  more.value = false
  emit('logout')
}

const zones = ['Asia/Shanghai','Asia/Hong_Kong','Asia/Tokyo','Europe/London','America/New_York','America/Los_Angeles','UTC']
const zoneOptions = zones.map(value => ({ value, label: value }))
const zone = ref(ui.user.timezone), saving = ref(false)
// A profile refresh can also update preferences. Do not overwrite an unsaved selection.
watch(() => ui.user?.timezone, (current, previous) => {
  if (current && zone.value === previous) zone.value = current
})
async function preference() {
  if (saving.value) return
  saving.value = true
  const owner = ui.user.user_id
  await attempt(async () => {
    await api('auth/preferences', { method: 'PATCH', body: JSON.stringify({ timezone: zone.value }) })
    const user = await api('auth/me')
    if (ui.user?.user_id !== owner || user.user_id !== owner) return
    ui.user = user
    ui.message = tr('时区已保存。')
  })
  saving.value = false
}
</script>

<template>
  <SettingsLayout :title="tr('个人设置')" :navigation-label="tr('设置分类')" :sections="sections" :section="section">
    <template #actions>
      <div class="settings-links">
        <RouterLink class="button-link" to="/membership"><ShieldCheck :size="16"/>{{ tr('会员与用量') }}</RouterLink>
        <RouterLink v-if="ui.user.admin" class="button-link" to="/admin"><LayoutGrid :size="16"/>{{ tr('管理后台') }}</RouterLink>
      </div>
      <UiButton type="button" @click="logout"><LogOut :size="16"/>{{ tr('退出登录') }}</UiButton>
    </template>
    <template #mobile-actions>
      <button ref="anchor" type="button" class="icon-button" :aria-label="tr('更多账户操作')"
        :aria-expanded="more" :aria-controls="more ? 'account-actions' : undefined" @click="more = !more">
        <MoreHorizontal :size="20"/>
      </button>
      <UiPopover :open="more" :anchor="anchor" :width="208" align="end" focus-panel @close="more = false">
        <div id="account-actions" role="group" :aria-label="tr('更多账户操作')" class="settings-more">
          <RouterLink to="/membership" tabindex="0" data-initial-focus><ShieldCheck :size="17"/>{{ tr('会员与用量') }}</RouterLink>
          <RouterLink v-if="ui.user.admin" to="/admin" tabindex="0"><LayoutGrid :size="17"/>{{ tr('管理后台') }}</RouterLink>
          <UiButton type="button" @click="logout"><LogOut :size="17"/>{{ tr('退出登录') }}</UiButton>
        </div>
      </UiPopover>
    </template>
    <template #default="{ current }">
      <template v-if="current === 'general'">
        <InterfaceSettings :layout="layout" v-model:mark="mark" v-model:reduced="reduced"/>
        <section class="panel">
          <div class="panel-head"><h2><Globe :size="18" aria-hidden="true"/>{{ tr('日期与时间') }}</h2></div>
          <form class="panel-body form-stack" @submit.prevent="preference">
            <UiField>
              <template #label>{{ tr('日期与时间使用的时区') }}</template>
              <UiSelect v-model="zone" :options="zoneOptions" :disabled="saving"/>
            </UiField>
            <p class="footnote">{{ tr('“今天”和“逾期”按照事项时区计算。仅填写日期的待办在当地当天结束后才会逾期。') }}</p>
            <div class="settings-actions">
              <UiButton type="submit" class="primary" :disabled="saving || zone === ui.user.timezone">{{ tr('保存时区') }}</UiButton>
            </div>
          </form>
        </section>
      </template>
      <!-- Only these non-sensitive drafts survive category changes. -->
      <KeepAlive>
        <ProfileSettings v-if="current === 'profile'"/>
        <AppearanceSettings v-else-if="current === 'appearance'"/>
      </KeepAlive>
      <AssistantMemoryPanel v-if="current === 'ai-memory'"/>
      <AssistantAttachments v-else-if="current === 'assistant-attachments'"/>
      <AssistantSettings v-else-if="current === 'personal-mcp'" personal/>
      <McpClientSettings v-else-if="current === 'mcp-clients'"/>
      <AccountSecurity v-else-if="current === 'security'"/>
      <SettingsActivity v-else-if="current === 'activity'"/>
    </template>
  </SettingsLayout>
</template>
