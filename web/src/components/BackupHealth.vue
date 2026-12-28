<script setup lang="ts">
import { dateText } from '../api'
import { tr } from '../i18n.ts'
import { backupAlertLabel, type BackupHealth } from '../storage'

defineProps<{ health: BackupHealth; mode: string }>()
</script>

<template>
  <div v-if="health.monitoring" class="backup-result backup-health" aria-live="polite">
    <h3 :class="{ 'has-alert': health.alerts.length }">{{ health.alerts.length ? tr('备份需要处理') : tr('备份运行正常') }}</h3>
    <ul v-if="health.alerts.length" class="has-alert">
      <li v-for="code in health.alerts" :key="code">{{ backupAlertLabel(code) }}</li>
    </ul>
    <dl>
      <div><dt>{{ tr('上次数据库备份') }}</dt><dd>{{ health.last_database_at ? dateText(health.last_database_at) : tr('暂无记录') }}</dd></div>
      <div><dt>{{ tr('上次完整备份') }}</dt><dd>{{ health.last_full_at ? dateText(health.last_full_at) : tr('暂无记录') }}</dd></div>
      <div><dt>{{ tr('定时器心跳') }}</dt><dd>{{ health.last_heartbeat_at ? dateText(health.last_heartbeat_at) : tr('暂无记录') }}</dd></div>
    </dl>
    <p v-if="health.last_full_gap" class="footnote">{{ tr('最近一次完整备份中断已恢复。两次成功备份相隔 {0} 小时（{1} 至 {2}）。', health.last_full_gap.hours, dateText(health.last_full_gap.start), dateText(health.last_full_gap.end)) }}</p>
    <details class="storage-history">
      <summary>{{ tr('自动保留策略') }}</summary>
      <p class="footnote">{{ tr('服务器保留最近 24 份数据库包和 3 份完整包。') }}</p>
      <p v-if="health.retention?.upgrade_review" class="footnote">{{ tr('旧版升级保护名单仍然生效。请在服务器预演并确认切换到最近 3 次升级。') }}</p>
      <p v-else class="footnote">{{ tr('最近 3 次成功升级前的完整包额外保留。更早的包按常规策略轮换。') }}</p>
      <p v-if="health.rollback?.status === 'review'" class="footnote">{{ tr('旧版源码包和回滚镜像等待核对，请在服务器预演并确认清理。') }}</p>
      <template v-else-if="health.rollback?.status === 'success'">
        <p class="footnote">{{ tr('应用回滚保留最近 3 次成功升级，目前有 {0} 套源码包和配套镜像。', health.rollback.upgrades) }}</p>
        <p class="footnote">{{ tr('上次核对于 {0} 完成，清理了 {1} 份源码包和 {2} 个镜像标签。', dateText(health.rollback.at), health.rollback.archives_removed, health.rollback.tags_removed) }}</p>
      </template>
      <p v-if="health.special?.status === 'review'" class="footnote">{{ tr('专项回滚材料等待管理员在服务器核对。') }}</p>
      <template v-else-if="health.special?.status === 'success'">
        <p class="footnote">{{ tr('模型保留上一个验证可用的镜像，当前保留 {0} 个。', health.special.models) }}</p>
        <p class="footnote">{{ tr('数据库和 NAS 迁移需成功运行满 30 天并通过验收。观察中 {0} 项，待验收 {1} 项，已批准待清理 {2} 项。', health.special.observing, health.special.awaiting, health.special.approved) }}</p>
        <p class="footnote">{{ tr('上次专项核对完成于 {0}，清理了 {1} 个旧模型标签、{2} 项迁移材料和 {3} 个迁移镜像标签。', dateText(health.special.at), health.special.model_tags, health.special.migrations, health.special.migration_tags) }}</p>
      </template>
      <p v-if="health.retention_running" class="footnote">{{ tr('正在核对保留的备份，完成后将更新清理结果。') }}</p>
      <p v-else-if="mode === 'nas' && !health.alerts.includes('retention_failed')" class="footnote">{{ health.retention?.nas_enabled ? tr('NAS 保留最近 24 份数据库包，完整包近 7 天每日一份、此前 4 周每周一份，并保留服务器仍在使用的副本。') : tr('NAS 自动清理尚未启用。') }}</p>
      <p v-if="mode === 'object'" class="footnote">{{ tr('对象存储中的历史包由存储端管理。') }}</p>
      <template v-if="health.retention">
        <p class="footnote">{{ tr('上次清理于 {0} 完成，服务器清理 {1} 份，NAS 清理 {2} 份。', dateText(health.retention.at), health.retention.server_removed, health.retention.nas_removed) }}</p>
        <p class="footnote">{{ tr('受保护的升级备份在服务器上有 {0} 份，NAS 上有 {1} 份。', health.retention.server_protected, health.retention.nas_protected) }}</p>
        <p v-if="health.retention.unmanaged" class="footnote">{{ tr('已跳过 {0} 份未登记的副本。', health.retention.unmanaged) }}</p>
      </template>
    </details>
  </div>
</template>
