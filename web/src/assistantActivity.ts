import { runDuration, stateLabel, turnPresentation } from './assistant.ts'

type ActivityBlock = {
  key: string
  kind: 'reasoning' | 'text' | 'tool_stream' | 'tool'
  name?: string
  text?: string
  state?: string
  preview?: { label?: string; approval?: boolean; targets?: { title?: string }[] }
  progress?: { message?: string; progress?: number; total?: number }
  result?: { items?: unknown[]; truncated?: boolean; message?: string; has_more?: boolean }
}

export type TraceItem = {
  key: string
  label: string
  detail?: string
  state?: string
  icon: 'reasoning' | 'text' | 'search' | 'calendar' | 'article' | 'stat' | 'book' | 'transactions'
    | 'task' | 'share' | 'secret' | 'tool' | 'web'
}

function iconFor(name: string): TraceItem['icon'] {
  if (name.startsWith('calendar_')) return 'calendar'
  if (name.startsWith('todo_') || name === 'assistant_propose_todos') return 'task'
  if (name.startsWith('finance_')) {
    if (name.includes('statistic')) return 'stat'
    return name.includes('transaction') ? 'transactions' : 'book'
  }
  if (name.startsWith('secrets_')) return 'secret'
  if (name.startsWith('web_')) return 'web'
  if (name.includes('search') || name.includes('find')) return 'search'
  if (name.startsWith('kb_') || name === 'assistant_propose_document') return 'article'
  return 'tool'
}

export function progressLabel(progress?: ActivityBlock['progress']) {
  if (!progress) return ''
  const amount = progress.progress == null ? '' : progress.total
    ? progress.progress + ' / ' + progress.total : String(progress.progress)
  return [progress.message, amount].filter(Boolean).join(' · ')
}

function toolDetail(block: ActivityBlock) {
  if (block.state === 'completed') {
    if (block.result?.truncated) return '仅返回部分结果'
    if (Array.isArray(block.result?.items)) return '返回 ' + block.result.items.length + ' 项' + (block.result.has_more ? '，还有更多' : '')
  }
  if (block.state === 'executing' && block.progress) return progressLabel(block.progress)
  // Only display server-provided, permission-checked targets outside the details.
  const targets = block.preview?.targets
  if (targets?.length) return targets.length === 1 ? targets[0].title : targets.length + ' 个对象'
  return ''
}

export function traceItem(block: ActivityBlock): TraceItem {
  const { key, kind, name = '' } = block
  if (kind === 'reasoning') return { key, icon: kind, label: '思考摘要', detail: block.text?.trim().slice(0, 64) }
  if (kind === 'text') return { key, icon: kind, label: '过程说明' }
  if (kind === 'tool_stream') return { key, icon: iconFor(name), label: '准备工具', detail: name }
  return { key, icon: iconFor(name), label: block.preview?.label || name || '工具调用',
    detail: toolDetail(block), state: block.state }
}

export function describeActivity(run: {
  state: string; blocks: ActivityBlock[]; context_info?: { state?: string }
  created_at?: string; finished_at?: string
}) {
  const { final, activity, attention } = turnPresentation(run)
  const tools = run.blocks.filter(item => item.kind === 'tool')
  const executing = tools.filter(item => item.state === 'executing')
  const failures = tools.filter(item => item.state === 'failed').length
  const pending = run.state === 'awaiting_approval' || attention.some((item: ActivityBlock) => item.state === 'pending')
  const unknown = attention.some((item: ActivityBlock) => item.state === 'unknown')
  const live = !pending && !unknown && ['queued', 'running'].includes(run.state)
  function status() {
    if (unknown) return '结果待核对'
    if (pending) return '等待你的确认'
    if (!live) {
      const calls = tools.filter(item => item.state === 'completed' || item.state === 'failed')
      const count = calls.length ? calls.length + ' 次工具调用' : activity.length ? '执行过程' : ''
      return [run.state !== 'completed' && stateLabel[run.state], count, failures && failures + ' 次失败',
        runDuration(run)].filter(Boolean).join(' · ') || stateLabel[run.state] || '已结束'
    }
    if (run.context_info?.state === 'compacting') return '正在整理上下文'
    if (executing.length > 1) return '正在同时调用 ' + executing.length + ' 个工具'
    if (executing.length) return executing[0].preview?.label || '正在调用工具'
    if (tools.some(tool => tool.state === 'approved')) return '已允许，等待执行'
    if (run.state === 'queued') return '正在准备'
    if (final.length) return '正在回复'
    const tail = run.blocks.at(-1)
    if (tail?.kind === 'tool_stream' || tail?.state === 'proposed') return '正在准备工具'
    if (tail?.kind === 'reasoning') return '正在思考'
    return tools.length ? '正在整理结果' : '正在处理'
  }
  return {
    final: final as ActivityBlock[], activity: activity as ActivityBlock[], attention,
    rows: (activity as ActivityBlock[]).map(traceItem),
    summary: status(), live, pending, unknown, failures,
  }
}
