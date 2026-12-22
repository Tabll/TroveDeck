import assert from 'node:assert/strict'
import test from 'node:test'
import { deviceDateTime, deviceDateTimeToISO, formatTimestamp } from '../src/datetime.ts'

test('the target instant determines the device offset across winter and summer', () => {
  process.env.TZ = 'America/New_York'
  assert.equal(deviceDateTime('2026-01-12T15:00:00Z'), '2026-01-12T10:00')
  assert.equal(deviceDateTime('2026-07-12T14:00:00Z'), '2026-07-12T10:00')
  assert.equal(deviceDateTimeToISO('2026-01-12T10:00'), '2026-01-12T15:00:00.000Z')
  assert.equal(deviceDateTimeToISO('2026-07-12T10:00'), '2026-07-12T14:00:00.000Z')
})

test('nonexistent spring-forward local times cannot silently shift a deadline', () => {
  process.env.TZ = 'America/New_York'
  assert.throws(() => deviceDateTimeToISO('2026-03-08T02:30'))
})

test('an Asia/Shanghai deadline survives edit without changing its instant', () => {
  process.env.TZ = 'Asia/Shanghai'
  assert.equal(deviceDateTime('2026-10-11T17:50:00Z'), '2026-10-12T01:50')
  assert.equal(deviceDateTimeToISO('2026-10-12T01:50'), '2026-10-11T17:50:00.000Z')
})

test('editing another field preserves the second occurrence of a fall-back wall time', () => {
  process.env.TZ = 'America/New_York'
  assert.equal(deviceDateTimeToISO('2026-11-01T01:30', '2026-11-01T06:30:00Z'), '2026-11-01T06:30:00.000Z')
})

test('the seconds editor preserves precision and the original repeated instant', () => {
  process.env.TZ = 'America/New_York'
  assert.equal(deviceDateTime('2026-11-01T06:30:45.123Z', true), '2026-11-01T01:30:45')
  assert.equal(deviceDateTimeToISO('2026-11-01T01:30:45', '2026-11-01T06:30:45.123Z'), '2026-11-01T06:30:45.123Z')
  assert.throws(() => deviceDateTimeToISO('2026-03-08T02:30:20'))
})

test('timestamps use the selected zone and exact sortable display, including midnight', () => {
  assert.equal(formatTimestamp('2026-10-11T16:00:02Z', 'Asia/Shanghai'), '2026-10-12 00:00:02')
  assert.equal(formatTimestamp('2026-07-12T14:03:09Z', 'America/New_York'), '2026-07-12 10:03:09')
  assert.equal(formatTimestamp(null), '—')
  assert.equal(formatTimestamp('invalid'), '—')
})
