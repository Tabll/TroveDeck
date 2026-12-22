<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { BookOpen, CalendarDays, CheckCheck, ChevronRight, CircleHelp, Home, KeyRound, LayoutGrid, LogOut, Search, Settings2, ShieldCheck, Sparkles, Wallet, X } from '@lucide/vue'
import { api, attempt, dateText, ui } from './api'
import { clearAccountDrafts, flushDraftEditors, localDrafts, onAccountDraftsCleared } from './articleDraftCache'
import { draftFingerprint } from './articleDrafts'
import UserAvatar from './components/UserAvatar.vue'
import { profileName } from './profile'
import PublicHomePage from './pages/PublicHomePage.vue'
import RecoveryPage from './pages/RecoveryPage.vue'
import MembershipPage from './pages/MembershipPage.vue'
import AdminPage from './pages/AdminPage.vue'
import AssistantPage from './pages/AssistantPage.vue'
import CalendarPage from './pages/CalendarPage.vue'
import TodosPage from './pages/TodosPage.vue'
import HomePage from './pages/HomePage.vue'
import FinancePage from './pages/FinancePage.vue'
import KnowledgePage from './pages/KnowledgePage.vue'
import SecretsPage from './pages/SecretsPage.vue'
import SettingsPage from './pages/SettingsPage.vue'
import SearchPage from './pages/SearchPage.vue'
const route = useRoute(), router = useRouter()
const page = computed(() => String(route.params.page || ''))
const nav = [{ path: 'assistant', label: '助手', icon: Sparkles }, { path: '', label: '总览', icon: Home }, { path: 'calendar', label: '日历', icon: CalendarDays }, { path: 'todos', label: '待办', icon: CheckCheck }, { path: 'knowledge', label: '知识库', icon: BookOpen }, { path: 'finance', label: '账本', icon: Wallet }, { path: 'secrets', label: '凭据', icon: KeyRound }]
const current = computed(() => nav.find(x => x.path === page.value)?.label || (page.value==='search'?'全局搜索':page.value==='membership'?'会员与用量':page.value==='admin'?'管理后台':'个人设置'))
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
  <div v-if="loading" class="loading-screen"><LayoutGrid :size="30"/><p>正在打开你的工作台…</p></div>
  <RecoveryPage v-else-if="page==='recover'"/>
  <PublicHomePage v-else-if="!ui.user"/>
  <div v-else class="app-shell" :class="{'assistant-shell':page==='assistant','document-shell':page==='knowledge'}">
    <aside class="sidebar"><RouterLink to="/" class="brand"><span class="brand-mark"><LayoutGrid :size="21"/></span><span>Knowledge<span class="brand-sub">Center</span></span></RouterLink><RouterLink to="/settings" class="workspace-tag" aria-label="编辑个人资料"><UserAvatar :icon="ui.user.avatar_icon" :color="ui.user.avatar_color"/><div class="workspace-identity"><strong>{{ profileName(ui.user) }}</strong><small>@{{ ui.user.username }}</small></div><span class="online-dot"/></RouterLink><span class="nav-label">我的工作台</span><nav><RouterLink v-for="item in nav" :key="item.path" :to="'/' + item.path" :class="{ active: page === item.path }"><component :is="item.icon" :size="19"/><span>{{ item.label }}</span><ChevronRight v-if="page === item.path" :size="14" class="nav-arrow"/></RouterLink></nav><div class="sidebar-bottom"><div class="private-note"><ShieldCheck :size="18"/><div>由你掌控<small>统一管理，按需授权</small></div></div><RouterLink to="/membership" :class="{active:page==='membership'}"><ShieldCheck :size="19"/>会员与用量</RouterLink><RouterLink v-if="ui.user.admin" to="/admin" :class="{active:page==='admin'}"><LayoutGrid :size="19"/>管理后台</RouterLink><RouterLink to="/settings" :class="{ active: page === 'settings' }"><Settings2 :size="19"/>个人设置</RouterLink><UiButton @click="logout()"><LogOut :size="18"/>退出登录</UiButton></div></aside>
    <div class="main-shell"><header v-if="page!=='assistant'&&page!=='knowledge'" class="topbar"><div class="breadcrumb">{{page==='admin'?'系统管理':'个人空间'}}<ChevronRight :size="14"/><strong>{{ current }}</strong></div><div class="topbar-right"><span class="date-label">{{ today }}</span><UiButton class="icon-button" aria-label="全局搜索" @click="router.push('/search')"><Search :size="20"/></UiButton><UiButton class="icon-button" aria-label="个人设置" @click="router.push('/settings')"><Settings2 :size="20"/></UiButton><UiButton class="profile-shortcut" :aria-label="profileName(ui.user) + '：编辑个人资料'" @click="router.push('/settings')"><UserAvatar :icon="ui.user.avatar_icon" :color="ui.user.avatar_color" size="small"/></UiButton></div></header>
      <div v-if="!ui.online" role="status" class="notice warning">当前离线，新的修改尚未保存。</div>
      <div v-if="ui.error" role="alert" class="notice error"><span>{{ ui.error }}</span><UiButton class="icon-button" aria-label="关闭错误提示" @click="ui.error = ''"><X :size="18"/></UiButton></div>
      <div v-if="ui.message" role="status" class="notice success"><span>{{ ui.message }}</span><UiButton class="icon-button" aria-label="关闭提示" @click="ui.message = ''"><X :size="18"/></UiButton></div>
      <main class="page-content"><AssistantPage v-if="page === 'assistant'"/><HomePage :key="route.fullPath" v-else-if="page === ''"/><CalendarPage :key="route.fullPath" v-else-if="page === 'calendar'"/><TodosPage :key="route.fullPath" v-else-if="page === 'todos'"/><KnowledgePage v-else-if="page === 'knowledge'"/><FinancePage :key="route.fullPath" v-else-if="page === 'finance'"/><SecretsPage :key="route.fullPath" v-else-if="page === 'secrets'"/><SearchPage v-else-if="page === 'search'" :key="route.fullPath"/><MembershipPage v-else-if="page === 'membership'"/><AdminPage v-else-if="page === 'admin'"/><SettingsPage v-else/></main>
    </div><nav class="bottom-nav"><RouterLink v-for="item in nav" :key="item.path" :to="'/' + item.path" :class="{ active: page === item.path }"><component :is="item.icon" :size="21"/><span>{{ item.label }}</span></RouterLink></nav>
  </div>
  <div v-if="logoutWarning&&ui.user" class="modal-backdrop" @click.self="!loggingOut&&(logoutWarning=false)"><UiDialog as="section" aria-label="退出前确认草稿"><div class="modal-head"><h2>还有草稿未确认同步</h2></div><div class="modal-body"><p>退出登录会清除此账户在本浏览器中的文档草稿副本。请先在草稿箱中继续同步或导出，避免丢失未同步的修改。服务器上已保存的草稿仍可在登录后使用。</p></div><div class="modal-foot"><UiButton :disabled="loggingOut" @click="logoutWarning=false">返回处理</UiButton><UiButton class="danger" :disabled="loggingOut" @click="logout(true)">清除本机副本并退出</UiButton></div></UiDialog></div>
</template>
