import assert from 'node:assert/strict'
import test from 'node:test'
import { effectScope } from 'vue'
import { useReadState } from '../src/readState.ts'

function setup() {
  const scope = effectScope()
  const reader = scope.run(useReadState)
  return { ...reader, stop: () => scope.stop() }
}

function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

test('initial failure never commits fabricated empty data', async () => {
  const reader = setup()
  let committed = false
  assert.equal(await reader.run(async () => { throw new Error('Failed to fetch') }, () => { committed = true }), false)
  assert.equal(committed, false)
  assert.equal(reader.state.ready, false)
  assert.equal(reader.state.pending, false)
  assert.match(reader.state.error, /网络未连接/)
  reader.stop()
})

test('failed refresh preserves last successful data and recovery clears the error', async () => {
  const reader = setup()
  let value
  await reader.run(async () => '42.01', next => { value = next })
  await reader.run(async () => { throw new Error('暂时不可用') }, next => { value = next }, true)
  assert.equal(value, '42.01')
  assert.equal(reader.state.ready, true)
  assert.equal(reader.state.error, '暂时不可用')
  const retry = deferred()
  const pending = reader.run(() => retry.promise, next => { value = next }, true)
  assert.equal(reader.state.quiet, false, 'retry after failure must have visible feedback')
  assert.equal(reader.state.pending, true)
  retry.resolve('50.00')
  assert.equal(await pending, true)
  assert.equal(value, '50.00')
  assert.equal(reader.state.error, '')
  reader.stop()
})

test('late success or failure cannot replace the latest filter result', async () => {
  const reader = setup()
  const first = deferred(), second = deferred(), third = deferred()
  const commits = []
  const one = reader.run(() => first.promise, value => commits.push(value))
  const two = reader.run(() => second.promise, value => commits.push(value))
  const three = reader.run(() => third.promise, value => commits.push(value))
  third.resolve('new-filter')
  assert.equal(await three, true)
  second.resolve('old-filter')
  first.reject(new Error('older request failed'))
  assert.equal(await two, false)
  assert.equal(await one, false)
  assert.deepEqual(commits, ['new-filter'])
  assert.equal(reader.state.error, '')
  assert.equal(reader.state.pending, false)
  reader.stop()
})

test('leaving a page prevents a pending read from committing', async () => {
  const reader = setup()
  const request = deferred()
  let committed = false
  const pending = reader.run(() => request.promise, () => { committed = true })
  reader.stop()
  request.resolve('old-page')
  assert.equal(await pending, false)
  assert.equal(committed, false)
})
