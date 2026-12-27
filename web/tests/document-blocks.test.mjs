import assert from 'node:assert/strict'
import { test } from 'node:test'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<!DOCTYPE html><body/>',{url:'http://localhost/app/knowledge'})
for (const key of ['window','document','Element','HTMLElement','Node','NodeFilter','DOMParser','MutationObserver','getComputedStyle']) globalThis[key] = dom.window[key]
const { fitsEditorBody, pageLink, parsePageLink, linkText, paragraphInput, paragraphDecision } = await import('../src/documentBlocks.ts')
const { sanitizeArticle, clipboardArticle } = await import('../src/richArticle.ts')
const id = crypto.randomUUID(), block = crypto.randomUUID(), href = pageLink(id,block,true)

test('canonical page, paragraph and excerpt links are scoped IDs, not arbitrary paths', () => {
  assert.deepEqual(parsePageLink(pageLink(id)),{id,block:undefined,embedded:false})
  assert.equal(parsePageLink(pageLink(id,block)).embedded,false)
  assert.deepEqual(parsePageLink(href),{id,block,embedded:true})
  for(const value of ['javascript:void(0)','https://localhost'+href,'/'+href,href+'#x',href+'&token=a',pageLink(id)+'&embed=1',pageLink(id)+'&block=injected']) {
    assert.equal(parsePageLink(value),null)
    assert.throws(()=>linkText({href:value,label:'label'},'markdown'))
  }
  assert.throws(()=>pageLink('x'))
  assert.throws(()=>pageLink(id,undefined,true))
  assert.equal(linkText({href,label:'[试验]\n*<a>'},'markdown'),'[\\[试验\\] \\*\\<a\\>]('+href+')')
  assert.equal(linkText({href,label:'名称'},'text'),'名称 '+href+' ')
})

test('editing retains canonical block markers and copies strip identities while keeping references', () => {
  const html='<p data-kc-block="'+block+'"><a href="'+href+'">见此</a></p><p data-kc-block="untrusted">原句</p>'
  const parse=body=>new DOMParser().parseFromString(body,'text/html')
  const original=parse(sanitizeArticle(html))
  assert.equal(original.querySelector('p').dataset.kcBlock,block)
  assert.equal(original.querySelectorAll('[data-kc-block]').length,1)
  const copy=parse(clipboardArticle(html,'').html)
  assert.equal(copy.querySelector('[data-kc-block]'),null)
  assert.equal(copy.querySelector('a').getAttribute('href'),href)
})

test('paragraph run only sends selected current IDs plus the page baseline and instruction', () => {
  const doc={id,content_hash:'h',lifecycle_version:7}, b={document_id:id,block_id:block,editable:true,text:'private'}
  const send=(items,ask=false)=>paragraphInput(doc,items,ask,'model','  润色  ')
  assert.deepEqual(send([b]),{document_id:id,expected_hash:'h',expected_version:7,block_ids:[block],ask_only:false,connection_id:'model',instruction:'润色'})
  for(const selected of [[],[b,b],[{...b,document_id:crypto.randomUUID()}],[{...b,editable:false}],Array.from({length:21},()=>({...b,block_id:crypto.randomUUID()}))])assert.throws(()=>send(selected))
  assert.equal(send([{...b,editable:false}],true).ask_only,true)
})

test('approval requires explicitly selected changes, and a stale proposal can still be rejected', () => {
  const a={state:'proposed',kind:'paragraphs',version:2,fingerprint:'proof',payload:{library_id:'lib',changes:[{},{}]}}
  const indexes=[1]
  const decision=paragraphDecision(a,indexes)
  indexes.push(0)
  assert.deepEqual(decision,{expected_version:2,fingerprint:'proof',operation:'paragraphs',library_id:'lib',confirmed:true,selected:[1]})
  for(const selected of [[],[2],[-1],[0,0],[0.5]])assert.throws(()=>paragraphDecision(a,selected))
  for(const patch of [{conflict:'changed'},{source_unavailable:true},{kind:'draft'},{state:'accepted'}])assert.throws(()=>paragraphDecision({...a,...patch},[0]))
  assert.deepEqual(paragraphDecision({...a,conflict:'changed'},[],true),{fingerprint:'proof',expected_version:2,operation:'reject',confirmed:false})
})

test('editor budgets count Unicode bytes and only credit distinct block markers in HTML',()=>{
  const original='<p>正文</p>', size=new TextEncoder().encode(original).length
  const marked=original.replace('<p>','<p data-kc-block="'+block+'">')
  assert.equal(fitsEditorBody(marked,'html',size),true)
  assert.equal(fitsEditorBody(marked,'text',size),false)
  assert.equal(fitsEditorBody(marked,'html',size-1),false)
  assert.equal(fitsEditorBody(marked.repeat(2),'html',size*2),false)
  assert.equal(fitsEditorBody(marked+marked.replace(block,id),'html',size*2),true)
  assert.equal(fitsEditorBody(marked.replace(block,'invalid'),'html',size),false)
})
