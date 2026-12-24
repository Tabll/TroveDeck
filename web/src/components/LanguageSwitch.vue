<script setup lang="ts">
import { computed } from 'vue'
import { Check, Languages, LoaderCircle } from '@lucide/vue'
import { language, languages, tr } from '../i18n.ts'
import { languageLoadFailed, loadingLanguage, selectLanguage } from '../webLanguage.ts'

defineProps<{ settings?: boolean }>()
const target = computed(() => languages.find(item => item.code !== language.value)!)
</script>

<template>
  <section v-if="settings" class="panel language-settings">
    <div>
      <h2 id="interface-language"><Languages :size="17" aria-hidden="true"/>{{ tr('界面语言') }}</h2>
      <p>{{ tr('仅保存在此浏览器中，不会翻译你的内容。') }}</p>
    </div>
    <div class="language-options" role="group" aria-labelledby="interface-language">
      <button v-for="item in languages" :key="item.code" type="button" :lang="item.code"
        :disabled="loadingLanguage && item.code === 'en'" :aria-pressed="language === item.code" @click="selectLanguage(item.code)">
        <LoaderCircle v-if="loadingLanguage && item.code === 'en'" class="spinning" :size="15" aria-hidden="true"/>
        <Check v-else :size="15" aria-hidden="true"/>{{ item.name }}
      </button>
    </div>
    <p v-if="languageLoadFailed" role="alert">{{ tr('未能加载英文，请检查连接后重试。') }}</p>
  </section>
  <button v-else type="button" class="language-toggle" :lang="languageLoadFailed ? language : target.code" :disabled="loadingLanguage" :aria-busy="loadingLanguage"
    :aria-label="languageLoadFailed ? tr('未能加载英文，请检查连接后重试。') : target.code === 'en' ? 'Switch to English' : '切换到简体中文'"
    @click="selectLanguage(target.code)">
    <LoaderCircle v-if="loadingLanguage" class="spinning" :size="17" aria-hidden="true"/>
    <Languages v-else :size="17" aria-hidden="true"/><span aria-live="polite">{{ languageLoadFailed ? tr('重试') : target.name }}</span>
  </button>
</template>

<style scoped>
.language-toggle, .language-options button {
  display: inline-flex; align-items: center; justify-content: center; gap: 7px;
  color: var(--text-secondary); border: 1px solid transparent; background: transparent;
  min-height: 36px; padding: 5px 10px; border-radius: 9px; font-size: 13px; white-space: nowrap;
  transition: background-color .16s ease, color .16s ease, box-shadow .16s ease;
}
.language-toggle:hover, .language-options button:hover { background: var(--surface-hover); color: var(--text) }
.language-settings { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 14px; padding: 19px 22px }
.language-settings h2 { display: flex; align-items: center; gap: 9px; font-size: 15px; margin: 0 }
.language-settings p { margin: 6px 0 0; font-size: 13px; color: var(--muted); line-height: 1.55 }
.language-options { display: inline-flex; flex-wrap: wrap; padding: 3px; gap: 2px; background: var(--surface-soft); border-radius: 11px }
.language-options svg:not(.spinning) { opacity: 0 }
.language-options [aria-pressed="true"] { background: var(--surface); color: var(--accent); border-color: var(--border); box-shadow: 0 1px 3px #101c2510 }
.language-options [aria-pressed="true"] svg:not(.spinning) { opacity: 1 }
@media (max-width: 640px), (pointer: coarse) {
  .language-settings { padding: 16px }
  .language-toggle, .language-options button { min-height: 44px }
}
@media (prefers-reduced-motion: reduce) { .language-toggle, .language-options button { transition: none } }
</style>
