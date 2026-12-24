<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref } from 'vue'
import { Check, Monitor, Moon, Sun } from '@lucide/vue'
import { command, ui } from '../api'
import { defaultThemeColor, normalizeThemeMode, resolvedThemeMode, type ThemeMode } from '../theme'
import UiPopover from './ui/UiPopover.vue'

const open = ref(false), saving = ref(false), button = ref<HTMLButtonElement>()
const current = computed(() => normalizeThemeMode(ui.user?.theme_mode))
const dark = computed(() => resolvedThemeMode(current.value, ui.systemDark) === 'dark')
const options = computed(() => [
  { key: 'light', label: tr('浅色'), icon: Sun }, { key: 'dark', label: tr('深色'), icon: Moon },
  { key: 'system', label: tr('跟随系统'), icon: Monitor },
] as const)
async function choose(mode: ThemeMode) {
  if (saving.value) return
  open.value = false
  button.value?.focus()
  if (mode === current.value) return
  const owner = ui.user.user_id
  saving.value = true
  try {
    const result = await command('appearance_update', {
      theme_mode: mode, theme_color: ui.user.theme_color || defaultThemeColor, expected_version: ui.user.theme_version || 1,
    })
    if (owner === ui.user?.user_id && owner === result.user_id && result.theme_version >= ui.user.theme_version) Object.assign(ui.user, result)
  } catch (error: any) {
    if (owner === ui.user?.user_id) ui.error = error.message === 'Failed to fetch' ? tr('外观保存结果尚未确认，请刷新后核对。') : error.message
  } finally { saving.value = false }
}
</script>
<template>
  <button ref="button" class="icon-button workspace-theme" type="button" :aria-label="tr('切换外观')" :title="tr('切换外观')" :disabled="saving"
    :aria-expanded="open" @click="open = !open"><Sun v-if="dark" :size="18"/><Moon v-else :size="18"/></button>
  <UiPopover :open="open" :anchor="button" :width="192" align="end" focus-panel @close="open = false">
    <div class="workspace-options" role="group" :aria-label="tr('外观模式')">
      <button v-for="option in options" :key="option.key" type="button" :aria-pressed="current === option.key"
        :data-initial-focus="current === option.key || undefined" @click="choose(option.key)">
        <component :is="option.icon" :size="16"/>{{ option.label }}<Check v-if="current === option.key" :size="15"/>
      </button>
      <small>{{ tr('与账号的外观设置同步') }}</small>
    </div>
  </UiPopover>
</template>
