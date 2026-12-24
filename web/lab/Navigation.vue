<script setup lang="ts">
import { BookOpen, CalendarDays, ChevronLeft, CircleCheck, House, KeyRound, MessageCircle,
  PanelLeftClose, Search, Settings2, Sparkles, SquarePen, UserRound, Wallet } from '@lucide/vue'
import { scenarios, type Scenario, type Section } from './scenarios'
import logo from '../public/icon.svg?inline'

defineProps<{ section: Section; current?: Scenario; count: number; overlay: boolean; pending: boolean }>()
defineEmits<{ change: [name: Section]; switch: [story: Scenario]; close: []; settings: []; search: []; create: [] }>()
const links = [
  { id: 'assistant', label: '智能助手', icon: Sparkles },
  { id: 'home', label: '总览', icon: House },
  { id: 'calendar', label: '日历', icon: CalendarDays },
  { id: 'todos', label: '待办', icon: CircleCheck },
  { id: 'knowledge', label: '知识库', icon: BookOpen },
  { id: 'finance', label: '账本', icon: Wallet },
  { id: 'secrets', label: '凭据', icon: KeyRound },
] as const
</script>

<template>
  <aside class="sidebar" :role="overlay ? 'dialog' : undefined" :aria-modal="overlay || undefined" aria-label="工作台导航">
    <div class="side-head">
      <img :src="logo" alt="" width="28" height="28"/>
      <strong>TroveDeck</strong>
      <button class="icon-btn end" title="收起侧栏" aria-label="关闭侧栏" @click="$emit('close')">
        <ChevronLeft v-if="overlay" :size="18"/><PanelLeftClose v-else :size="17"/>
      </button>
    </div>
    <div class="side-interior">
      <button class="new-chat" @click="$emit('create')">
        <SquarePen :size="16"/>新对话
      </button>
      <button class="search-row" @click="$emit('search')"><Search :size="17"/>搜索<kbd>⌘ K</kbd></button>
      <nav aria-label="我的工作台" class="nav-list">
        <h2>工作台</h2>
        <button v-for="link in links" :key="link.id" :aria-current="link.id === section ? 'page' : undefined"
          @click="$emit('change', link.id)">
          <component :is="link.icon" :size="17"/>{{ link.label }}
          <small v-if="link.id === 'todos'">{{ count }}</small>
          <span v-if="link.id === 'assistant' && pending" class="nav-dot" aria-label="等待确认"/>
        </button>
      </nav>
      <nav class="history nav-list" aria-label="示例对话">
        <h2>示例对话</h2>
        <button v-for="item in scenarios" :key="item.id"
          :aria-current="current === item.id && section === 'assistant' ? 'true' : undefined"
          @click="$emit('switch', item.id)">
          <MessageCircle :size="15"/><span>{{ item.title }}</span>
        </button>
      </nav>
    </div>
    <div class="profile">
      <button @click="$emit('settings')" aria-label="预览设置">
        <span class="avatar"><UserRound :size="18"/></span>
        <span>林溪<small>个人空间</small></span>
        <Settings2 class="end" :size="17"/>
      </button>
    </div>
  </aside>
</template>
