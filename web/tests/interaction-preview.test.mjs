import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { activityLabel, advance, cancel, decide, initial, sequence } from '../lab/replay.ts'
import { matchStory, scenarios, stories } from '../lab/scenarios.ts'

const play = (beats, frame = initial()) => beats.reduce(advance, frame)
const review = story => play(sequence(story))

test('overlapping reads can finish out of order without moving their rows or starting a write', () => {
  const beats = sequence(stories.kyoto)
  const end = beats.findIndex(b => b.phase === 'tools') + 1
  const active = play(beats.slice(0, end))
  assert.match(activityLabel(active), /并行查询 2 项/)
  assert.deepEqual(active.tools.map(t => t.state), ['executing', 'executing'])
  assert.ok(active.tools.every(t => !t.preview.approval))
  const updated = advance(active, beats[end])
  assert.deepEqual(updated.tools.map(t => t.key), active.tools.map(t => t.key))
  assert.deepEqual(updated.tools.map(t => t.state), ['executing', 'completed'])
  assert.equal(activityLabel(updated), '正在检索知识库')
  assert.deepEqual(cancel(stories.kyoto, active).tools.map(t => t.state), ['canceled', 'canceled'])
})

test('the same synthetic tool is updated in place through playback; summary and reply are separate', () => {
  for (const story of scenarios) {
    let frame = initial()
    for (const beat of sequence(story)) {
      const previous = frame
      frame = advance(frame, beat)
      assert.equal(frame.run.event_seq, previous.run.event_seq + beat.events.length)
      assert.equal(new Set(frame.run.blocks.map(b => b.key)).size, frame.run.blocks.length)
      assert.ok(frame.tools.every(tool => !['pending', 'unknown'].includes(tool.state)))
      assert.ok(frame.answer.startsWith(previous.answer))
    }
    assert.equal(frame.answer, story.answer)
    assert.equal(frame.summary, story.summary)
    assert.deepEqual(frame.tools.map(b => b.name), story.calls.map(c => c.name))
    assert.ok(frame.tools.every(b => b.state === 'completed'))
    assert.equal(frame.run.state, story.proposal ? 'awaiting_approval' : 'completed')
    assert.equal(frame.attention?.state, story.proposal ? 'pending' : undefined)
  }
})

test('a decision applies once, preserves its target, and only the allowed internal write has a receipt', () => {
  const story = stories.kyoto
  const pending = review(story)
  const [allowed, done] = decide(story, pending, 'allow')
  const committing = advance(pending, allowed)
  assert.equal(committing.phase, 'executing')
  assert.deepEqual(decide(story, committing, 'allow'), [])
  assert.equal(cancel(story, committing), committing)
  const completed = advance(committing, done)
  assert.equal(completed.phase, 'completed')
  assert.equal(completed.tools.at(-1).state, 'completed')
  assert.deepEqual(completed.tools.at(-1).arguments, pending.attention.arguments)
  assert.equal(completed.tools.at(-1).key, pending.attention.key)
  assert.equal(completed.attention, undefined)
  assert.deepEqual(decide(story, completed, 'allow'), [])
  assert.equal(pending.attention.state, 'pending')
})

test('a declined or expired proposal cannot be replayed by a late decision', () => {
  for (const story of [stories.kyoto, stories.share]) {
    const pending = review(story)
    for (const [decision, state] of [['deny', 'denied'], ['expire', 'expired']]) {
      const result = play(decide(story, pending, decision), pending)
      assert.equal(result.phase, state)
      assert.equal(result.tools.at(-1).result, undefined)
      assert.equal(result.tools.at(-1).state, state)
      assert.equal(result.attention, undefined)
      assert.deepEqual(decide(story, result, 'allow'), [])
    }
  }
})

test('an external write with no acknowledgement stays visible outside history and is never replayed', () => {
  const story = stories.share
  const pending = review(story)
  const result = play(decide(story, pending, 'allow'), pending)
  assert.equal(result.phase, 'unknown')
  assert.equal(result.run.state, 'interrupted')
  assert.equal(result.attention.state, 'unknown')
  assert.equal(result.attention.id, pending.attention.id)
  assert.ok(!result.tools.some(t => t.id === result.attention.id))
  assert.deepEqual(decide(story, result, 'allow'), [])
  assert.equal(cancel(story, result), result)
})

test('stopping preserves already displayed output without leaving an active or pending tool', () => {
  for (const story of scenarios) {
    let frame = initial()
    for (const beat of sequence(story)) {
      const stopped = cancel(story, frame)
      assert.equal(stopped.phase, 'canceled')
      assert.equal(stopped.answer, frame.answer)
      assert.equal(stopped.attention, undefined)
      assert.ok(stopped.tools.every(t => !['pending', 'executing'].includes(t.state)))
      assert.deepEqual(decide(story, stopped, 'allow'), [])
      frame = advance(frame, beat)
    }
    if (story.proposal) assert.equal(cancel(story, frame).tools.at(-1).state, 'canceled')
  }
})

test('read errors short-circuit before the answer or any write; ledger amounts remain strings', () => {
  for (const story of scenarios) {
    const result = play(sequence(story, true))
    assert.equal(result.phase, 'failed')
    assert.equal(result.tools.at(-1).state, 'failed')
    assert.ok(result.tools.every(t => !t.preview.approval))
    assert.equal(result.answer, '')
    assert.equal(result.attention, undefined)
  }
  assert.deepEqual(decide(stories.ledger, review(stories.ledger), 'allow'), [])
  assert.match(review(stories.ledger).answer, /¥128\.00/)
})

test('example prompts resolve locally; unknown input has no implicit action', () => {
  for (const story of scenarios) assert.equal(matchStory(story.prompt), story.id)
  assert.equal(matchStory('同步行程到同行日历'), 'share')
  assert.equal(matchStory('无关内容'), null)
  const source = readFileSync(new URL('../lab/build.mjs', import.meta.url), 'utf8')
  assert.match(source, /connect-src 'none'/)
  assert.match(source, /envDir: false/)
})
