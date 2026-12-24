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
export const backupLabels: Record<string, string> = translatedLabels({ queued: '等待执行', running: '正在处理', success: '已完成', failed: '需要处理', interrupted: '执行中断', cancelled: '已取消' })
export const backupActive = (item: { state: string }) => ['queued', 'running'].includes(item.state)
export const backupKind = (kind: string) => ({ full: tr('完整备份'), database: tr('数据库备份'), sync: tr('同步副本') }[kind] || kind)
export function storageBytes(value: number): string {
  if (value < 1024) return `${value} B`
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KiB`
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MiB`
  return `${(value / 1024 ** 3).toFixed(2)} GiB`
}
