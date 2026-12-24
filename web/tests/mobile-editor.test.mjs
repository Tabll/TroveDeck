import assert from 'node:assert/strict'
import { test, after } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="toolbar"></div><div id="errors"></div><main id="content"></main></body>', { url: 'https://appassets.androidplatform.net/assets/editor/index.html', pretendToBeVisual: true })
for (const key of ['window','document','Element','HTMLElement','Node','NodeFilter','DOMParser','MutationObserver','getComputedStyle','KeyboardEvent','Event']) globalThis[key] = dom.window[key]
globalThis.requestAnimationFrame = dom.window.requestAnimationFrame.bind(dom.window)
globalThis.cancelAnimationFrame = dom.window.cancelAnimationFrame.bind(dom.window)
globalThis.ResizeObserver = class { observe() {} disconnect() {} }
const messages = []
window.nativeEditor = { postMessage: raw => messages.push(JSON.parse(raw)) }
let source = stripTypeScriptTypes(readFileSync(new URL('../src/mobile/editor.ts', import.meta.url), 'utf8'))
source = source.replace("import './style.css'", '')
source = source.replace(/from '([^']+)'/g, (_, name) => {
  const resolved = name.startsWith('../') ? new URL(`../src/${name.slice(3)}.ts`, import.meta.url).href : import.meta.resolve(name)
  return `from '${resolved}'`
})
await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'))
after(() => dom.window.close())

test('late native state echoes cannot erase a rich-text edit or reset composition', async () => {
  const original = { mode:'edit', body:'<p>开始编辑</p>', dark:false, documentKey:'first' }
  window.kc.configure(original)
  const pixel = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
  window.kc.insertImage(pixel)
  assert.equal(document.querySelectorAll('.tiptap img').length, 1)
  window.kc.configure({ ...original, fontSize:32, dark:true }) // A delayed native render carries older body text.
  const snapshot = JSON.parse(window.kc.snapshot())
  assert.ok(snapshot.html.includes(pixel), 'The late echo erased the new image')
  assert.equal(document.documentElement.style.fontSize, '32px')
  assert.equal(document.documentElement.dataset.theme, 'dark')
  const documentNode = document.querySelector('.tiptap')
  const sent = messages.length
  window.kc.configure({ ...original, language:'en', body:'<p>Stale echo</p>' })
  assert.equal(document.documentElement.lang, 'en')
  assert.equal(documentNode, document.querySelector('.tiptap'))
  assert.equal(documentNode.getAttribute('aria-label'), 'Article body')
  assert.equal(document.querySelector('#toolbar [data-label="粗体"]').title, 'Bold')
  assert.deepEqual(JSON.parse(window.kc.snapshot()), snapshot)
  assert.equal(messages.length, sent)
  window.kc.configure({ ...original, language:'zh-CN' })
  assert.equal(documentNode.getAttribute('aria-label'), '文章正文')
  assert.equal(document.querySelector('#toolbar [data-label="粗体"]').title, '粗体')
  assert.deepEqual(JSON.parse(window.kc.snapshot()), snapshot)
  window.kc.configure({ ...original, documentKey:'another', body:'<p>另一份文章</p>' })
  assert.equal(document.querySelectorAll('.tiptap img').length, 0)
  assert.ok(JSON.parse(window.kc.snapshot()).html.includes('另一份文章'))
})

test('reading tables scroll independently and rendered content cannot introduce scripts', () => {
  window.kc.configure({ mode:'html', body:'<script>window.evil=true</script><table><tr><td>可读表格</td></tr></table>', dark:false, documentKey:'read' })
  assert.equal(document.querySelectorAll('#content script').length, 0)
  assert.equal(document.querySelector('.table-scroll').getAttribute('tabindex'), '0')
  assert.equal(window.evil, undefined)
  window.kc.configure({ mode:'html', body:'<table><tr><td>登录 {0}</td></tr></table>', language:'en', dark:false, documentKey:'read' })
  assert.equal(document.querySelector('.table-scroll').getAttribute('aria-label'), 'Table, scroll horizontally')
  assert.equal(document.querySelector('.table-scroll td').textContent, '登录 {0}')
})
