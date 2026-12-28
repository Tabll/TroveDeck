import assert from 'node:assert/strict'
import test from 'node:test'
import { migrationProgress, migrationActive, backupAlertLabel } from '../src/storage.ts'

test('backup alerts distinguish lost timer, data loss window and interrupted cleanup without reflecting input', () => {
  assert.match(backupAlertLabel('timer_stale'), /5 分钟/)
  assert.match(backupAlertLabel('full_overdue'), /26 小时/)
  assert.match(backupAlertLabel('database_overdue'), /2 小时/)
  assert.match(backupAlertLabel('full_failed'), /中断/)
  assert.match(backupAlertLabel('retention_failed'), /清理/)
  assert.match(backupAlertLabel('rollback_failed'), /镜像标签/)
  assert.match(backupAlertLabel('special_failed'), /专项回滚/)
  assert.match(backupAlertLabel('special_acceptance_required'), /隔离恢复/)
  assert.doesNotMatch(backupAlertLabel('untrusted-value'), /untrusted-value/)
})

test('migration progress separates copying, verification and final switch verification', () => {
  const item = { state: 'copying', phase: 'copying', total_files: 10, copied_files: 5, verified_files: 0 }
  assert.equal(migrationProgress(item), 25)
  assert.equal(migrationProgress({ ...item, state: 'verifying', copied_files: 10, verified_files: 4 }), 70)
  assert.equal(migrationProgress({ ...item, state: 'switching', copied_files: 10, verified_files: 4 }), 40)
  assert.equal(migrationProgress({ ...item, state: 'ready' }), 100)
  assert.equal(migrationProgress({ ...item, total_files: 0 }), 0)
})

test('paused and failed migrations retain the write fence until resumed or cancelled', () => {
  for (const state of ['paused', 'failed', 'ready', 'switching']) assert.equal(migrationActive({ state }), true)
  for (const state of ['completed', 'cancelled']) assert.equal(migrationActive({ state }), false)
})
