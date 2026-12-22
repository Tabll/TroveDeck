import assert from 'node:assert/strict'
import test from 'node:test'
import { JSDOM } from 'jsdom'
const dom=new JSDOM('')
Object.assign(globalThis,{window:dom.window,document:dom.window.document,DOMParser:dom.window.DOMParser,NodeFilter:dom.window.NodeFilter})
const {documentBody,documentTemplates,parseLabels,documentStatus}=await import('../src/documentWorkspace.ts')

test('reading and table of contents share stable unique heading anchors without active HTML',()=>{
  const result=documentBody('<h2 id="bad">重复标题</h2><p>正文</p><h3>重复标题</h3><script>evil()</script><img src="https://tracker.example/pixel" onerror="evil()">','html')
  const page=new DOMParser().parseFromString(result.html,'text/html')
  assert.deepEqual(result.headings.map(x=>x.id),['document-heading-0','document-heading-1'])
  for(const h of result.headings)assert.equal(page.getElementById(h.id).textContent,h.title)
  assert.equal(page.querySelectorAll('script,[onerror],img[src^="http"]').length,0)
  assert.equal(result.minutes,1)
})

test('Markdown reads as rich text with navigable headings and safe links; plain text stays plain',()=>{
  const result=documentBody('# 标题\n\n**重点**\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n[x](javascript:alert(1))','markdown')
  const page=new DOMParser().parseFromString(result.html,'text/html')
  assert.equal(page.querySelector('strong').textContent,'重点')
  assert.equal(page.querySelectorAll('td').length,2)
  assert.equal(page.querySelector('a[href^="javascript:"]'),null)
  assert.equal(result.headings[0].level,1)
  assert.equal(documentBody('<script>plain</script>','text').html,'')
})

test('templates have readable outlines and labels are trimmed and deduplicated',()=>{
  for(const template of documentTemplates.filter(x=>x.id!=='blank'))assert.ok(documentBody(template.body,'html').headings.length>=3)
  assert.deepEqual(parseLabels(' 项目,设计，项目， , 会议 '),['项目','设计','会议'])
  assert.equal(documentStatus({status:'ready',search_enabled:false}),'已就绪')
  assert.equal(documentStatus({status:'ready',purge_requested_at:'now',purge_error:'source_offline'}),'等待清理')
})
