import { tr, translatedLabels } from './i18n.ts'
export type Migration = {
  id: string; state: string; phase: string; version: number; error_code: string | null
  source: { connection_id: string | null; namespace: string }
  destination: { connection_id: string | null; namespace: string }
  total_files: number; total_bytes: number; copied_files: number; verified_files: number
  created_at: string; updated_at: string
}
export const migrationLabels: Record<string, string> = translatedLabels({
  inventory: '正在准备清单', copying: '正在复制', verifying: '正在校验', ready: '等待确认切换',
  switching: '切换前复核', completed: '已完成切换', paused: '已暂停', failed: '需要处理', cancelled: '已取消',
})
export function migrationProgress(item: Migration): number {
  if (item.state === 'completed' || item.state === 'ready') return 100
  if (!item.total_files) return 0
  const phase = ['paused', 'failed'].includes(item.state) ? item.phase : item.state
  if (phase === 'switching') return Math.min(100, Math.floor(item.verified_files / item.total_files * 100))
  return Math.min(100, Math.floor((item.copied_files + item.verified_files) / (2 * item.total_files) * 100))
}
export const migrationActive = (item: Migration) => !['completed', 'cancelled'].includes(item.state)
export type BackupHealth = {
  monitoring: boolean; alerts: string[]; retention_running: boolean
  last_database_at: string | null; last_full_at: string | null; last_heartbeat_at: string | null
  last_full_gap: { start: string; end: string; hours: number } | null
  special?: { at: string; status: 'running' | 'review' }
    | { at: string; status: 'success'; models: number; model_tags: number; migration_tags: number; migrations: number;
        observing: number; awaiting: number; approved: number } | null
  rollback?: { at: string; status: 'running' | 'review' }
    | { at: string; status: 'success'; upgrades: number; archives_removed: number; tags_removed: number } | null
  retention: { at: string; nas_enabled: boolean; upgrade_review: boolean; server_removed: number; nas_removed: number;
    server_protected: number; nas_protected: number; unmanaged: number } | null
}
const backupAlerts: Record<string, string> = translatedLabels({
  special_failed: '专项回滚材料核对或清理失败。请检查模型镜像、迁移记录、挂载和恢复验收，重新预演后再处理。',
  special_acceptance_required: '专项回滚材料已满观察期，请先完成最新完整备份的隔离恢复验收。',
  database_overdue: '超过 2 小时没有成功的数据库备份，请检查定时器和备份位置。',
  full_overdue: '超过 26 小时没有成功的完整备份，请检查任务记录并安排完整备份。',
  timer_stale: '超过 5 分钟未收到备份定时器心跳，请检查宿主机。',
  queue_stalled: '备份已等待超过 10 分钟，请检查宿主作业。',
  job_stalled: '备份已运行超过 30 分钟，请检查服务与挂载。',
  database_failed: '数据库备份失败或中断，请检查最近的任务记录。',
  full_failed: '完整备份失败或中断，请核实原因后重试。',
  sync_failed: '上次同步未完成，请检查目标位置后重新同步。',
  clock_skew: '备份时间晚于当前时间，请校准宿主机时钟。',
  retention_failed: '自动清理未完成，请核对挂载、文件摘要和升级保护记录。',
  rollback_failed: '应用回滚材料检查或清理未完成，请核对升级记录、源码包和镜像标签，重新预演后再处理。',
})
export const backupAlertLabel = (code: string) => backupAlerts[code] || tr('备份监测暂不可用，请检查服务。')
export const backupLabels: Record<string, string> = translatedLabels({ queued: '等待执行', running: '正在处理', success: '已完成', failed: '需要处理', interrupted: '执行中断', cancelled: '已取消' })
export const backupActive = (item: { state: string }) => ['queued', 'running'].includes(item.state)
export const backupKind = (kind: string) => ({ full: tr('完整备份'), database: tr('数据库备份'), sync: tr('同步副本') }[kind] || kind)
export function storageBytes(value: number): string {
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KiB`
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MiB`
  return `${(value / 1024 ** 3).toFixed(2)} GiB`
}
