import { tr, translatedLabels, language } from './i18n.ts'
export const activeStates = ['queued', 'running', 'awaiting_approval']
export const stateLabel: Record<string,string> = translatedLabels({ queued:'正在准备', running:'正在处理', awaiting_approval:'等待你的审批', completed:'已完成', failed:'执行未完成', canceled:'已停止', interrupted:'已中断', proposed:'准备调用', pending:'等待审批', approved:'已允许', executing:'正在调用', denied:'已拒绝', expired:'已过期', unknown:'结果待核对' })
export const metricLabels: Record<string,string> = translatedLabels({ input_tokens:'输入', output_tokens:'输出', cache_read_tokens:'缓存读取', cache_write_tokens:'缓存写入', uncached_input_tokens:'未缓存输入', reasoning_tokens:'思考', total_tokens:'合计' })
export const effortLabels: Record<string,string> = translatedLabels({default:'模型默认',none:'关闭思考',minimal:'最少',low:'低',medium:'中',high:'高',xhigh:'更高',max:'最高'})
export function applyAssistantEvent(run: any, event: any, usage: any[]) {
  if (event.seq <= run.event_seq) return false
  if (event.seq !== run.event_seq + 1) throw new Error(tr('事件序号不连续，请重新载入对话'))
  const p = event.payload
  if (event.kind === 'delta') {
    let block = run.blocks.find((b:any) => b.key === p.key)
    if (!block) { block = {key:p.key,kind:p.type,text:''}; run.blocks.push(block) }
    block.text += p.delta || ''
    if (p.name) block.name = p.name
  } else if (event.kind === 'tool') {
    const key = p.preview.stream_key || p.id
    const index = run.blocks.findIndex((b:any) => b.key === key)
    const block = {kind:'tool',key,...p}
    if (index < 0) run.blocks.push(block); else run.blocks[index] = block
  } else if (event.kind === 'status') { run.state = p.state; run.error = p.error; if(p.finished_at)run.finished_at=p.finished_at }
  else if (event.kind === 'usage') {
    const index = usage.findIndex(u => u.id === p.id)
    if (index < 0) usage.push(p); else usage[index] = p
  } else if (event.kind === 'tool_progress') {
    const block = run.blocks.find((b:any) => b.id === p.id)
    if (block) block.progress = p
  } else if (event.kind === 'capability') run.capability_report = p
  else if (event.kind === 'context') run.context_info = p
  else if (event.kind === 'memory') run.memory_candidate = p
  else if (event.kind === 'sources') {
    const byId=new Map((run.sources||[]).map((source:any)=>[source.id,source]))
    for(const source of p.items)byId.set(source.id,source)
    run.sources=[...byId.values()]
  }
  else if (event.kind === 'artifact') {
    const items=run.artifacts||[],index=items.findIndex((item:any)=>item.id===p.id)
    if(index<0)items.push(p);else items[index]=p
    run.artifacts=items
  }
  else if (event.kind === 'notice') run.notice = p.message
  run.event_seq = event.seq
  return true
}
export const tokenText = (n: number | null | undefined) => n == null ? tr('未提供') : n.toLocaleString(language.value)

export function turnTokenUsage(items: {total_tokens?:number|null;complete?:boolean}[]) {
  const reported = items.filter(item => item.total_tokens != null)
  return {
    total: reported.length ? reported.reduce((sum,item) => sum + item.total_tokens!, 0) : null,
    incomplete: items.some(item => !item.complete || item.total_tokens == null),
  }
}

export type AssistantImage = {id:string; name:string; url:string; status?:'uploading'|'ready'|'failed'; error?:string; file?:File; size?:number}
export const moduleLabels:Record<string,string> = translatedLabels({knowledge:'知识库',todos:'待办',finance:'账本',calendar:'日历',secret_metadata:'凭据目录（无明文）',web:'联网搜索与网页读取'})
export function turnPresentation(run:any) {
  const blocks = run.blocks || []
  const lastRound = blocks.reduce((max:number,b:any) => Math.max(max, Number(b.key?.split(':')[0]) || 0), 0)
  const tail = blocks.filter((b:any) => Number(b.key?.split(':')[0]) === lastRound)
  const finalKeys = new Set(tail.some((b:any)=>['tool','tool_stream'].includes(b.kind)) ? [] : tail.filter((b:any)=>b.kind==='text').map((b:any)=>b.key))
  return {
    final: blocks.filter((b:any)=>finalKeys.has(b.key)),
    activity: blocks.filter((b:any)=>!finalKeys.has(b.key) && !(b.kind==='tool' && ['pending','unknown'].includes(b.state))),
    attention: blocks.filter((b:any)=>b.kind==='tool' && ['pending','unknown'].includes(b.state)),
  }
}
export function runDuration(run:any) {
  if(!run.finished_at) return ''
  const seconds = Math.max(0,Math.round((Date.parse(run.finished_at)-Date.parse(run.created_at))/1000))
  if(!Number.isFinite(seconds)) return ''
  return seconds>=60 ? tr('{0} 分 {1} 秒', Math.floor(seconds/60), seconds%60) : tr('{0} 秒', seconds)
}
