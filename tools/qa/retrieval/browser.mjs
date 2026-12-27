// Optional development-only test. Run against the prepared synthetic mobile preview.
import assert from 'node:assert/strict'
import { existsSync, mkdirSync } from 'node:fs'
import { createRequire } from 'node:module'

const { chromium } = createRequire(import.meta.url)('playwright-core')
const root = '.local/retrieval-mobile'
const base = 'http://127.0.0.1:18066'
const offline = process.argv.includes('--offline')
process.umask(0o077)
assert.ok(existsSync(root + '/prepared'), 'Run the local retrieval preview and prepare it first')
mkdirSync(root + '/screens', { recursive: true, mode: 0o700 })
const browser = await chromium.launch({
  channel: 'chrome', headless: true, args: ['--disable-background-networking', '--disable-component-update'],
})
const context = await browser.newContext({
  viewport: { width: 1440, height: 920 }, permissions: ['clipboard-read', 'clipboard-write'], locale: 'zh-CN',
})
const page = await context.newPage()
const errors = []
const requests = []
page.setDefaultTimeout(15000)
page.on('pageerror', error => errors.push(error.name))
page.on('request', request => {
  const url = new URL(request.url())
  if (!url.pathname.endsWith('kb_search')) return
  if (request.method() !== 'POST' || url.search) errors.push('query in API URL')
  else requests.push(request.postDataJSON())
})
await context.route('**/*', route => {
  const url = new URL(route.request().url())
  return url.protocol.startsWith('http') && url.origin !== base ? route.abort() : route.continue()
})
const button = name => page.getByRole('button', { name, exact: true })
const combo = name => page.getByRole('combobox', { name, exact: true })
const option = name => page.getByRole('option', { name, exact: true })
const term = page.locator('.evidence-search .document-title-search input')
const status = page.locator('.evidence-status')
const excerpt = page.locator('.evidence-preview .is-selected')
const prose = page.locator('.document-prose')
async function search(q) {
  await term.fill(q)
  await term.press('Enter')
  await status.waitFor()
}
async function capture(name) {
  await page.screenshot({ path: root + '/screens/' + name + '.png', animations: 'disabled' })
  const sizes = await page.evaluate(() => [
    [document.body.scrollWidth, window.innerWidth],
    ...Array.from(document.querySelectorAll('.document-canvas,.document-space-content,.evidence-preview,.evidence-search'),
      element => [element.scrollWidth, element.clientWidth]),
  ])
  for (const [width, available] of sizes) assert.ok(width <= available + 1, 'Overflow in ' + name)
}
async function signIn() {
  await page.goto(base + '/app/knowledge')
  await page.locator('input[autocomplete=username]').fill('assistant-preview')
  const password = page.locator('input[autocomplete=current-password]')
  await password.fill('synthetic-assistant-password')
  const response = page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1/auth/login')
  await password.press('Enter')
  assert.equal((await response).status(), 200, 'Synthetic login failed. Check preview and rate limits.')
  await page.locator('.document-workspace').waitFor()
  await page.goto(base + '/app/knowledge?space=*&view=search')
}
async function exercise() {
  await search('CL-042')
  assert.equal(requests.at(-1).library_ids, null)
  await page.locator('.document-search-hit').filter({ hasText: '收件与退款进度' }).first().waitFor()
  if (offline) {
    assert.match(await status.innerText(), /模型或索引暂不可用/)
    await capture('offline')
  } else {
    assert.match(await status.innerText(), /混合检索/)
  }
  await capture('desktop-results')
  await combo('查找方式').click()
  await option('按原词找').click()
  await combo('文件格式').click()
  await option('页面').click()
  await combo('按标签筛选').fill('售后')
  await button('搜索').click()
  await status.waitFor()
  const request = requests.at(-1)
  assert.deepEqual(request.filters, { labels: ['售后'], formats: ['htm', 'html'] })
  assert.equal(request.intent, 'exact')
  assert.equal(await page.locator('.document-search-hit').count(), 1)
  await button('查看原文与上下文').first().click()
  await excerpt.waitFor()
  assert.match(await excerpt.innerText(), /CL-042/)
  await button('查看上下文').click()
  const preview = await page.locator('.evidence-preview').innerText()
  assert.match(preview, /核对前文。/)
  assert.match(preview, /核对后文。/)
  assert.equal(await button('编辑文档').count(), 0)
  await button('复制证据链接').click()
  await page.getByText('证据链接已复制。', { exact: true }).first().waitFor()
  const canonical = new URL(await page.evaluate(() => navigator.clipboard.readText()))
  assert.deepEqual([...canonical.searchParams.keys()], ['id', 'revision', 'chunk'])
  assert.equal(canonical.origin, base)
  assert.equal(canonical.searchParams.get('chunk'), new URL(page.url()).searchParams.get('chunk'))
  await capture('desktop-evidence')
  await button('返回搜索结果').click()
  await status.waitFor()
  assert.equal(await term.inputValue(), 'CL-042')
  assert.equal(await combo('按标签筛选').inputValue(), '售后')
  await page.setViewportSize({ width: 390, height: 844 })
  await capture('phone-results')
  await button('查看原文与上下文').first().click()
  await button('查看上下文').click()
  await capture('phone-context')
  await button('打开当前文档').click()
  await button('编辑文档').waitFor()
  assert.equal(new URL(page.url()).searchParams.has('revision'), false)
  await page.goto(canonical.href)
  await excerpt.waitFor()
  assert.match(await excerpt.innerText(), /CL-042/)

  // An authorization error must clear the protected view. Only an unavailable same-version
  // original allows an already authorized excerpt to remain visible.
  const original = '**/api/v1/query/kb_read_article?*'
  for (const [status, code] of [[503, 'source_offline'], [404, 'revision_not_found']]) {
    await page.route(original, route => route.fulfill({
      status, json: { error: { code, message: 'Synthetic missing original' } },
    }), { times: 1 })
    await page.goto(canonical.href)
    await page.getByText(/原件暂不可读/).first().waitFor()
    assert.match(await excerpt.innerText(), /CL-042/)
    assert.equal(await prose.count(), 0)
  }
  for (const [status, code] of [[404, 'not_found'], [403, 'forbidden']]) {
    await page.route(original, route => route.fulfill({
      status, json: { error: { code, message: 'Synthetic denied read' } },
    }), { times: 1 })
    await page.goto(canonical.href)
    await page.getByText('Synthetic denied read').first().waitFor()
    assert.equal(await excerpt.count(), 0)
    assert.equal(await prose.count(), 0)
  }
  canonical.searchParams.set('chunk', 'mismatched')
  await page.goto(canonical.href)
  await page.getByText(/片段不存在/).first().waitFor()
  assert.equal(await prose.count(), 0)

  await page.goto(base + '/app/knowledge?view=search&space=*&intent=exact')
  await search('七个自然日')
  await page.getByText('原件已有新版', { exact: true }).first().waitFor()
  await button('查看原文与上下文').first().click()
  await excerpt.waitFor()
  assert.match(await prose.innerText(), /七个自然日/)
  assert.match(await page.locator('.document-reader-meta').innerText(), /解析于/)
  await capture('phone-stale')
  await button('打开当前文档').click()
  await button('编辑文档').waitFor()
  assert.match(await prose.innerText(), /十个自然日/)

  await page.goto(base + '/app/knowledge?view=search&space=*')
  await combo('查找方式').click()
  await option('仅标题').click()
  const previous = requests.length
  await search('机位素材记录')
  await page.locator('.evidence-navigation button').first().click()
  assert.match(await prose.innerText(), /内部机位/)
  await page.goto(base + '/app/knowledge?view=search&space=*&intent=title')
  await search('验收目录')
  assert.equal(await page.locator('.evidence-navigation button').count(), 20)
  await button('下一页').click()
  await page.getByText('验收目录 21', { exact: true }).first().waitFor()
  assert.equal(await page.locator('.evidence-navigation button').count(), 1)
  assert.equal(new URL(page.url()).searchParams.get('page'), '2')
  await button('上一页').click()
  await page.getByText('验收目录 01', { exact: true }).first().waitFor()
  assert.equal(requests.length, previous)

  await search('售后流程')
  await page.getByText('售后流程', { exact: true }).first().click()
  await prose.waitFor()
  const rootId = new URL(page.url()).searchParams.get('id')
  await button('文档操作：售后流程').click()
  await button('搜索本页及子页').click()
  await combo('查找方式').click()
  await option('按原词找').click()
  await search('CL-042')
  assert.equal(requests.at(-1).filters.ancestor_id, rootId)
  assert.equal(requests.at(-1).library_ids.length, 1)
  assert.equal(await page.locator('.document-search-hit').count(), 1)
  await page.setViewportSize({ width: 320, height: 720 })
  await capture('phone-320')
  await page.goto(base + '/app/search?q=CL-042')
  const globalSearch = page.getByRole('textbox', { name: '全局搜索关键词' })
  await page.locator('a.row-click').filter({ hasText: '收件与退款进度' }).first().waitFor()
  await globalSearch.fill('new question')
  assert.equal(await page.locator('a.row-click').count(), 0)
  await globalSearch.fill('CL-042')
  await globalSearch.press('Enter')
  await page.locator('a.row-click').filter({ hasText: '收件与退款进度' }).first().click()
  await excerpt.waitFor()
  assert.match(await excerpt.innerText(), /CL-042/)
  assert.deepEqual([...new URL(page.url()).searchParams.keys()], ['id', 'revision', 'chunk'])

  // Simulate the dark preference in this isolated browser, without writing the shared user setting.
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => localStorage.setItem('trove.interface.language', 'en'))
  await page.route('**/api/v1/auth/me', async route => {
    const response = await route.fetch(), json = await response.json()
    await route.fulfill({ response, json: { ...json, theme_mode: 'dark' } })
  })
  await page.goto(base + '/app/knowledge?space=*&view=search&intent=exact&q=CL-042')
  await status.waitFor()
  assert.match(await status.innerText(), /Exact/)
  await capture('phone-english-dark')
}
try {
  await signIn()
  await exercise()
  assert.deepEqual(errors, [])
  console.log(offline ? 'PASS explicit text fallback' : 'PASS search, navigation, pinned reading, access and responsive checks')
} finally {
  await browser.close()
}
