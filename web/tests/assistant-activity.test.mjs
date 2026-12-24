import assert from 'node:assert/strict'
import { test } from 'node:test'
import { applyAssistantEvent } from '../src/assistant.ts'
import { describeActivity, traceItem, progressLabel } from '../src/assistantActivity.ts'
import { appearanceFrom, readAppearance, saveAppearance } from '../src/assistantAppearance.ts'

const tool = (id, state) => ({
  key: '1:' + id, id, kind: 'tool', name: 'kb_search', state,
  preview: { label: '查询资料', stream_key: '1:' + id },
})
const initial = () => ({ state: 'running', created_at: '2026-10-01T19:16:00Z', blocks: [], event_seq: 0 })

test('status follows observed events and never invents a timer or a hidden thought', () => {
  const run = initial()
  const event = (kind, payload) => applyAssistantEvent(run, { seq: run.event_seq + 1, kind, payload }, [])
  assert.equal(describeActivity(run).summary, '正在处理')
  event('delta', { type: 'reasoning', key: '1:summary', delta: '查看返回的资料。' })
  assert.equal(describeActivity(run).summary, '正在思考')
  event('delta', { type: 'tool_stream', key: '1:a', name: 'kb_search', delta: '{"query":' })
  assert.equal(describeActivity(run).summary, '正在准备工具')
  event('tool', tool('a', 'executing'))
  event('tool', tool('b', 'executing'))
  event('tool_progress', { id: 'b', progress: 0, total: 4, message: '读取中' })
  const live = describeActivity(run)
  assert.equal(live.summary, '正在同时调用 2 个工具')
  assert.deepEqual(live.rows.map(r => r.key), ['1:summary', '1:a', '1:b'])
  assert.equal(live.rows[2].detail, '读取中 · 0 / 4')
  event('tool', { ...tool('b', 'completed'), result: { items: [{}], has_more: true } })
  assert.equal(describeActivity(run).summary, '查询资料')
  assert.equal(describeActivity(run).rows[2].detail, '返回 1 项，还有更多')
  event('tool', tool('a', 'failed'))
  event('delta', { type: 'text', key: '2:body', delta: '根据检索结果' })
  assert.equal(describeActivity(run).summary, '正在回复')
  event('status', { state: 'completed', finished_at: '2026-10-01T19:17:07Z' })
  const done = describeActivity(run)
  assert.equal(done.summary, '2 次工具调用 · 1 次失败 · 1 分 7 秒')
  assert.equal(done.live, false)
  assert.equal(done.final[0].text, '根据检索结果')
  assert.equal(done.rows.length, 3)
})

test('approvals stay outside expandable details and a rejected operation is never counted as executed', () => {
  for (const [state, label] of [['pending', '等待你的确认'], ['unknown', '结果待核对']]) {
    const result = describeActivity({ ...initial(), blocks: [tool('a', state)] })
    assert.equal(result.live, false)
    assert.equal(result.summary, label)
    assert.deepEqual(result.rows, [])
    assert.equal(result.attention[0].state, state)
  }
  const result = describeActivity({ state: 'completed', blocks: ['denied','expired','canceled'].map(state => tool(state, state)) })
  assert.equal(result.summary, '执行过程')
  assert.equal(result.rows.length, 3)
  assert.equal(describeActivity({ state: 'completed', blocks: [] }).summary, '已完成')
  assert.equal(describeActivity({ ...initial(), context_info: { state: 'compacting' } }).summary, '正在整理上下文')
})

test('a truncated tool result and untrusted call arguments never leak into the activity subtitle', () => {
  const entry = { ...tool('a', 'completed'), arguments: { private: 'not-for-preview' },
    result: { items: [{ title: 'not-for-preview' }], truncated: true } }
  assert.equal(traceItem(entry).detail, '仅返回部分结果')
  assert.equal(traceItem({ ...entry, result: { message: 'not-for-preview' } }).detail, '')
  assert.equal(traceItem({ ...entry, name: 'secrets_list' }).icon, 'secret')
  assert.equal(progressLabel({ progress: 0 }), '0')
  assert.equal(progressLabel(), '')
})

test('local preferences keep only recognized visual choices, scoped to the signed-in user', t => {
  const data = new Map()
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original)
    else delete globalThis.localStorage
  })
  const storage = { getItem: id => data.get(id), setItem: (id, value) => data.set(id, value) }
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storage })
  const defaults = { layout: 'flow', mark: 'bloom', reduced: false, collapsed: false }
  const custom = { layout: 'desk', mark: 'wave', reduced: true, collapsed: true }
  assert.deepEqual(appearanceFrom({ layout: '__proto__', mark: 'bad', reduced: '1', collapsed: 1 }), defaults)
  saveAppearance('a', { ...custom, prompt: 'must not be stored', source_scope: { mode: 'all' } })
  assert.deepEqual(JSON.parse([...data.values()][0]), custom)
  assert.deepEqual(readAppearance('b'), defaults)
  assert.deepEqual(readAppearance('a'), custom)
  data.set('trovedeck.ui.a', '}')
  assert.deepEqual(readAppearance('a'), defaults)
  storage.getItem = storage.setItem = () => { throw Error('denied') }
  assert.doesNotThrow(() => saveAppearance('a', custom))
  assert.deepEqual(readAppearance('a'), defaults)
})
