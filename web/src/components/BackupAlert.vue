<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { api, ui } from '../api'
import { tr } from '../i18n.ts'

const props = defineProps<{ initial: boolean }>()
const alert = ref(props.initial)
watch(() => props.initial, value => { alert.value = value })
let timer: ReturnType<typeof setTimeout> | undefined
let disposed = false

async function refresh() {
  if (!ui.user?.admin || disposed) return
  try {
    const health = await api('storage/backup/health')
    alert.value = health.monitoring && health.alerts.length > 0
  } catch {
    // A transient disconnect during a full backup must not dismiss an existing alert.
  } finally {
    if (!disposed) timer = setTimeout(refresh, 60000)
  }
}
onMounted(() => { timer = setTimeout(refresh, 60000) })
onUnmounted(() => { disposed = true; clearTimeout(timer) })
</script>

<template>
  <div v-if="alert" role="alert" class="notice warning">
    <strong>{{ tr('备份需要处理') }}</strong>
    <RouterLink to="/admin#storage-config">{{ tr('查看备份') }}</RouterLink>
  </div>
</template>
