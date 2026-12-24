<script setup lang="ts">
import { tr } from '../i18n.ts'
import LanguageSwitch from './LanguageSwitch.vue'
import { ChevronLeft, History, LayoutGrid, LogOut, MessageCircle, PanelLeftClose, Search,
  Settings2, ShieldCheck, SquarePen } from '@lucide/vue'
import { ui } from '../api'
import { navigation, type RecentConversation } from '../navigation'
import { profileName } from '../profile'
import UserAvatar from './UserAvatar.vue'
import logo from '../../public/icon.svg?inline'

defineProps<{
  page: string
  overlay: boolean
  busy?: boolean
  recent?: RecentConversation[]
  currentId?: string
  activeId?: string
}>()
defineEmits<{ close: []; navigate: []; create: []; search: []; select: [id: string]; history: []; logout: [] }>()
const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'
</script>

<template>
  <div :class="overlay ? 'workspace-drawer' : 'workspace-rail'" :role="overlay ? 'dialog' : undefined"
    :aria-modal="overlay || undefined" :aria-label="overlay ? tr('工作台导航') : undefined">
    <div v-if="overlay" class="workspace-scrim" @click="$emit('close')"/>
    <aside class="workspace-sidebar" :class="{ overlay }" :aria-label="tr('工作台导航')">
      <div class="side-head">
        <RouterLink to="/" @click="$emit('navigate')"><img :src="logo" alt="" width="28" height="28"/>TroveDeck</RouterLink>
        <button type="button" class="icon-button" :title="tr('收起侧栏')" data-dialog-close :aria-label="tr('关闭侧栏')" @click="$emit('close')">
          <ChevronLeft v-if="overlay" :size="18"/><PanelLeftClose v-else :size="17"/>
        </button>
      </div>
      <div class="side-interior">
        <button type="button" class="side-link side-new" :disabled="busy" @click="$emit('create')"><SquarePen :size="16"/>{{ tr('新对话') }}</button>
        <button type="button" class="side-link side-search" :aria-label="tr('全局搜索')" @click="$emit('search')">
          <Search :size="17"/>{{ tr('搜索') }}<kbd>{{ shortcut }}</kbd>
        </button>
        <nav :aria-label="tr('工作台')">
          <h2>{{ tr('工作台') }}</h2>
          <RouterLink v-for="link in navigation" :key="link.path" class="side-link" :to="link.path === 'assistant' && currentId ? { path:'/assistant', query:{ conversation:currentId } } : '/' + link.path"
            :class="{ active: link.path === page }" @click="$emit('navigate')">
            <component :is="link.icon" :size="17"/>{{ link.label }}
            <span v-if="link.path === 'assistant' && activeId" class="side-dot" :aria-label="tr('有执行中的对话')"/>
          </RouterLink>
        </nav>
        <nav v-if="page === 'assistant'" :aria-label="tr('最近对话')" class="recent-chats">
          <h2>{{ tr('最近对话') }}<button type="button" :aria-label="tr('管理对话记录')" :title="tr('管理对话记录')" @click="$emit('history')"><History :size="15"/></button></h2>
          <button v-for="item in recent" :key="item.id" class="side-link" type="button" :disabled="busy"
            :aria-current="item.id === currentId ? 'true' : undefined" :title="item.title" @click="$emit('select', item.id)">
            <MessageCircle :size="15"/><span>{{ item.title || tr('新对话') }}</span>
            <span v-if="activeId === item.id" class="side-dot" :aria-label="tr('执行中或待审批')"/>
          </button>
          <button v-if="!recent?.length" class="side-link" type="button" @click="$emit('history')">
            <MessageCircle :size="15"/>{{ tr('查看对话记录') }} </button>
        </nav>
      </div>
      <div class="side-account">
        <LanguageSwitch class="side-link"/>
        <RouterLink class="side-link" to="/membership" :class="{ active: page === 'membership' }" @click="$emit('navigate')">
          <ShieldCheck :size="17"/>{{ tr('会员与用量') }} </RouterLink>
        <RouterLink v-if="ui.user.admin" class="side-link" to="/admin" :class="{ active: page === 'admin' }" @click="$emit('navigate')">
          <LayoutGrid :size="17"/>{{ tr('管理后台') }} </RouterLink>
        <div class="side-profile">
          <RouterLink class="side-link" :class="{ active: page === 'settings' }" to="/settings" :aria-label="tr('个人设置')" @click="$emit('navigate')">
            <UserAvatar :icon="ui.user.avatar_icon" :color="ui.user.avatar_color"/>
            <span>{{ profileName(ui.user) }}<small>{{ tr('个人空间') }}</small></span><Settings2 :size="16"/>
          </RouterLink>
          <button type="button" class="icon-button" :aria-label="tr('退出登录')" :title="tr('退出登录')" @click="$emit('logout')"><LogOut :size="16"/></button>
        </div>
      </div>
    </aside>
  </div>
</template>
