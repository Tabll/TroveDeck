<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed } from 'vue'
import { ref } from 'vue'
import { Check, Columns2, History, MessageCircle, PanelLeftOpen, PanelRight, ScanLine, SquarePen, X } from '@lucide/vue'
import { layouts, type Layout } from '../assistantAppearance'
import WorkspaceTheme from './WorkspaceTheme.vue'

defineProps<{ title?: string; pinned: boolean; busy: boolean; hasConversation: boolean; resultsOpen: boolean }>()
defineEmits<{ sidebar: []; create: []; history: []; results: [] }>()
const layout = defineModel<Layout>('layout', { required: true })
const chooser = ref(false)
const icons = { flow: MessageCircle, desk: Columns2, quiet: ScanLine }
const descriptions = computed(() => ({
  flow: tr('按时间线查看思考摘要和工具进度'),
  desk: tr('对照对话与成果，窄屏可切换查看'),
  quiet: tr('收起侧栏，专注阅读正文'),
}))
</script>

<template>
  <header class="chat-header" :aria-label="tr('对话操作')">
    <div class="chat-title">
      <button v-if="!pinned" type="button" class="icon-button" :aria-label="tr('展开侧栏')" :title="tr('展开侧栏')" @click="$emit('sidebar')"><PanelLeftOpen :size="18"/></button>
      <h1 :title="title">{{ title || tr('新对话') }}</h1>
    </div>
    <div class="workspace-segments chat-layouts" role="group" :aria-label="tr('对话布局')">
      <button v-for="item in layouts" :key="item.id" type="button" :title="descriptions[item.id]"
        :aria-pressed="layout === item.id" @click="layout = item.id">
        <component :is="icons[item.id]" :size="14"/>{{ item.name }}
      </button>
    </div>
    <div class="chat-actions">
      <button type="button" class="icon-button layout-button" :aria-label="tr('切换布局')" :title="tr('切换布局')" @click="chooser = true">
        <component :is="icons[layout]" :size="18"/>
      </button>
      <button v-if="hasConversation" type="button" class="icon-button" :aria-pressed="resultsOpen"
        :aria-label="tr('对话成果')" :title="tr('对话成果')" @click="$emit('results')"><PanelRight :size="18"/></button>
      <button type="button" class="icon-button" :aria-label="tr('对话记录')" :title="tr('对话记录')" @click="$emit('history')"><History :size="18"/></button>
      <button v-if="!pinned" type="button" class="icon-button" :aria-label="tr('新对话')" :title="tr('新对话')" :disabled="busy" @click="$emit('create')"><SquarePen :size="18"/></button>
      <WorkspaceTheme/>
    </div>
  </header>
  <div v-if="chooser" class="modal-backdrop compact-backdrop" @click.self="chooser = false">
    <UiDialog class="compact-dialog" :aria-label="tr('切换布局')">
      <div class="modal-head"><h2>{{ tr('切换布局') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭布局选择')" @click="chooser = false"><X :size="18"/></UiButton></div>
      <div class="workspace-options">
        <button v-for="item in layouts" :key="item.id" type="button" :aria-pressed="layout === item.id" @click="layout = item.id; chooser = false">
          <component :is="icons[item.id]" :size="18"/><span>{{ item.name }}<small>{{ descriptions[item.id] }}</small></span>
          <Check v-if="layout === item.id" :size="16"/>
        </button>
      </div>
    </UiDialog>
  </div>
</template>
