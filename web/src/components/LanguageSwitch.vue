<script setup lang="ts">
import { computed } from 'vue'
import { Check, Languages, LoaderCircle } from '@lucide/vue'
import { language, languages, tr } from '../i18n.ts'
import { languageLoadFailed, loadingLanguage, selectLanguage } from '../webLanguage.ts'

defineProps<{ settings?: boolean }>()
const target = computed(() => languages.find(item => item.code !== language.value)!)
</script>

<template>
  <section v-if="settings" class="preference-row language-settings" aria-labelledby="interface-language">
    <div>
      <h2 id="interface-language"><Languages :size="18" aria-hidden="true"/>{{ tr('界面语言') }}</h2>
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
.language-settings [role="alert"] { grid-column: 1 / -1; margin: 0; font-size: 13px; line-height: 1.6; color: var(--danger) }
.language-options { display: inline-grid; grid-template-columns: repeat(2, minmax(0, 1fr)); padding: 3px; gap: 2px; background: var(--surface-soft); border-radius: 11px }
.language-options [aria-pressed="false"] svg:not(.spinning) { display: none }
.language-options [aria-pressed="true"] { background: var(--surface); color: var(--accent); border-color: var(--border); box-shadow: 0 1px 3px #101c2510 }
@media (max-width: 640px), (pointer: coarse) {
  .language-toggle, .language-options button { min-height: 44px }
}
@media (prefers-reduced-motion: reduce) { .language-toggle, .language-options button { transition: none } }
</style>
