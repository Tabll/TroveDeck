<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from 'vue'
import { Check, FileText, Monitor, Moon, Palette, RefreshCw, RotateCcw, Search, Sun } from '@lucide/vue'
import { api, command, ui } from '../api'
import { defaultThemeColor, normalizeThemeColor, normalizeThemeMode, resolvedThemeMode, themePresets, type ThemeMode } from '../theme'
import UiChoiceGrid from './ui/UiChoiceGrid.vue'
import UiColorPicker from './ui/UiColorPicker.vue'

const owner = ui.user.user_id
function savedAppearance() { return { color:ui.user.theme_color || defaultThemeColor, mode:normalizeThemeMode(ui.user.theme_mode), version:ui.user.theme_version || 1 } }
const baseline = ref(savedAppearance())
const draft = ref(baseline.value.color), busy = ref(false), error = ref(''), conflict = ref(false)
const mode = ref<ThemeMode>(baseline.value.mode)
const modes = computed(() => [{value:'light',label:tr('浅色'),icon:Sun},{value:'dark',label:tr('深色'),icon:Moon},{value:'system',label:tr('跟随系统'),icon:Monitor}])
const resolved = computed(() => resolvedThemeMode(mode.value, ui.systemDark))
const color = computed(() => normalizeThemeColor(draft.value))
const dirty = computed(() => color.value !== baseline.value.color || mode.value !== baseline.value.mode)
// Keep the draft while switching categories, but only preview it on the appearance page.
let visible = true
function clearPreview() {
  if (ui.themePreview?.userId === owner) ui.themePreview = null
}
function preview() {
  if (!visible || ui.user?.user_id !== owner) return
  if (!dirty.value) return clearPreview()
  ui.themePreview = { userId: owner, color: color.value || ui.themePreview?.color || baseline.value.color, mode: mode.value }
}
watch([color, mode], preview)
onActivated(() => { visible = true; preview() })
onDeactivated(() => { visible = false; clearPreview() })
onBeforeUnmount(clearPreview)
watch(() => ui.user?.theme_version, () => {
  if (!busy.value && ui.user?.user_id === owner && ui.user.theme_version !== baseline.value.version) {
    if (dirty.value) { conflict.value = true; error.value = tr('外观已更新，请载入最新设置后再修改。') }
    else resetFromUser()
  }
})
function resetFromUser() {
  baseline.value = savedAppearance()
  reset()
}
function reset() {
  if (ui.user?.user_id === owner && ui.user.theme_version > baseline.value.version) baseline.value = savedAppearance()
  draft.value = baseline.value.color; mode.value = baseline.value.mode; error.value = ''; conflict.value = false
  clearPreview()
}
async function reload() {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    const user = await api('auth/me')
    if (user.user_id !== owner || ui.user?.user_id !== owner) return
    Object.assign(ui.user, {theme_color:user.theme_color,theme_mode:user.theme_mode,theme_version:user.theme_version}); resetFromUser()
  } catch (cause:any) { error.value = cause.message }
  finally { busy.value = false }
}
async function save() {
  if (busy.value || !color.value || !dirty.value) return
  busy.value = true; error.value = ''; conflict.value = false
  try {
    const result = await command('appearance_update', {theme_color:color.value,theme_mode:mode.value,expected_version:baseline.value.version})
    if (ui.user?.user_id !== owner || result.user_id !== owner) return
    Object.assign(ui.user,result); resetFromUser(); ui.message = tr('外观已保存，在其他设备登录后也会使用。')
  } catch (cause:any) {
    error.value = cause.message === 'Failed to fetch' ? tr('网络未连接，保存结果尚未确认。恢复连接后可重试。') : cause.message
    conflict.value = cause.code === 'version_conflict'
  } finally { busy.value = false }
}
</script>
<template>
  <section id="appearance" class="panel appearance-panel" aria-labelledby="appearance-title">
    <div class="panel-head"><div><h2 id="appearance-title"><Palette :size="18" aria-hidden="true"/>{{ tr('外观') }}</h2><p class="footnote">{{ tr('选择明暗与配色，让工作台更合心意。') }}</p></div></div>
    <form class="appearance-layout" @submit.prevent="save">
      <div class="theme-preview" :aria-label="tr('主题效果预览')">
        <div class="theme-mini-app" aria-hidden="true"><div class="theme-mini-sidebar"><Palette :size="18"/><span/><span class="selected"/><span/><span/></div><div class="theme-mini-content"><span class="theme-mini-eyebrow">{{ tr('你的工作台') }}</span><h3>{{ tr('灵感，从这里开始。') }}</h3><p>{{ tr('记录、整理，让知识持续生长。') }}</p><div class="theme-mini-search"><Search :size="14"/>{{ tr('查找文档…') }}</div><div class="theme-mini-document"><FileText :size="18"/><div><b>{{ tr('每一个想法，都值得记录') }}</b><small>{{ tr('我的知识空间') }}</small></div></div><span class="theme-mini-button">{{ tr('新建文档') }}</span></div></div>
        <p class="theme-preview-caption"><span class="theme-preview-dot"/>{{dirty ? tr('正在预览 · 保存后同步到账户') : tr('当前账户主题')}}</p>
      </div>
      <div class="appearance-fields"><fieldset :disabled="busy" class="theme-fieldset">
        <span class="ui-label">{{ tr('外观模式') }}</span><UiChoiceGrid :model-value="mode" @update:model-value="mode=normalizeThemeMode($event)" :label="tr('外观模式')" class="theme-modes" :options="modes" :disabled="busy"><template #default="{option}"><component :is="modes.find(item=>item.value===option.value)?.icon" :size="20"/><span>{{option.label}}</span></template></UiChoiceGrid>
        <p class="footnote theme-mode-note">{{ mode==='system' ? tr('随设备外观自动切换，当前为{0}。', resolved==='dark'?tr('深色'):tr('浅色')) : tr('在所有设备上使用此模式，主题色会自动适配。') }}</p>
        <span class="ui-label">{{ tr('主题颜色') }}</span><UiChoiceGrid :model-value="color || draft" @update:model-value="draft=$event" :label="tr('主题颜色')" class="theme-presets" :options="themePresets" :disabled="busy"><template #default="{option,selected}"><span class="theme-preset-dot" :style="{background:option.value}"><Check v-if="selected" :size="15"/></span><span>{{option.label}}</span></template></UiChoiceGrid>
        <UiColorPicker v-model="draft" :disabled="busy"/>
        <p class="footnote theme-color-note">{{ tr('按钮、链接和选中状态使用这组配色，明暗会自动调整以保证清晰。文章自带的颜色和图片保持原样。') }}</p>
      </fieldset>
      <div v-if="error" class="inline-error" role="alert">{{error}}<p v-if="conflict"><UiButton type="button" :disabled="busy" @click="reload"><RefreshCw :size="14"/>{{ tr('载入最新设置') }}</UiButton></p></div>
      <div class="appearance-actions"><UiButton type="button" class="theme-default-button" :disabled="busy || (draft===defaultThemeColor && mode==='light')" @click="draft=defaultThemeColor; mode='light'"><RotateCcw :size="14"/>{{ tr('恢复默认') }}</UiButton><div><UiButton type="button" :disabled="!dirty || busy" @click="reset">{{ tr('还原更改') }}</UiButton><UiButton type="submit" class="primary" :disabled="!color || !dirty || busy || conflict"><Check :size="15"/>{{busy?tr('正在保存…'):tr('保存外观')}}</UiButton></div></div>
      <p class="footnote theme-save-state" role="status">{{dirty ? tr('有未保存的更改，离开此页会恢复已保存的主题。') : tr('已保存到账户，刷新或重新登录后继续生效。')}}</p>
      </div>
    </form>
  </section>
</template>
