<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RefreshCw } from '@lucide/vue'
import { api, dateText } from '../api'
import { useReadState } from '../readState'

const { state, run } = useReadState()
const storage = ref<any>({})
async function refresh() { await run(() => api('system/status'), value => { storage.value = value }) }
onMounted(refresh)
defineExpose({ refresh })
</script>

<template>
  <section class="panel storage-status">
    <div class="panel-head"><h2>运行状态</h2><UiButton class="icon-button" aria-label="刷新存储运行状态" :disabled="state.pending" @click="refresh"><RefreshCw :size="17"/></UiButton></div>
    <div class="panel-body">
      <UiLoadState :state="state" loading-text="正在读取存储与备份状态…" @retry="refresh">
        <div class="status-line"><span>原件连接</span><strong>{{ storage.source_available === false ? '暂不可用' : storage.storage_migrating ? '迁移中 · 写入暂停' : '正常' }}</strong></div>
        <div class="status-line"><span>最近备份任务</span><strong>{{ dateText(storage.backup?.completed_at || storage.backup?.failed_at) }}</strong></div>
        <div class="status-line"><span>备份结果</span><strong>{{ storage.backup?.status === 'success' ? (storage.backup?.kind === 'sync' ? '已同步加密副本' : '已完成加密备份') : storage.backup?.status === 'failed' ? '最近备份失败，请查看运维记录' : '尚无备份记录' }}</strong></div>
        <div class="status-line"><span>本次备份副本</span><strong>{{ storage.backup?.copy_status === 'success' ? '已复制并校验' : storage.backup?.copy_status === 'local_only' ? '仅服务器本地' : storage.backup?.nas_copy_status === 'success' ? 'NAS 已复制并校验' : '尚未确认' }}</strong></div>
        <p v-if="storage.source_available === false" class="inline-error">原件存储暂不可用，读取与上传已暂停。连接恢复后可继续使用。</p>
        <p class="footnote">原件和加密备份分别配置，近期加密检查点始终保留在服务器。恢复密钥通过受限文件单独保管。</p>
      </UiLoadState>
    </div>
  </section>
</template>
