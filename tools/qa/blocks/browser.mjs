// Opt-in, synthetic UI regression. No external traffic, saved login or production URL.
import assert from 'node:assert/strict'
import { existsSync, mkdirSync } from 'node:fs'
import { createRequire } from 'node:module'

const { chromium } = createRequire(import.meta.url)('playwright-core')
const base = 'http://127.0.0.1:18066'
const root = '.local/workspace-p2-preview'
assert(existsSync(root + '/workspace-seeded'), 'Start tools.qa.blocks.preview first')
process.umask(0o077)
mkdirSync(root + '/screens', { recursive: true, mode: 0o700 })
const browser = await chromium.launch({
  channel:'chrome', headless:true, args:['--disable-background-networking','--disable-component-update'],
})
const context = await browser.newContext({
  viewport:{width:1440,height:920}, locale:'zh-CN', permissions:['clipboard-read','clipboard-write'],
})
const page = await context.newPage()
const warnings = [], writes = []
let loggedIn=false
page.setDefaultTimeout(12000)
await context.route('**/*', route => {
  const url = new URL(route.request().url())
  if (url.protocol.startsWith('http') && url.origin !== base) return route.abort()
  return route.continue()
})
page.on('pageerror', error => warnings.push(error.name))
page.on('response', response => {
  const url = new URL(response.url())
  if (!loggedIn && response.status()===401 && url.pathname==='/api/v1/auth/me') return
  if (response.status() >= 400) warnings.push([response.status(), url.pathname.split('/').at(-1)])
  if (/\/(commands\/kb_publish_draft|decision)$/.test(url.pathname)) writes.push(url.pathname.split('/').at(-1))
})
page.on('request', r => {
  if (/\/query\/(kb_read_blocks|kb_preview_template|kb_template_pages)$/.test(new URL(r.url()).pathname)) {
    if (r.method() !== 'POST' || new URL(r.url()).search) warnings.push('private request in URL')
  }
})
const dialog = page.locator('.block-dialog')
const button = (name, parent = page) => parent.getByRole('button',{name,exact:true})
const text = (label, parent = page) => parent.getByText(label,{exact:true})
const block = i => dialog.locator('.block-list .block-row').nth(i-1)
const waitFor = path => page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1/' + path)
const editor = page.locator('.tiptap[contenteditable=true]')
const targetTitle = '季度回顾 · 改进计划'
const title = 'Web 简报 ' + Date.now().toString(36)
let copyPage = '', anchorUrl = ''
async function capture(label) {
  await page.screenshot({path:root + '/screens/' + label + '.png',animations:'disabled'})
  const overflow = await page.evaluate(() =>
    [...document.querySelectorAll('body,.block-dialog,.block-dialog .modal-body,.paragraph-change,.document-canvas,.document-relations,.document-prose')]
    .filter(node => node.clientWidth && node.scrollWidth > node.clientWidth + 1)
    .map(node => [node.tagName,node.className,node.scrollWidth,node.clientWidth]))
  assert.deepEqual(overflow, [], 'Horizontal overflow in ' + label + ' ' + JSON.stringify(overflow))
}

async function login() {
  await page.goto(base + '/app/knowledge')
  await page.locator('input[autocomplete=username]').fill('assistant-preview')
  const pass = page.locator('input[autocomplete=current-password]')
  await pass.fill('synthetic-assistant-password')
  const response = waitFor('auth/login')
  await pass.press('Enter')
  assert.equal((await response).status(), 200)
  loggedIn=true
  await page.locator('.document-workspace').waitFor()
}

async function locate() {
  await text(targetTitle).first().click()
  await page.locator('.relation-peer').filter({hasText:'售后操作指南'}).first().waitFor()
  await button('段落与 AI').click()
  await block(2).waitFor()
  assert.match(await block(2).innerText(),/退货/)
  await button('复制第 2 段链接',dialog).click()
  await text('段落链接已复制。',dialog).waitFor()
  anchorUrl = await page.evaluate(() => navigator.clipboard.readText())
  assert.equal(new URL(anchorUrl).origin,base)
  assert.deepEqual([...new URL(anchorUrl).searchParams.keys()],['id','block'])
  await dialog.locator('input[type=search]').fill('团队')
  await button('查找',dialog).click()
  await dialog.locator('.block-row').filter({hasText:'32'}).waitFor()
  await capture('desktop-table')
  await page.goto(anchorUrl)
  await page.locator('.block-highlight').waitFor()
  assert.equal(await page.locator('.block-highlight').getAttribute('data-kc-block'),new URL(anchorUrl).searchParams.get('block'))
  await page.locator('.relation-peer').filter({hasText:'售后操作指南'}).first().click()
  await page.locator('.relation-peer.is-live').filter({hasText:'七天'}).waitFor()
  await capture('live-excerpt')
  await page.locator('.document-prose a').filter({hasText:'最新处理要求'}).click()
  await page.locator('.block-highlight').waitFor()
  assert.match(await page.locator('.block-highlight').innerText(),/七天/)
  console.log('PASS full table, copy, stable anchor, backlink, live excerpt and forward link')
}

async function ask() {
  await button('段落与 AI').click()
  await block(1).locator('label').click()
  await button('交给助手 · 1 段',dialog).click()
  await button('只问选段',dialog).click()
  await dialog.locator('textarea').fill('这段话的时限是什么？')
  const pending = waitFor('assistant/paragraph-runs')
  await button('发送问题',dialog).click()
  const request = (await pending).request().postDataJSON()
  assert.equal(request.ask_only,true)
  assert.deepEqual(request.block_ids,[new URL(anchorUrl).searchParams.get('block')])
  await dialog.getByText('合成回答仅核对选段。',{exact:false}).waitFor()
  assert.equal(writes.length,0)
  await capture('ask-only')
  await button('返回',dialog).click()
  await button('交给助手 · 1 段',dialog).click()
  assert.equal(await dialog.locator('textarea').inputValue(),'')
  await dialog.locator('textarea').fill('继续核对这一段。')
  await button('发送问题',dialog).click()
  await dialog.getByText('合成回答仅核对选段。',{exact:false}).waitFor()
  await button('关闭',dialog).click()
  console.log('PASS ask-only sends one chosen block, no mutation')
}

async function stopAtCompletion() {
  // Keep the first completed GET in flight until the user clicks Stop.
  // Deliver it during the POST and let the real server return the final state.
  const completed = Promise.withResolvers(), release = Promise.withResolvers()
  const pattern = '**/api/v1/assistant/runs/*'
  let held = false
  await page.route(pattern, async route => {
    if (held) return route.continue()
    const response = await route.fetch()
    if ((await response.json()).state === 'completed') {
      held = true
      completed.resolve()
      await release.promise
    }
    await route.fulfill({response})
  })
  await page.route(pattern + '/stop', async route => {
    const finalGet = page.waitForResponse(pattern)
    release.resolve()
    await finalGet
    await route.continue()
  }, {times:1})
  try {
    await button('生成修改建议',dialog).click()
    await Promise.race([completed.promise, page.waitForTimeout(20000).then(() => {
      throw new Error('Expected a completed model response before cancellation')
    })])
    const stopped = page.waitForResponse(pattern + '/stop')
    await button('停止',dialog).click()
    assert.equal((await stopped).status(),200)
  } finally {
    release.resolve()
    await page.unroute(pattern)
  }
}

async function propose(reject) {
  await page.goto(base + '/app/knowledge?id=' + new URL(anchorUrl).searchParams.get('id'))
  await button('段落与 AI').click()
  for (const i of [2,3]) await block(i).locator('label').click()
  await button('交给助手 · 2 段',dialog).click()
  await dialog.locator('textarea').fill('分别润色所选两段，保留原来的时限。')
  if (reject) await stopAtCompletion()
  else await button('生成修改建议',dialog).click()
  const changes = dialog.locator('.paragraph-change')
  await changes.nth(1).waitFor({timeout:30000})
  assert.equal(await changes.count(),2)
  assert.match(await changes.first().innerText(),/七天/)
  assert.equal(await button('采纳 0 项并另存草稿',dialog).isDisabled(),true)
  if (reject) {
    await button('拒绝提案',dialog).click()
    await button('确认拒绝整份提案',dialog).click()
    await changes.first().waitFor({state:'detached'})
    console.log('PASS stop racing with completion still shows the proposal, rejection creates no draft')
    return
  }
  await changes.first().locator('label').click()
  await page.setViewportSize({width:390,height:844})
  await capture('phone-review')
  await button('采纳 1 项并另存草稿',dialog).click()
  await editor.waitFor()
  const html = await editor.innerHTML()
  assert.match(html, /合成建议/)
  assert.match(html, /<strong>七天<\/strong>/)
  assert.match(html, /负责人每周检查服务记录/)
  assert.equal(html.match(/合成建议/g).length,1)
  assert.match(html, /<table/)
  assert.deepEqual(writes,['decision','decision'])
  await button('收起').click()
  await page.goto(anchorUrl)
  await page.locator('.block-highlight').waitFor()
  assert.doesNotMatch(await page.locator('.document-prose').innerText(),/合成建议/)
  await page.setViewportSize({width:1440,height:920})
  console.log('PASS selective adoption creates a separate rich draft and leaves the source untouched')
}

async function placeCaret(row, offset) {
  // OS-level line and document navigation can be remapped by the host.
  // Place the native DOM caret, then send real editing keys through Chrome.
  await row.click()
  await row.evaluate(async (el, pos) => {
    const text = el.firstChild
    el.closest('[contenteditable=true]').focus()
    getSelection().collapse(text, pos ?? text.textContent.length)
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    if (getSelection().anchorNode !== text || getSelection().anchorOffset !== (pos ?? text.textContent.length)) {
      throw new Error('Editor lost the insertion point before typing')
    }
  }, offset)
}

async function templates() {
  await page.goto(base + '/app/knowledge')
  await button('空间模板').click()
  const template = dialog.locator('.template-list-row').filter({hasText:'项目简报'}).first()
  await button('使用模板',template).click()
  const inputs = dialog.locator('input:not([type=checkbox])')
  await inputs.nth(0).fill(title)
  await inputs.nth(1).fill('合成 <X> 计划')
  await inputs.nth(2).fill('Iris')
  await button('预览文字',dialog).click()
  await dialog.locator('.template-preview').filter({hasText:'负责人 Iris'}).waitFor()
  await capture('template-fields')
  const create = waitFor('commands/kb_use_template')
  await button('创建私人草稿',dialog).click()
  assert.equal((await create).request().postDataJSON().search_enabled,false)
  await editor.waitFor()
  assert.match(await editor.innerText(),/合成 <X> 计划/)
  assert.equal(await editor.locator('x').count(),0)
  await placeCaret(editor.locator('p').last())
  await page.keyboard.press('Enter')
  await page.waitForFunction(() => {
    const el = document.querySelector('.tiptap[contenteditable=true]')
    return el?.lastElementChild?.textContent==='' && el.lastElementChild.contains(getSelection().anchorNode)
  })
  await page.keyboard.type('/')
  await button('输入 /').click()
  await page.waitForFunction(() => document.activeElement.matches('.tiptap[contenteditable=true]'))
  await page.keyboard.press('Backspace')
  await page.keyboard.type('/docs')
  assert.match(await editor.innerText(),/\/docs/)
  await page.keyboard.press('Enter')
  await page.keyboard.type('[[')
  const row = dialog.locator('.block-list .block-row').filter({hasText:targetTitle}).first()
  await button('选段落',row).click()
  await dialog.locator('label').filter({hasText:'在阅读页同步显示原段落'}).click()
  await block(2).click()
  await editor.locator('a').waitFor()
  assert.equal(await editor.locator('a').getAttribute('href'),new URL(anchorUrl).pathname+new URL(anchorUrl).search+'&embed=1')
  await capture('link-in-draft')
  const publishing = waitFor('commands/kb_publish_draft')
  await button('发布文档').click()
  const response = await publishing
  assert.equal(response.status(),200)
  copyPage = (await response.json()).document.id
  await page.locator('.relation-peer.is-live').filter({hasText:'七天'}).waitFor()
  await button('段落链接').click()
  await block(2).waitFor()
  assert.equal(await dialog.locator('.block-row label').count(),0)
  await button('关闭',dialog).click()
  await button('空间模板').click()
  await button('页面汇总',template).click()
  await dialog.getByText(title,{exact:true}).waitFor()
  assert.match(await dialog.innerText(), /Iris/)
  await capture('template-report')
  await page.goto(anchorUrl)
  await page.locator('.relation-peer').filter({hasText:title}).waitFor()
  assert.ok(copyPage)
  assert.deepEqual(writes,['decision','decision','kb_publish_draft'])
  console.log('PASS template preview, escaped values, slash command, [[, user publication, private page and rollup')
}

async function republish() {
  // Change only the private template instance created in this browser run.
  await page.goto(base + '/app/knowledge?id=' + copyPage)
  const original = page.locator('.document-prose p').filter({hasText:'负责人 Iris'}).first()
  await original.waitFor()
  const id = await original.getAttribute('data-kc-block')
  assert.match(id, /^[0-9a-f-]{36}$/)
  await button('编辑文档').click()
  await editor.waitFor()
  const focused = editor.locator('[data-kc-block="' + id + '"]')
  await placeCaret(focused, 3)
  await page.keyboard.press('Enter')
  assert.equal(await focused.count(), 1)
  assert.equal(await focused.innerText(), '负责人')
  assert.equal((await focused.evaluate(node => node.nextElementSibling.textContent)).trim(), 'Iris')
  const publishing = waitFor('commands/kb_publish_draft')
  await button('发布文档').click()
  const result = await publishing
  assert.equal(result.status(), 200)
  assert.equal((await result.json()).document.id, copyPage)
  await page.locator('.relation-peer.is-live').waitFor()
  await page.goto(base + '/app/knowledge?id=' + copyPage + '&block=' + id)
  const current = page.locator('.block-highlight')
  await current.waitFor()
  assert.equal(await current.innerText(), '负责人')
  const right = await current.evaluate(node => ({
    id:node.nextElementSibling.getAttribute('data-kc-block'),
    label:node.nextElementSibling.textContent.trim(),
  }))
  assert.equal(right.label, 'Iris')
  assert.ok(right.id && right.id !== id)
  await page.locator('.relation-peer.is-live').filter({hasText:'七天'}).waitFor()
  await capture('split-published')
  console.log('PASS real editor split, republish, old link and fresh sibling identity')
}

async function layouts() {
  await page.setViewportSize({width:320,height:680})
  await page.goto(anchorUrl)
  await page.locator('.block-highlight').waitFor()
  await capture('phone-anchor')
  await button('段落与 AI').click()
  await block(1).waitFor()
  await capture('phone-blocks')
  await page.evaluate(() => localStorage.setItem('trove.interface.language','en'))
  await page.route('**/api/v1/auth/me', async route => {
    const response = await route.fetch()
    const json = await response.json()
    await route.fulfill({ response, json:{...json,theme_mode:'dark'} })
  })
  await page.setViewportSize({width:390,height:844})
  await page.goto(base + '/app/knowledge?id=' + copyPage)
  await page.locator('.relation-peer.is-live').waitFor()
  await capture('phone-english-dark')
  await button('Paragraph links').click()
  await block(2).waitFor()
  await capture('phone-english-blocks')
  console.log('PASS small phone, desktop, English and dark preference')
}

try {
  await login()
  await locate()
  await ask()
  await propose(true)
  await propose(false)
  await templates()
  await republish()
  await layouts()
  assert.deepEqual(warnings,[])
} catch (error) {
  await page.screenshot({path:root + '/screens/failure.png',animations:'disabled'})
  throw error
} finally {
  await browser.close()
}
