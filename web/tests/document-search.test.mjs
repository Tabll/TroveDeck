import assert from 'node:assert/strict'
import test from 'node:test'
import { sourceLocation } from '../src/assistantResults.ts'
import {
  checkDocumentPage, checkedEvidence, coverageNotices, documentHref, evidenceQuery, freshnessLabel,
  groupEvidence, matchLabel, originalUnavailable, searchOptions, searchRequest, searchRoute,
} from '../src/documentSearch.ts'

test('server scopes apply before retrieval. Exact and human title searches use distinct paths', () => {
  const options = searchOptions({ q: '  CL-042 ', intent: 'exact', label: '售后', ancestor: 'root', format: 'html', days: '7' })
  const request = searchRequest('library', options, Date.UTC(2026, 1, 8))
  assert.deepEqual(request, {
    action: 'kb_search', params: { intent: 'exact', library_ids: ['library'], query: 'CL-042', top_k: 20,
      filters: {labels:['售后'], formats:['htm','html'], ancestor_id:'root',updated_since:'2026-02-01T00:00:00.000Z'} },
  })
  assert.equal(searchRequest('*', options).params.library_ids, null)
  const human = searchRequest('library', { ...options, intent: 'title' }, Date.UTC(2026, 1, 8))
  assert.equal(human.action, 'kb_list_documents')
  assert.equal(human.params.library_id,'library')
  assert.deepEqual(human.params.filters,request.params.filters)
  assert.deepEqual(searchOptions(searchRoute('library',options)), {...options,term:'CL-042'})
  assert.equal(searchOptions({ format:'constructor', days:'-1' }).format, '')
  const second = searchOptions({ q:'notes', intent:'title', page:'2' })
  assert.equal(searchRequest('library',second).params.offset,20)
  assert.equal(searchRoute('library',second).page,'2')
  assert.equal(searchOptions({ intent:'title',page:'1.5' }).page,1)
  assert.equal(searchOptions({ intent:'exact',page:'2' }).page,1)
})

test('grouping preserves rank, does not merge revisions and does not duplicate a chunk', () => {
  const one={ document_id:'d',revision:'r',chunk_id:'8' }
  const two={ ...one,chunk_id:'9' }
  const three={ ...one,revision:'r2',chunk_id:'10' }
  const other={ ...one,document_id:'e',chunk_id:'11' }
  assert.deepEqual(groupEvidence([one,other,two,three,one]), [[one,two],[other],[three]])
  assert.deepEqual(checkedEvidence(two,[one,two]),{selected:two,items:[one,two]})
  for(const rows of [[one],[two,two],[two,three],[one,two,other],[]]) assert.throws(()=>checkedEvidence(two,rows))
  checkDocumentPage({id:'d',revision:'r'},'d','r')
  assert.throws(()=>checkDocumentPage({id:'d',revision:'newer'},'d','r'))
  assert.throws(()=>checkDocumentPage({id:'other',revision:'r'},'d','r'))
})

test('canonical links never copy text, filters or the query, and pin only complete references', () => {
  const item={ document_id:'a&b',revision:'v/1',chunk_id:'c?', q:'sensitive',title:'private',text:'excerpt' }
  const url=new URL(documentHref(item),'https://example.test')
  assert.equal(url.pathname,'/app/knowledge')
  assert.deepEqual(Object.fromEntries(url.searchParams),{id:'a&b',revision:'v/1',chunk:'c?'})
  assert.deepEqual(evidenceQuery({...item,revision:null}),{id:'a&b'})
  assert.deepEqual(evidenceQuery({...item,chunk_id:null}),{id:'a&b',revision:'v/1'})
})

test('a parsed copy can be used only for a missing original, never for rejected access', () => {
  assert.equal(originalUnavailable({status:503,code:'source_offline'}),true)
  assert.equal(originalUnavailable({status:404,code:'revision_not_found'}),true)
  for(const error of [{status:404,code:'not_found'},{status:403,code:'source_offline'},new Error('offline'),null]) {
    assert.equal(originalUnavailable(error),false)
  }
})

test('locations, freshness, match reasons, fallback and incomplete indexing stay distinct', () => {
  assert.equal(sourceLocation({heading_path:['退款','时间'],table:1,row:3,chunk_position:44}),'退款 › 时间 · 表 1 · 第 3 行 · 片段 44')
  assert.equal(sourceLocation({line_start:8,line_end:14}),'源文件第 8–14 行')
  assert.equal(sourceLocation({sheet:'Sheet 1',row_start:3,row_end:3}),'Sheet 1 · 第 3 行')
  assert.equal(freshnessLabel({freshness:'current',is_active_revision:false}),'历史修订')
  assert.equal(freshnessLabel({freshness:'stale',is_active_revision:true}),'原件已有新版')
  assert.equal(freshnessLabel({freshness:'unknown'}),'原件版本未核实')
  assert.equal(matchLabel({match_reasons:['text','title']}),'正文原词 · 标题匹配')
  assert.deepEqual(coverageNotices({items:[],mode:'text-only',degraded:false}),[])
  const messages=coverageNotices({ items:[],mode:'text-only',degraded:true,coverage:{ total:5,indexed:4,unknown:1,stale:1,failed:1 }, candidate_limit_reached:true })
  assert.equal(messages.length,6)
})
