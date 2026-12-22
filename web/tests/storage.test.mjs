import assert from 'node:assert/strict'
import test from 'node:test'
import { migrationProgress, migrationActive } from '../src/storage.ts'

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
