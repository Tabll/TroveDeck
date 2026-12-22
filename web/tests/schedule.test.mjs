import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive } from 'vue'
import { cloneDefinition, eventStateLabel, addDays, eventsOnDay, shiftSelection, viewDays } from '../src/schedule.ts'

test('month and week navigation preserve civil dates and clamp only the selected month', () => {
  assert.equal(shiftSelection('2028-01-31', 1, 'month'), '2028-02-29')
  assert.equal(shiftSelection('2026-12-31', 1, 'week'), '2027-01-07')
  assert.equal(addDays('2026-03-08', 1), '2026-03-09')
  const week = viewDays('2026-10-13', 'week')
  assert.equal(week[0].value, '2026-10-12')
  assert.equal(week.at(-1).value, '2026-10-18')
  assert.equal(viewDays('2026-10-13', 'month').length, 42)
})

test('multi-day events include intersecting civil days but not their exclusive midnight end', () => {
  const event = {id:'event',source:'event',state:'event',day:'2026-10-13',end_at:'2026-10-15T16:00:00Z'}
  assert.equal(eventsOnDay([event], '2026-10-14', 'Asia/Shanghai').length, 1)
  assert.equal(eventsOnDay([event], '2026-10-15', 'Asia/Shanghai').length, 1)
  assert.equal(eventsOnDay([event], '2026-10-16', 'Asia/Shanghai').length, 0)
  assert.equal(eventsOnDay([{...event,all_day:true}], '2026-10-14', 'Asia/Shanghai').length, 0)
})

test('date-only todo, finance and salary records never move with the viewing timezone', () => {
  const events = [{id:'todo',source:'todo',day:'2026-10-13'},{id:'transaction',source:'finance',day:'2026-10-13',start_at:'2026-10-12T16:00:00Z'},{id:'salary',source:'salary',day:'2026-10-13',state:'pending'}]
  assert.equal(eventsOnDay(events,'2026-10-13','America/Los_Angeles').length,3)
  assert.equal(eventsOnDay(events,'2026-10-12','America/Los_Angeles').length,0)
  assert.equal(eventStateLabel({source:'todo',state:'pending'}), '待处理')
  assert.equal(eventStateLabel({source:'salary',state:'pending'}), '待确认')
})

test('editing a reactive API definition keeps nested salary changes isolated until save', () => {
  const original = reactive({ title: '工资', salary: {benefits:[{employee_rate: '8'}], allowances:[{name:'餐补',amount:'500.00'}]}, start_at: '2026-10-31T09:20:45' })
  const draft = cloneDefinition(original)
  draft.salary.benefits[0].employee_rate = '12'
  assert.equal(original.salary.benefits[0].employee_rate, '8')
  draft.salary.allowances[0].amount = '600.00'
  assert.equal(original.salary.allowances[0].amount, '500.00')
  assert.equal(draft.start_at, '2026-10-31T09:20:45')
})
