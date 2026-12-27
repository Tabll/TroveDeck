<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { History } from '@lucide/vue'
import { api, dateText } from '../api'
import { tr } from '../i18n.ts'
import { useReadState } from '../readState'

const { state, run } = useReadState()
const audit = ref<any[]>([])
async function load() {
  await run(() => api('audit'), data => { audit.value = data.items.slice(0, 20) })
}
onMounted(load)
</script>

<template>
  <UiLoadState :state="state" @retry="load">
    <section class="panel">
      <div class="panel-head"><h2><History :size="18" aria-hidden="true"/>{{ tr('最近操作') }}</h2></div>
      <div v-if="!audit.length" class="empty">{{ tr('暂无操作记录') }}</div>
      <div v-for="event in audit" :key="event.id" class="row">
        <div class="row-main">
          <div class="row-title">{{event.action}}</div>
          <div class="row-meta">{{ tr('操作者 {0} · {1}', event.actor_id.slice(0,12), event.object_id?.slice(0,12)) }}</div>
        </div>
        <small class="muted">{{dateText(event.created_at)}}</small>
      </div>
    </section>
  </UiLoadState>
</template>
