<script setup lang="ts">
import { language, tr } from './i18n.ts'
import { type Component, computed, defineAsyncComponent, h, nextTick, onMounted, onUnmounted, ref, watch, watchEffect } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronRight, PanelLeftOpen, Search, Settings2, X } from '@lucide/vue'
import { navigation as nav } from './navigation'
import { appearanceFrom, readAppearance, saveAppearance } from './assistantAppearance'
import { defaultThemeColor, resolvedThemeMode, themeTokens } from './theme'
import WorkspaceSidebar from './components/WorkspaceSidebar.vue'
import BackupAlert from './components/BackupAlert.vue'
import WorkspaceTheme from './components/WorkspaceTheme.vue'
import AssistantMark from './components/AssistantMark.vue'
import { api, attempt, dateText, ui } from './api'
import { clearAccountDrafts, flushDraftEditors, localDrafts, onAccountDraftsCleared } from './articleDraftCache'
import { draftFingerprint } from './articleDrafts'
import UserAvatar from './components/UserAvatar.vue'
import { profileName } from './profile'
import PublicHomePage from './pages/PublicHomePage.vue'
import RecoveryPage from './pages/RecoveryPage.vue'
import AssistantPage from './pages/AssistantPage.vue'
import HomePage from './pages/HomePage.vue'
import SearchPage from './pages/SearchPage.vue'

function mobileLabel(item: typeof nav[number]) {
  if (item.path === 'assistant') return language.value === 'en' ? tr('对话') : tr('助手')
  if (item.path === '' && language.value === 'en') return tr('工作台')
  return item.label
}

function loadPage<T extends Component>(loader: () => Promise<{ default: T }>) {
  return defineAsyncComponent({
    loader,
    delay: 180,
    loadingComponent: { inheritAttrs: false, render: () => h('p', { class: 'empty', role: 'status' }, tr('正在打开页面…')) },
    errorComponent: { inheritAttrs: false, render: () => h('div', { class: 'empty', role: 'alert' }, [
      h('p', tr('暂时无法加载页面，请检查网络后重试。')),
      h('button', { class: 'ui-button', onClick: () => window.location.reload() }, tr('重新载入')),
    ]) },
  })
}

const MembershipPage = loadPage(() => import('./pages/MembershipPage.vue'))
const AdminPage = loadPage(() => import('./pages/AdminPage.vue'))
const CalendarPage = loadPage(() => import('./pages/CalendarPage.vue'))
const TodosPage = loadPage(() => import('./pages/TodosPage.vue'))
const FinancePage = loadPage(() => import('./pages/FinancePage.vue'))
const KnowledgePage = loadPage(() => import('./pages/KnowledgePage.vue'))
const SecretsPage = loadPage(() => import('./pages/SecretsPage.vue'))
const SettingsPage = loadPage(() => import('./pages/SettingsPage.vue'))

const route = useRoute(), router = useRouter()
const page = computed(() => String(route.params.page || ''))
watchEffect(() => {
  if (ui.user || page.value === 'recover') document.title = tr('TroveDeck · 个人工作台')
}, { flush: 'post' })
const assistant = ref<InstanceType<typeof AssistantPage>>()
const appearance = ref(appearanceFrom(null))
const narrow = ref(window.innerWidth < 981)
const overlay = ref(false), searching = ref(false)
const inChat = computed(() => page.value === 'assistant')
const floating = computed(() => narrow.value || (inChat.value && appearance.value.layout === 'quiet'))
const pinned = computed(() => !floating.value && !appearance.value.collapsed)
const sidebarVisible = computed(() => pinned.value || overlay.value)
const palette = computed(() => {
  const owner = ui.user
  if (!inChat.value || !owner || (owner.theme_color && owner.theme_color !== defaultThemeColor)) return {}
  const colors = themeTokens({ flow: '#166953', desk: '#405bb5', quiet: '#9c4b29' }[appearance.value.layout],
    resolvedThemeMode(owner.theme_mode, ui.systemDark))
  return Object.fromEntries(['--accent', '--accent-hover', '--accent-pressed', '--on-accent', '--control-focus'].map(key => [key, colors[key]]))
})
function resize() {
  narrow.value = window.innerWidth < 981
}
function toggleSidebar() {
  if (floating.value) overlay.value = !overlay.value
  else appearance.value.collapsed = !appearance.value.collapsed
}
function openSearch() {
  overlay.value = false
  searching.value = true
}
function keyboard(event: KeyboardEvent) {
  if (!ui.user || page.value === 'recover' || event.defaultPrevented || event.isComposing || event.altKey || event.shiftKey) return
  if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'k' || document.querySelector('[role="dialog"], .ui-popover')) return
  if ((event.target as HTMLElement)?.isContentEditable) return
  event.preventDefault()
  openSearch()
}
function createConversation() {
  overlay.value = false
  if (inChat.value) assistant.value?.newConversation()
  else void router.push('/assistant')
}
watch(() => ui.user?.user_id, owner => {
  appearance.value = owner ? readAppearance(owner) : appearanceFrom(null)
  overlay.value = searching.value = false
}, { immediate: true, flush: 'sync' })
watch(appearance, value => { if (ui.user) saveAppearance(ui.user.user_id, value) }, { deep: true })
watch(() => route.fullPath, () => { overlay.value = searching.value = false })
watch(floating, () => { overlay.value = false })
watch(searching, async value => {
  if (value) { await nextTick(); document.querySelector<HTMLInputElement>('.workspace-search input')?.focus() }
})
onMounted(() => { window.addEventListener('resize', resize); window.addEventListener('keydown', keyboard) })
onUnmounted(() => { window.removeEventListener('resize', resize); window.removeEventListener('keydown', keyboard) })
const current = computed(() => nav.find(x => x.path === page.value)?.label || (page.value==='search'?tr('全局搜索'):page.value==='membership'?tr('会员与用量'):page.value==='admin'?tr('管理后台'):tr('个人设置')))
const loading = ref(true)
const now = ref(new Date().toISOString())
const today = computed(() => dateText(now.value))
const clock = window.setInterval(() => { now.value = new Date().toISOString() }, 1000)
onUnmounted(() => window.clearInterval(clock))
const logoutWarning=ref(false),loggingOut=ref(false)
const stopDraftEvents=onAccountDraftsCleared(owner=>{if(ui.user?.user_id===owner){ui.user=null;logoutWarning.value=false}})
onUnmounted(stopDraftEvents)
async function logout(confirmed=false) {
  if(loggingOut.value)return;loggingOut.value=true
  await attempt(async()=>{
    const owner=ui.user?.user_id
    if(!owner)return
    if(!confirmed){
      const saved=await flushDraftEditors()
      let unsynced=!saved
      try{unsynced=unsynced||(await localDrafts(owner)).some(row=>row.pending||row.synced!==draftFingerprint(row.data))}catch{unsynced=true}
      if(unsynced){logoutWarning.value=true;return}
    }
    await api('auth/logout',{method:'POST'});ui.user=null;logoutWarning.value=false
    await clearAccountDrafts(owner);ui.message='';await router.replace('/')
  })
  loggingOut.value=false
}
onMounted(async () => { try { ui.user = await api('auth/me') } catch { /* Public homepage and authentication remain available without a session. */ } loading.value = false })
</script>

<template>
  <div v-if="loading" class="loading-screen"><AssistantMark kind="bloom" active :size="32"/><p>{{ tr('正在打开你的工作台…') }}</p></div>
  <RecoveryPage v-else-if="page==='recover'"/>
  <PublicHomePage v-else-if="!ui.user"/>
  <div v-else :key="ui.user.user_id" class="app-shell" :data-page="page || 'home'" :style="palette"
    :data-motion="appearance.reduced ? 'off' : 'auto'" :data-view="inChat ? appearance.layout : undefined"
    :class="{ 'assistant-shell': inChat, 'document-shell': page === 'knowledge', 'sidebar-pinned': pinned }">
    <WorkspaceSidebar v-if="sidebarVisible" :page="page" :overlay="overlay" :busy="assistant?.locked"
      :recent="assistant?.recent" :current-id="assistant?.currentId" :active-id="assistant?.activeId"
      @close="toggleSidebar" @navigate="overlay = false" @create="createConversation" @search="openSearch"
      @select="id => { overlay = false; assistant?.selectConversation(id) }"
      @history="overlay = false; assistant?.openHistory()" @logout="overlay = false; logout()"/>
    <div class="main-shell">
      <header v-if="!inChat && page !== 'knowledge'" class="topbar">
        <div class="breadcrumb">
          <UiButton v-if="!pinned" class="icon-button" :aria-label="tr('展开侧栏')" :title="tr('展开侧栏')" @click="toggleSidebar"><PanelLeftOpen :size="18"/></UiButton>
          <span>{{ page === 'admin' ? tr('系统管理') : tr('个人空间') }}</span><ChevronRight :size="14"/><strong>{{ current }}</strong>
        </div>
        <div class="topbar-right">
          <span class="date-label">{{ today }}</span>
          <UiButton class="icon-button" :aria-label="tr('全局搜索')" :title="tr('全局搜索')" @click="openSearch"><Search :size="18"/></UiButton>
          <WorkspaceTheme v-if="page !== 'settings'"/>
          <UiButton class="icon-button top-settings" :aria-label="tr('个人设置')" :title="tr('个人设置')" @click="router.push('/settings')"><Settings2 :size="18"/></UiButton>
          <UiButton class="profile-shortcut" :aria-label="profileName(ui.user) + tr('：编辑个人资料')" @click="router.push('/settings#profile')">
            <UserAvatar :icon="ui.user.avatar_icon" :color="ui.user.avatar_color" size="small"/>
          </UiButton>
        </div>
      </header>
      <BackupAlert v-if="ui.user.admin && typeof ui.user.backup_alert === 'boolean'" :initial="ui.user.backup_alert"/>
      <div v-if="!ui.online" role="status" class="notice warning">{{ tr('当前离线，新的修改尚未保存。') }}</div>
      <div v-if="ui.error" role="alert" class="notice error"><span>{{ ui.error }}</span><UiButton class="icon-button" :aria-label="tr('关闭错误提示')" @click="ui.error = ''"><X :size="18"/></UiButton></div>
      <div v-if="ui.message" role="status" class="notice success"><span>{{ ui.message }}</span><UiButton class="icon-button" :aria-label="tr('关闭提示')" @click="ui.message = ''"><X :size="18"/></UiButton></div>
      <main class="page-content">
        <AssistantPage v-if="inChat" ref="assistant" v-model:layout="appearance.layout"
          :mark="appearance.mark" :pinned="pinned" @sidebar="toggleSidebar"/>
        <HomePage v-else-if="page === ''"/>
        <CalendarPage :key="route.fullPath" v-else-if="page === 'calendar'"/>
        <TodosPage :key="route.fullPath" v-else-if="page === 'todos'"/>
        <KnowledgePage v-else-if="page === 'knowledge'" :show-sidebar="!pinned" @sidebar="toggleSidebar"/>
        <FinancePage :key="route.fullPath" v-else-if="page === 'finance'"/>
        <SecretsPage :key="route.fullPath" v-else-if="page === 'secrets'"/>
        <SearchPage v-else-if="page === 'search'" :key="route.fullPath"/>
        <MembershipPage v-else-if="page === 'membership'" :key="'membership-' + ui.user.user_id"/>
        <AdminPage v-else-if="page === 'admin'"/>
        <SettingsPage v-else :key="ui.user.user_id" :layout="appearance.layout" v-model:mark="appearance.mark" v-model:reduced="appearance.reduced" @logout="logout()"/>
      </main>
    </div>
    <nav v-if="!inChat" class="bottom-nav" :aria-label="tr('工作台')"><RouterLink v-for="item in nav" :key="item.path" :aria-label="item.label" :to="'/' + item.path" :class="{ active: page === item.path }"><component :is="item.icon" :size="21"/><span>{{ mobileLabel(item) }}</span></RouterLink></nav>
    <div v-if="searching" class="modal-backdrop" @click.self="searching = false">
      <UiDialog class="workspace-search" :aria-label="tr('全局搜索')">
        <div class="modal-head"><h2>{{ tr('全局搜索') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭搜索')" @click="searching = false"><X :size="18"/></UiButton></div>
        <div class="modal-body"><SearchPage compact @select="searching = false"/></div>
      </UiDialog>
    </div>
  </div>
  <div v-if="logoutWarning&&ui.user" class="modal-backdrop" @click.self="!loggingOut&&(logoutWarning=false)"><UiDialog as="section" :aria-label="tr('退出前确认草稿')"><div class="modal-head"><h2>{{ tr('还有草稿未确认同步') }}</h2></div><div class="modal-body"><p>{{ tr('退出登录会清除此账户在本浏览器中的文档草稿副本。请先在草稿箱中继续同步或导出，避免丢失未同步的修改。服务器上已保存的草稿仍可在登录后使用。') }}</p></div><div class="modal-foot"><UiButton :disabled="loggingOut" @click="logoutWarning=false">{{ tr('返回处理') }}</UiButton><UiButton class="danger" :disabled="loggingOut" @click="logout(true)">{{ tr('清除本机副本并退出') }}</UiButton></div></UiDialog></div>
</template>
