<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { RefreshCw } from '@lucide/vue'
import type { ReadState } from '../../readState'
defineProps<{ state: ReadState; loadingText?: string }>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="(!state.ready && !state.error) || (state.pending && !state.quiet)"
    class="read-feedback" role="status" aria-live="polite" :aria-busy="state.pending">
    <RefreshCw :size="16" aria-hidden="true"/>
    <span>{{ state.ready ? tr('正在更新，下方暂为上次读取的结果。') : loadingText ?? tr('正在读取数据…') }}</span>
  </div>
  <div v-else-if="state.error" class="read-feedback read-error" role="alert">
    <div><strong>{{ tr('读取未完成') }}</strong><p>{{ state.error }}</p>
      <p v-if="state.ready">{{ tr('下方保留上次成功读取的结果，尚未确认最新状态。') }}</p>
    </div>
    <UiButton type="button" @click="$emit('retry')"><RefreshCw :size="15"/>{{ tr('重新读取') }}</UiButton>
  </div>
  <slot v-if="state.ready"/>
</template>
