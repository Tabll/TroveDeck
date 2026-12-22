import assert from 'node:assert/strict'
import test from 'node:test'
import { monthDays, normalizeDateInput, parseDate, shiftMonth } from '../src/calendar.ts'

test('civil dates validate leap years without rolling invalid dates into another month', () => {
  assert.ok(parseDate('2024-02-29'))
  assert.equal(parseDate('2026-02-29'), null)
  assert.equal(parseDate('2026-04-31'), null)
  assert.equal(parseDate('2026-13-01'), null)
  assert.equal(parseDate('0000-01-01'), null)
  assert.ok(parseDate('0099-01-01'))
})

test('calendar weeks cross month and year boundaries in order, also across DST', () => {
  process.env.TZ = 'America/New_York'
  const january = monthDays(2026, 0)
  assert.equal(january[0].value, '2025-12-29')
  assert.equal(january.at(-1).value, '2026-02-08')
  assert.equal(new Set(monthDays(2026, 2).map(x => x.value)).size, 42)
  assert.deepEqual(shiftMonth(2026, 0, -1), { year: 2025, month: 11 })
  assert.deepEqual(shiftMonth(2026, 11, 1), { year: 2027, month: 0 })
})

test('typed picker input accepts precise seconds but rejects invalid time and ambiguous dates', () => {
  assert.equal(normalizeDateInput('2026-10-12 09:20:45', true), '2026-10-12T09:20:45')
  assert.equal(normalizeDateInput('2026-10-12T09:20', true), '2026-10-12T09:20:00')
  assert.equal(normalizeDateInput('2026-10-12 24:00:00', true), null)
  assert.equal(normalizeDateInput('2026-10-12 09:60:00', true), null)
  assert.equal(normalizeDateInput('2026-02-30 09:20:00', true), null)
  assert.equal(normalizeDateInput('10/12/2026'), null)
  assert.equal(normalizeDateInput('2026-10-12 09:20:00'), null)
})
