import { applyAssistantEvent, turnPresentation } from '../src/assistant.ts'
import type { Story, Tool } from './scenarios.ts'

export type Phase = 'queued' | 'thinking' | 'tools' | 'writing' | 'pending' | 'executing'
  | 'completed' | 'denied' | 'unknown' | 'canceled' | 'expired' | 'failed'
export type Decision = 'allow' | 'deny' | 'expire'
export type ToolBlock = {
  key: string
  id: string
  kind: 'tool'
  name: string
  state: string
  preview: { label: string; stream_key: string; approval: boolean; risk?: string }
  arguments: Tool['args']
  result?: { message: string }
}
type TextBlock = { key: string; kind: 'text' | 'reasoning'; text: string }
type Run = { state: string; event_seq: number; blocks: (TextBlock | ToolBlock)[] }
export type Frame = {
  phase: Phase
  summary: string
  answer: string
  tools: ToolBlock[]
  attention?: ToolBlock
  run: Run
}
export type Beat = {
  phase: Phase
  delay: number
  events: { kind: string; payload: object }[]
}

const status = (state: string) => ({ kind: 'status', payload: { state } })
const delta = (type: TextBlock['kind'], text: string) => ({
  kind: 'delta', payload: { type, key: type === 'reasoning' ? '1:summary' : '2:text', delta: text },
})
function tool(call: Tool, index: number, state: string) {
  const approval = 'risk' in call
  const id = 'demo-' + index
  return { kind: 'tool', payload: {
    id, state, name: call.name, arguments: call.args,
    preview: { label: call.label, approval, risk: approval ? call.risk : undefined,
      stream_key: (approval ? '3:' : '1:') + id },
    result: ['completed', 'unknown'].includes(state) ? { message: call.result } : undefined,
  } }
}

export function initial(): Frame {
  return { phase: 'queued', summary: '', answer: '', tools: [],
    run: { state: 'queued', event_seq: 0, blocks: [] } }
}

// The review supplies timing and fixtures. The existing event merger handles identity
// and replacement, including moving pending/unknown calls outside collapsed activity.
export function advance(frame: Frame, beat: Beat): Frame {
  const run = { ...frame.run, blocks: frame.run.blocks.map(item => ({ ...item })) }
  for (const event of beat.events) applyAssistantEvent(run, { ...event, seq: run.event_seq + 1 }, [])
  const { attention, activity } = turnPresentation(run)
  const text = (kind: string) => run.blocks.find((b): b is TextBlock => b.kind === kind)?.text ?? ''
  return { run, phase: beat.phase, summary: text('reasoning'), answer: text('text'),
    tools: activity.filter((b: ToolBlock | TextBlock) => b.kind === 'tool'), attention: attention[0] }
}

export function sequence(story: Story, fault = false): Beat[] {
  const beats: Beat[] = [
    { phase: 'thinking', delay: 360, events: [status('running')] },
    { phase: 'thinking', delay: 760, events: [delta('reasoning', story.summary)] },
  ]
  // In the travel example independent reads overlap. The calendar answers first.
  const paired = story.id === 'kyoto'
  if (paired) {
    const [notes, dates] = story.calls
    beats.push(
      { phase: 'tools', delay: 1300, events: [tool(notes!, 0, 'executing'), tool(dates!, 1, 'executing')] },
      { phase: 'tools', delay: 1160, events: [tool(dates!, 1, 'completed')] },
      { phase: 'tools', delay: 480, events: [tool(notes!, 0, 'completed')] },
    )
  }
  for (const [i, call] of story.calls.entries()) {
    if (paired && i < 2) continue
    beats.push({ phase: 'tools', delay: i ? 300 : 1300, events: [tool(call, i, 'executing')] })
    if (fault && i === story.calls.length - 1) {
      beats.push({ phase: 'failed', delay: 1150, events: [tool(call, i, 'failed'), status('failed')] })
      return beats
    }
    beats.push({ phase: 'tools', delay: 1080, events: [tool(call, i, 'completed')] })
  }
  // A few batches per sentence, matching the UI's incremental rendering contract.
  for (let start = 0; start < story.answer.length; start += 4) {
    beats.push({ phase: 'writing', delay: start ? 115 : 380,
      events: [delta('text', story.answer.slice(start, start + 4))] })
  }
  if (story.proposal) {
    beats.push({ phase: 'pending', delay: 440,
      events: [tool(story.proposal, story.calls.length, 'pending'), status('awaiting_approval')] })
  } else beats.push({ phase: 'completed', delay: 320, events: [status('completed')] })
  return beats
}

export function decide(story: Story, frame: Frame, decision: Decision): Beat[] {
  if (frame.phase !== 'pending' || !story.proposal || frame.attention?.state !== 'pending') return []
  const action = (state: string) => tool(story.proposal!, story.calls.length, state)
  if (decision === 'deny') return [{ phase: 'denied', delay: 0, events: [action('denied'), status('completed')] }]
  if (decision === 'expire') return [{ phase: 'expired', delay: 0, events: [action('expired'), status('interrupted')] }]
  return [
    { phase: 'executing', delay: 0, events: [action('executing'), status('running')] },
    story.id === 'share'
      ? { phase: 'unknown', delay: 1250, events: [action('unknown'), status('interrupted')] }
      : { phase: 'completed', delay: 920, events: [action('completed'), status('completed')] },
  ]
}

export function cancel(story: Story, frame: Frame): Frame {
  if (!['queued', 'thinking', 'tools', 'writing', 'pending'].includes(frame.phase)) return frame
  const calls = [...story.calls, story.proposal]
  const events = calls.flatMap((call, i) => call && frame.run.blocks.some(b =>
    b.kind === 'tool' && b.id === 'demo-' + i && ['executing', 'pending'].includes(b.state))
    ? [tool(call, i, 'canceled')] : [])
  return advance(frame, { phase: 'canceled', delay: 0, events: [...events, status('canceled')] })
}

export function activityLabel(frame: Frame) {
  const active = frame.tools.filter(b => b.state === 'executing')
  const current = active[0]
  const labels: Record<Phase, string> = {
    queued: '正在准备', thinking: '正在思考', tools: active.length > 1 ? '正在并行查询 ' + active.length + ' 项'
      : current ? '正在' + current.preview.label : '正在整理资料',
    writing: '正在整理回答', pending: '等待确认', executing: '正在' + (current?.preview.label ?? '执行'),
    completed: '已完成', denied: '已拒绝写入', canceled: '已停止', failed: '读取未完成',
    unknown: '结果待核对', expired: '确认已过期',
  }
  return labels[frame.phase]
}
