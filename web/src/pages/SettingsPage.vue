<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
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
import '../settings.css'

defineProps<{ layout: Layout }>()
const emit = defineEmits<{ logout: [] }>()
const mark = defineModel<Mark>('mark', { required: true })
const reduced = defineModel<boolean>('reduced', { required: true })
const route = useRoute(), router = useRouter()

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
const active = computed(() => {
  const hash = route.hash === '#recovery-email' ? '#security' : route.hash
  return sections.value.find(item => hash === '#' + item.id) ?? sections.value[0]
})
const options = computed(() => sections.value.map(({ id, label }) => ({ value: id, label })))
const target = (id: string) => ({ path: '/settings', query: route.query, hash: '#' + id })
function selectSection(id: string | number | null) {
  if (typeof id === 'string' && id !== active.value.id) void router.push(target(id))
}

const compact = window.matchMedia('(max-width: 767px)')
const mobile = ref(compact.matches)
const more = ref(false), anchor = ref<HTMLElement>()
function resize() {
  mobile.value = compact.matches
  more.value = false
}
compact.addEventListener('change', resize)
onUnmounted(() => compact.removeEventListener('change', resize))
watch(() => route.hash, () => { more.value = false })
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
  <div class="settings-page">
    <h1 v-if="mobile" class="screen-reader">{{ tr('个人设置') }}</h1>
    <div v-else class="page-heading">
      <h1>{{ tr('个人设置') }}</h1>
      <div class="settings-links">
        <RouterLink class="button-link" to="/membership"><ShieldCheck :size="16"/>{{ tr('会员与用量') }}</RouterLink>
        <RouterLink v-if="ui.user.admin" class="button-link" to="/admin"><LayoutGrid :size="16"/>{{ tr('管理后台') }}</RouterLink>
      </div>
      <UiButton type="button" @click="logout"><LogOut :size="16"/>{{ tr('退出登录') }}</UiButton>
    </div>
    <nav v-if="!mobile" class="settings-nav" :aria-label="tr('设置分类')">
      <RouterLink v-for="item in sections" :key="item.id" :to="target(item.id)" custom v-slot="{ href, navigate }">
        <a :href="href" :class="{ divider: item.divider }" :aria-current="active.id === item.id ? 'page' : undefined" @click="navigate">
          <component :is="item.icon" :size="18" aria-hidden="true"/>{{ item.label }}
        </a>
      </RouterLink>
    </nav>
    <div v-else class="settings-switcher">
      <component :is="active.icon" :size="18" aria-hidden="true"/>
      <UiSelect list-class="settings-options" :aria-label="tr('设置分类')" :model-value="active.id" :options="options" @change="selectSection"/>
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
    </div>
    <section class="settings-content" :aria-label="active.label">
      <template v-if="active.id === 'general'">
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
        <ProfileSettings v-if="active.id === 'profile'"/>
        <AppearanceSettings v-else-if="active.id === 'appearance'"/>
      </KeepAlive>
      <AssistantMemoryPanel v-if="active.id === 'ai-memory'"/>
      <AssistantAttachments v-else-if="active.id === 'assistant-attachments'"/>
      <AssistantSettings v-else-if="active.id === 'personal-mcp'" personal/>
      <McpClientSettings v-else-if="active.id === 'mcp-clients'"/>
      <AccountSecurity v-else-if="active.id === 'security'"/>
      <SettingsActivity v-else-if="active.id === 'activity'"/>
    </section>
  </div>
</template>
