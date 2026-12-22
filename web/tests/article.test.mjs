import assert from 'node:assert/strict'
import test from 'node:test'
import { JSDOM } from 'jsdom'
const dom = new JSDOM('')
Object.assign(globalThis, { window:dom.window, document:dom.window.document, DOMParser:dom.window.DOMParser, NodeFilter:dom.window.NodeFilter })
const { clipboardArticle, sanitizeArticle, publicLink, imagePlaceholder } = await import('../src/richArticle.ts')

test('clipboard preserves headings, tables, emphasis, inherited typography and relative links', () => {
  const {html,images} = clipboardArticle('<article style="color:#975b3e;font-family:serif;font-size:18px"><h2>中文标题</h2><p style="text-align:center"><strong>重点</strong>正文 <a href="../reference">来源</a></p><ul><li>第一项</li></ul><table><tr><th>项目</th><th>状态</th></tr><tr><td>甲</td><td>完成</td></tr></table></article>', 'https://example.org/articles/one')
  assert.equal(images.length,0)
  for(const token of ['<h2>','<table>','<strong>','<li>','font-size: 18px','font-family: serif','text-align: center','href="https://example.org/reference"']) assert.ok(html.includes(token), token)
})

test('remote, lazy and inline pictures become inert, identifiable import placeholders', () => {
  const {html,images}=clipboardArticle(`<p>图注</p><img src="/one.png" alt="第一张"><img data-src="https://cdn.example.org/two.png"><img src="${imagePlaceholder}">`, 'https://example.org/article')
  assert.equal(images.length,3)
  assert.equal(images[0].source,'https://example.org/one.png')
  assert.equal(images[1].source,'https://cdn.example.org/two.png')
  assert.equal(images[2].source,imagePlaceholder)
  assert.equal(new Set(images.map(x=>x.id)).size,3)
  const parsed=new DOMParser().parseFromString(html,'text/html')
  for(const img of parsed.querySelectorAll('img')) {
    assert.equal(img.getAttribute('src'),imagePlaceholder)
    assert.ok(img.getAttribute('data-pending-id'))
  }
  assert.equal(clipboardArticle('<img src="relative.png">','').images[0].source,'missing:')
})

test('HTML cleanup strips active content, handlers, external images, unsafe CSS and unsafe links', () => {
  const html=sanitizeArticle('<script>evil()</script><svg onload="evil()"></svg><iframe src="https://example.org"></iframe><p style="position:fixed;color:red;background-image:url(https://example.org/track);font-size:999999px" onclick="evil()">文字</p><a href="javascript:evil()">链接</a><img src="https://example.org/p.png" onerror="evil()">')
  for(const token of ['<script','<svg','<iframe','onclick','onerror','javascript:','position:','url(','999999','src="https:']) assert.ok(!html.includes(token),token)
  assert.ok(html.includes('文字') && html.includes('图片未归档'))
})

test('saved rich HTML keeps embedded pictures and safe formatting across repeated cleanup', () => {
  const html=`<h2>照片笔记</h2><p style="color:rgb(151,91,62);text-align:center"><u>加下划线</u></p><img src="${imagePlaceholder}" width="400" alt="图片"><a href="https://example.org/">原文</a>`
  const clean=sanitizeArticle(html)
  assert.equal(sanitizeArticle(clean),clean)
  assert.ok(clean.includes(imagePlaceholder) && clean.includes('<u>') && clean.includes('noopener noreferrer'))
})

test('source and hyperlink helpers reject credentials, code and incomplete URLs', () => {
  for(const url of ['javascript:alert(1)','file:///tmp/a','https://user:password@example.org','example.org/a','http://[']) assert.equal(publicLink(url),'')
  assert.equal(publicLink('../b','https://example.org/a/one'),'https://example.org/b')
})
