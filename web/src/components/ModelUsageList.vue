<script setup lang="ts">
import { onMounted } from 'vue'
import { RefreshCw, Sparkles } from '@lucide/vue'
import { tr } from '../i18n'
import { useUsageHistory } from '../usageHistory'
import UsagePagination from './UsagePagination.vue'
import UsageTable from './UsageTable.vue'

const { state, data: usage, offset, heading, load, retry, page } = useUsageHistory(() => 'membership/usage')
onMounted(() => load())
</script>

<template>
  <section class="panel model-usage-panel">
    <div class="panel-head">
      <div>
        <h2 ref="heading" tabindex="-1"><Sparkles :size="18" aria-hidden="true"/>{{ tr('模型调用记录') }}</h2>
        <p v-if="usage" class="footnote">{{ tr('共 {0} 次调用', usage.total) }}</p>
      </div>
      <UiButton type="button" class="icon-button" :aria-label="tr('刷新模型调用记录')" :disabled="state.pending" @click="load()">
        <RefreshCw :size="17" aria-hidden="true"/>
      </UiButton>
    </div>
    <UiLoadState :state="state" @retry="retry">
      <template v-if="usage">
        <UsageTable :items="usage.items"/>
        <UsagePagination :offset="offset" :total="usage.total" :pending="state.pending" @page="page"/>
      </template>
    </UiLoadState>
  </section>
</template>
