import assert from 'node:assert/strict'
import test from 'node:test'
import { amountText, chartScale, comparison, heatLevel, periodRange, rangeDays, shiftDate, waterfallSteps } from '../src/analytics.ts'

test('analytics labels preserve large exact decimal strings and currency precision', () => {
  assert.equal(amountText('999999999999999.99', 'CNY'), '¥ 999,999,999,999,999.99')
  assert.equal(amountText('-12345.001', 'KWD'), 'KWD -12,345.001')
  assert.equal(amountText('42', 'JPY'), 'JPY 42')
})
test('date presets include today and handle leap days, year changes and DST', () => {
  process.env.TZ = 'America/New_York'
  assert.deepEqual(periodRange('previous', '2024-03-15'), { from: '2024-02-01', through: '2024-02-29' })
  assert.deepEqual(periodRange('quarter', '2026-01-03'), { from: '2025-11-01', through: '2026-01-03' })
  assert.deepEqual(periodRange('lastyear', '2025-01-02'), { from: '2024-01-01', through: '2024-12-31' })
  assert.equal(rangeDays('2024-01-01', '2024-12-31'), 366)
  assert.equal(rangeDays('2026-03-01', '2026-03-31'), 31)
  assert.equal(rangeDays('2026-02-30', '2026-03-01'), 0)
  assert.equal(shiftDate('2026-12-31', 1), '2027-01-01')
  assert.equal(shiftDate('2026-03-07', 2), '2026-03-09')
})
test('chart domains include zero, negative refunds and all-zero periods without NaN', () => {
  for (const values of [[], [0, 0], [-100, -25], [-45, 140], [.01, .02]]) {
    const scale = chartScale(values)
    assert.ok(scale.max > scale.min)
    assert.ok(scale.min <= Math.min(0, ...values) && scale.max >= Math.max(0, ...values))
    assert.ok(scale.ticks.every(Number.isFinite))
  }
  const zoom = chartScale([240000, 242000, 250000], false)
  assert.ok(zoom.min > 0 && zoom.min < 240000 && zoom.max > 250000)
})
test('heat levels preserve zero and remain useful with an outlier such as rent', () => {
  const values = [10, 30, 60, 100, 2800]
  assert.equal(heatLevel(0, values), 0)
  assert.deepEqual(values.map(n => heatLevel(n, values)), [1, 1, 2, 3, 4])
})
test('comparisons never present invented percentages for zero or negative baselines', () => {
  assert.equal(comparison('0', '0'), '与上期持平')
  assert.equal(comparison('20', '0'), '上期为零或负值，不计算增幅')
  assert.equal(comparison('20', '-10'), '上期为零或负值，不计算增幅')
  assert.equal(comparison('20', '40'), '较上期减少 50.0%')
})
test('salary waterfall subtracts deductions, keeps signed adjustments and anchors totals at zero', () => {
  const steps = waterfallSteps([{ label: '应发', value: '10500', total: true }, { label: '缴纳', value: '-1000' }, { label: '税', value: '-300' }, { label: '差额', value: '-50' }, { label: '实发', value: '9150', total: true }])
  assert.deepEqual(steps.map(s => [s.from, s.to]), [[0, 10500], [10500, 9500], [9500, 9200], [9200, 9150], [0, 9150]])
})
