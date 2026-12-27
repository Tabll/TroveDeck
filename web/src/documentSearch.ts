import { tr, serviceText } from './i18n.ts'

export type SearchIntent = 'search' | 'exact' | 'title'
export type SearchOptions = {
  term: string
  intent: SearchIntent
  label: string
  format: string
  days: string
  ancestor: string
  page: number
}
export type EvidenceKey = { document_id: string; revision?: string | null; chunk_id?: string | null }
export type Evidence = EvidenceKey & {
  library_id: string
  title: string
  revision: string
  chunk_id: string
  location: Record<string, unknown>
  text: string
  freshness?: 'current' | 'stale' | 'unknown'
  historical?: boolean
  indexed_at?: string | null
  is_active_revision?: boolean
  match_reasons?: string[]
}
export type EvidencePage = { selected: Evidence; items: Evidence[] }
export type NavigationMatch = { document_id: string; title: string; library_id: string }
export type SearchResult = {
  items: Evidence[]
  title_matches?: NavigationMatch[]
  mode?: string
  degraded?: boolean
  notice?: string
  coverage?: { total: number; indexed: number; current: number; stale: number; unknown: number; failed: number }
  candidate_limit_reached?: boolean
  total?: number
}

const formats: Record<string, string[]> = {
  html: ['htm', 'html'], md: ['md'], txt: ['txt'], pdf: ['pdf'], docx: ['docx'], pptx: ['pptx'],
  sheet: ['csv', 'xlsx'], image: ['png', 'jpg', 'jpeg', 'webp'], code: ['py', 'js', 'ts', 'json', 'yaml', 'yml'],
}

export function searchOptions(params: Record<string, unknown>): SearchOptions {
  const value = (name: string) => typeof params[name] === 'string' ? params[name] : ''
  const page = Number(value('page'))
  return {
    term: value('q'), intent: params.intent === 'exact' || params.intent === 'title' ? params.intent : 'search',
    label: value('label'), format: Object.hasOwn(formats, value('format')) ? value('format') : '',
    days: ['7','30','90'].includes(value('days')) ? value('days') : '',
    ancestor: value('ancestor'),
    page: params.intent === 'title' && Number.isSafeInteger(page) && page >= 1 && page <= 5001 ? page : 1,
  }
}

export function searchRoute(space: string, options: SearchOptions): Record<string, string> {
  const { term, intent, label, format, days, ancestor } = options
  return Object.fromEntries(Object.entries({
    space, view: 'search', q: term.trim(), intent: intent === 'search' ? '' : intent, label: label.trim(), format, days, ancestor,
    page: intent === 'title' && options.page > 1 ? String(options.page) : '',
  }).filter(([, value]) => value))
}

export function searchRequest(space: string, o: SearchOptions, now = Date.now()) {
  const library = space && space !== '*' ? space : null
  const filters = {
    ...(o.label.trim() ? { labels: [o.label.trim()] } : {}),
    ...(o.format ? { formats: formats[o.format] } : {}),
    ...(o.days ? { updated_since: new Date(now - Number(o.days) * 86400000).toISOString() } : {}),
    ...(o.ancestor ? { ancestor_id: o.ancestor } : {}),
  }
  const query = o.term.trim()
  if (o.intent === 'title') return { action: 'kb_list_documents', params: {
    library_id: library, query, filters, limit: 20, offset: (o.page - 1) * 20, sort: 'title'
  } }
  return { action: 'kb_search', params: { library_ids: library ? [library] : null, query, intent: o.intent, top_k: 20, filters } }
}

export function groupEvidence(items: Evidence[]) {
  const groups = new Map<string, Evidence[]>()
  for (const item of items) {
    const key = item.document_id + ':' + item.revision
    const group = groups.get(key) ?? []
    if (!group.some(hit => hit.chunk_id === item.chunk_id)) group.push(item)
    groups.set(key, group)
  }
  return Array.from(groups.values())
}

export function evidenceQuery(item: EvidenceKey) {
  return { id: item.document_id, ...(item.revision ? { revision: item.revision, ...(item.chunk_id ? { chunk: item.chunk_id } : {}) } : {}) }
}

export function documentHref(item: EvidenceKey, trash = false) {
  const query = new URLSearchParams(evidenceQuery(item))
  if (trash) query.set('view', 'trash')
  return '/app/knowledge?' + query.toString()
}

export function checkedEvidence(key: EvidenceKey, items: Evidence[]): EvidencePage {
  const matches = items.filter(item => item.chunk_id === key.chunk_id)
  if (!key.document_id || !key.revision || !key.chunk_id || matches.length !== 1 ||
      items.some(item => !item.chunk_id || item.document_id !== key.document_id || item.revision !== key.revision)) {
    throw Error(tr('无法核对这条证据，请重新搜索。'))
  }
  return { selected: matches[0], items }
}

export function checkDocumentPage(data: {id: string; revision?: string}, id: string, revision?: string | null) {
  if (data.id !== id || (revision && data.revision !== revision)) throw Error(tr('无法核对这条证据，请重新搜索。'))
}

export function originalUnavailable(error: unknown) {
  if (!error || typeof error !== 'object' || !('code' in error) || !('status' in error)) return false
  return (error.status === 503 && error.code === 'source_offline') ||
    (error.status === 404 && error.code === 'revision_not_found')
}

export function freshnessLabel(item: Pick<Evidence, 'freshness' | 'historical' | 'is_active_revision'>) {
  if (item.freshness === 'stale') return tr('原件已有新版')
  if (item.freshness === 'unknown') return tr('原件版本未核实')
  if (item.is_active_revision === false || item.historical) return tr('历史修订')
  return ''
}

export function matchLabel(item: Evidence) {
  const reasons = item.match_reasons || []
  return [
    reasons.includes('text') && tr('正文原词'), reasons.includes('vector') && tr('向量匹配'), reasons.includes('title') && tr('标题匹配')
  ].filter(Boolean).join(' · ')
}

export function coverageNotices(result: SearchResult) {
  const values: string[] = []
  if (result.notice) values.push(serviceText(result.notice))
  else if (result.degraded) values.push(tr('检索已降级，当前只查原词。'))
  const c = result.coverage
  if (c) {
    if (c.total > c.indexed) values.push(tr('尚无索引的文档数为 {0}。', c.total - c.indexed))
    if (c.stale) values.push(tr('仍在使用旧版索引的文档数为 {0}。', c.stale))
    if (c.unknown) values.push(tr('版本未核实的文档数为 {0}。', c.unknown))
    if (c.failed) values.push(tr('处理失败的文档数为 {0}。', c.failed))
  }
  if (result.candidate_limit_reached) values.push(tr('候选结果可能不完整，试试缩小范围。'))
  return values
}
