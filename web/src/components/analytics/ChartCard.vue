<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { useId } from 'vue'
import { Table2 } from '@lucide/vue'
defineProps<{ title: string; subtitle: string; columns?: string[]; rows?: (string | number)[][] }>()
const id = useId()
</script>
<template>
  <section class="analytics-card" :aria-labelledby="id">
    <header class="analytics-card-head"><div><h3 :id="id">{{ title }}</h3><p>{{ subtitle }}</p></div><slot name="actions"/></header>
    <div class="analytics-card-body"><slot/></div>
    <div v-if="$slots.footer" class="analytics-card-footer"><slot name="footer"/></div>
    <details v-if="columns && rows?.length" class="chart-data">
      <summary><Table2 :size="13" aria-hidden="true"/>{{ tr('查看数据表') }}<span class="sr-only"> · {{ title }}</span></summary>
      <div class="chart-table-scroll" tabindex="0" role="region" :aria-label="tr('{0}数据表', title)"><table><caption class="sr-only">{{ title }}</caption><thead><tr><th v-for="c in columns" :key="c" scope="col">{{ c }}</th></tr></thead><tbody><tr v-for="(row, i) in rows" :key="i"><template v-for="(cell, j) in row" :key="j"><th v-if="j === 0" scope="row">{{ cell }}</th><td v-else>{{ cell }}</td></template></tr></tbody></table></div>
    </details>
  </section>
</template>
