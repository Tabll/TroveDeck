import assert from 'node:assert/strict'
import { before, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { JSDOM, VirtualConsole } from 'jsdom'
import { build } from 'vite'
import vue from '@vitejs/plugin-vue'

// Mount the production page, including its real composer, popovers, event reducer and approval UI.
// Only transport and browser layout APIs are simulated. No backend or account is required.
const root = fileURLToPath(new URL('..', import.meta.url))
let script
before(async () => {
  const id = root + 'assistant-test-entry.js'
  const controls = ['UiButton', 'UiCheckbox', 'UiDialog', 'UiSelect', 'UiField', 'UiInput', 'UiLoadState', 'UiDatePicker']
  const bundle = await build({
    root, configFile: false, envDir: false, publicDir: false, logLevel: 'error',
    define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [vue(), {
      name: 'assistant-page-test',
      resolveId(value) { if (value === id) return id },
      load(value) {
        if (value !== id) return
        return `
          import { createApp, reactive, h } from 'vue'
          import { createRouter, createMemoryHistory } from 'vue-router'
          import Page from './src/pages/AssistantPage.vue'
          import App from './src/App.vue'
          import { ui } from './src/api'
          import { installDialogs } from './src/dialogs'
          import { language, registerWebCopy } from './src/i18n.ts'
          import { messages, notices } from './src/locales/english.ts'
          registerWebCopy(messages, notices)
          ${controls.map(n => "import " + n + " from './src/components/ui/" + n + ".vue'").join('\n')}
          const router = createRouter({ history: createMemoryHistory(), routes: [{path: '/:page?', component: Page}] })
          ui.user = { user_id: 'synthetic', admin: false }
          const state = reactive({ layout: 'flow', mark: 'bloom', pinned: false })
          const app = createApp(window.settingsPath ? App : { render() { return h(Page, {
            ...state, ref: 'page', 'onUpdate:layout': v => state.layout = v,
          }) } })
          for (const [name, component] of Object.entries({ ${controls.join(',')} })) app.component(name, component)
          window.ready = router.push(window.settingsPath || '/assistant?conversation=one').then(() => {
            installDialogs()
            const view = app.use(router).mount('#app')
            return { app, view, state, language, router, ui }
          })
        `
      },
    }],
    build: { write: false, target: 'es2022', lib: { entry: id, formats: ['iife'], name: 'AssistantTest' } },
  })
  script = (Array.isArray(bundle) ? bundle[0] : bundle).output.find(entry => entry.isEntry).code
})
const flush = () => new Promise(resolve => setImmediate(resolve))
const run = (state = 'running') => ({
  id: 'run', conversation_id: 'one', state, created_at: '2026-04-05T00:00:00Z', event_seq: 0,
  connection_id: 'model', reasoning: 'default', model: { name: '本地示例模型' }, prompt: '整理资料',
  modules: ['knowledge', 'todos'], external_ids: [], sources: [], artifacts: [], blocks: [],
})
const tool = state => ({
  key: '1:call', kind: 'tool', name: 'todo_create_list', id: 'call', state, fingerprint: 'current',
  preview: { label: '新建清单', risk: '需要授权', approval: true, stream_key: '1:call' }, arguments: { name: '试用清单' },
})
async function mount(t, record, answer, settings) {
  const errors = [], requests = [], streams = []
  const virtualConsole = new VirtualConsole()
  virtualConsole.on('jsdomError', e => errors.push(e.message)).on('error', e => errors.push(String(e)))
  const dom = new JSDOM('<!doctype html><div id="app"></div>', {
    url: 'http://localhost/app/assistant', runScripts: 'outside-only', pretendToBeVisual: true, virtualConsole,
  })
  const win = dom.window, doc = win.document
  win.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
  win.innerWidth = 1360
  win.HTMLElement.prototype.scrollIntoView = () => {}
  win.EventSource = class {
    constructor(url) { this.url = url; streams.push(this) }
    addEventListener() {}
    close() { this.closed = true }
    push(seq, kind, payload) { this.onmessage({ data: JSON.stringify({ seq, kind, payload }) }) }
  }
  win.fetch = async (url, options) => {
    const path = url.split('?')[0].replace('/api/v1/', '')
    const request = { path, query: url.split('?')[1] || '', method: options.method || 'GET', body: options.body && JSON.parse(options.body), headers: options.headers }
    requests.push(request)
    const custom = await answer?.(request)
    if (custom?.offline) throw new win.TypeError('Failed to fetch')
    if (custom) return { ok: !custom.error, status: custom.error ? 503 : 200, json: async () => custom }
    const responses = {
      'assistant/connections': { items: [{ id: 'model', kind: 'model', name: '本地示例模型', reasoning_options: ['default'] }] },
      'assistant/memory-settings': { enabled: false },
      'query/kb_list_libraries': { items: [] },
      'query/kb_list_documents': { items: [] },
      'query/todo_list_lists': { items: [] },
      'assistant/conversations': { items: [{ id: 'one', title: '资料' }, { id: 'two', title: '日历' }] },
      'assistant/conversations/one': { id: 'one', runs: [record], usage: [], has_more: false },
      'assistant/conversations/two': { id: 'two', runs: [], usage: [], has_more: false },
      'assistant/conversations/one/artifacts': { items: [], has_more: false },
    }
    if (!responses[path]) { errors.push('Unexpected endpoint ' + path); throw Error(path) }
    return { ok: true, json: async () => structuredClone(responses[path]) }
  }
  const media = new win.EventTarget()
  if (settings) {
    win.settingsPath = settings.path
    win.innerWidth = settings.width
    media.matches = settings.width < 768
    win.matchMedia = () => media
    win.localStorage.setItem('trovedeck.ui.synthetic', JSON.stringify(settings.preference))
  }
  win.eval(script)
  const { app, state, view, language, router, ui } = await win.ready
  t.after(() => {
    app.unmount()
    win.close()
    assert.deepEqual(errors, [])
  })
  await flush()
  const button = name => [...doc.querySelectorAll('button')].find(b => (b.ariaLabel || b.textContent.trim()) === name)
  async function click(name) {
    const target = button(name)
    assert.ok(target && !target.disabled, 'missing or disabled ' + name)
    target.click()
    await flush()
  }
  function type(value) {
    const box = doc.querySelector('textarea')
    box.value = value
    box.dispatchEvent(new win.Event('input', { bubbles: true }))
  }
  return { doc, requests, streams, state, language, router, ui, media, storage: win.localStorage, page: view.$refs.page, button, click, type }
}

test('all three layouts keep approval actions visible and a double click authorizes one exact proposal', async t => {
  const record = { ...run('awaiting_approval'), blocks: [{ kind: 'reasoning', key: '1:r', text: '摘要' }, tool('pending')] }
  const { doc, requests, click, button } = await mount(t, record, ({ path }) =>
    path === 'assistant/approvals/call' ? { ...run('completed'), blocks: [tool('completed')] } : undefined)
  for (const layout of ['分栏','专注','对话']) {
    await click(layout)
    assert.ok(!button('允许一次').closest('[inert],.unfold'))
    assert.ok(button('拒绝'))
    assert.match(doc.querySelector('.needs-approval').textContent, /试用清单/)
  }
  const allow = button('允许一次')
  allow.click()
  allow.click()
  await flush()
  const approvals = requests.filter(r => r.path.startsWith('assistant/approvals'))
  assert.deepEqual(approvals.map(a => a.body), [{ allow: true, fingerprint: 'current' }])
  assert.match(doc.querySelector('.assistant-receipt').textContent, /新建清单 · 已完成/)
  assert.equal(button('允许一次'), undefined)
})

test('disconnection freezes progress, old events cannot overwrite a new conversation', async t => {
  const { doc, streams, page } = await mount(t, run())
  const stream = streams[0]
  stream.push(1, 'delta', { type: 'reasoning', key: '1:r', delta: '正在整理授权资料' })
  stream.push(2, 'tool', tool('executing'))
  stream.push(3, 'tool_progress', { id: 'call', message: '处理中', progress: 2, total: 5 })
  await flush()
  assert.match(doc.querySelector('.activity').textContent, /处理中 · 2 \/ 5/)
  assert.ok(doc.querySelector('.agent-mark.active'))
  stream.onerror()
  await flush()
  assert.match(doc.querySelector('.summary').textContent, /连接中断/)
  assert.equal(doc.querySelector('.activity .agent-mark.active'), null)
  stream.onopen()
  await flush()
  assert.ok(doc.querySelector('.activity .agent-mark.active'))
  await page.selectConversation('two')
  assert.equal(stream.closed, true)
  stream.push(4, 'delta', { type: 'text', key: '2:text', delta: '旧连接的内容' })
  await flush()
  assert.equal(page.currentId, 'two')
  assert.doesNotMatch(doc.body.textContent, /旧连接的内容|整理授权资料/)
})

test('switching conversations cannot silently reuse or discard an unfinished request', async t => {
  const { doc, page, requests, type, click } = await mount(t, run('completed'))
  type('未发送的个人备注')
  await page.selectConversation('two')
  await flush()
  assert.equal(page.currentId, 'one')
  assert.match(doc.querySelector('[role="dialog"]').textContent, /没发送/)
  await click('继续编辑')
  assert.equal(doc.querySelector('textarea').value, '未发送的个人备注')
  await page.selectConversation('two')
  await flush()
  await click('放弃并切换')
  assert.equal(page.currentId, 'two')
  assert.equal(doc.querySelector('textarea').value, '')
  assert.equal(requests.filter(r => r.path === 'assistant/conversations/two').length, 1)
  assert.ok(!requests.some(r => r.path === 'assistant/runs'))
})

test('the composer keeps its draft and scope controls without offering motion preferences', async t => {
  const { doc, type, click, requests } = await mount(t, run('completed'))
  type('保留我的输入')
  assert.equal(doc.querySelector('[aria-label="选择思考动效"], .assistant-mark-choice, .motion-choice'), null)
  await click('选择本轮资料范围')
  await click('取消')
  assert.equal(doc.querySelector('textarea').value, '保留我的输入')
  assert.ok(!requests.some(r => r.body))
})

const preference = { layout: 'desk', mark: 'orbit', reduced: false, collapsed: false }
const overviewParams = request => JSON.parse(new URLSearchParams(request.query).get('params'))
async function mountOverview(t, { path = '/', width = 1360, reply } = {}) {
  const stamp = '2026-12-30T08:13:00Z'
  const task = { id: 'personal', title: '确认行程', priority: 3, status: 'open', assignee_type: 'human', version: 7 }
  const fixtures = {
    'auth/me': { user_id: 'synthetic', username: 'demo', timezone: 'UTC' },
    'query/todo_summary': { today: 11, overdue: 2, week: 15, completed: 7 },
    'query/todo_list_items': { total: 11, items: [
      task, { ...task, id: 'ai', assignee_type: 'ai', title: '整理计划' },
      { ...task, id: 'active', current_run_id: 'running', title: '进行中' },
    ] },
    'query/kb_list_documents': { total: 87, items: [{ id: 'doc', title: '笔记', status: 'ready', updated_at: stamp }] },
    'query/kb_status': { counts: { ready: 80, queued: 2, processing: 3 }, libraries: [{ id: 'lib', name: '项目', online: false }] },
    'assistant/conversations': { items: [
      { id: 'recent', title: '最近的问题', updated_at: stamp }, { id: 'active', title: '继续整理', updated_at: stamp },
    ], active_run: { state: 'awaiting_approval', conversation_id: 'active' } },
    'query/finance_summarize': { record_count: 3, totals: [
      { currency: 'CNY', income: '150.00', expense: '112.35', net: '37.65' },
      { currency: 'USD', income: '9007199254740993.07', expense: '2.56', net: '9007199254740990.51' },
    ] },
  }
  const view = await mount(t, null, req => reply?.(req) ?? fixtures[req.path], { preference, path, width })
  const content = view.doc.querySelector('.overview-workspace .settings-content')
  assert.ok(content)
  return { ...view, content }
}

test('overview opens My day, keeps scoped links and loads only newly visible summaries', async t => {
  const { doc, content, requests, router, language, click } = await mountOverview(t, { path: '/?from=bookmark#unknown' })
  const active = () => [...doc.querySelectorAll('.settings-nav a[aria-current=page]')].map(a => a.textContent.trim())
  assert.deepEqual(active(), ['我的一天'])
  assert.equal(doc.querySelectorAll('.settings-nav a').length, 5)
  assert.equal(requests.length, 6)
  assert.ok(!requests.some(r => r.path === 'query/kb_status'))
  assert.deepEqual(overviewParams(requests.find(r => r.path === 'query/todo_list_items')), { view: 'today', limit: 5 })
  assert.deepEqual(overviewParams(requests.find(r => r.path === 'query/kb_list_documents')), { limit: 4 })
  const metric = selector => content.querySelector('.overview-metrics a[href="' + selector + '"] strong')?.textContent
  assert.equal(metric('/todos?view=today'), '11')
  assert.equal(metric('/todos?view=overdue'), '2')
  assert.equal(metric('/knowledge?space=*&view=all'), '87')
  assert.match(content.querySelector('.overview-resume[href="/assistant?conversation=active"]').textContent, /正在等待你的确认/)
  assert.ok(content.querySelector('a[href="/knowledge?id=doc"]'))
  assert.ok(content.querySelector('a[href="/todos?id=personal"]'))
  assert.match(content.querySelector('.overview-more').textContent, /11/)
  assert.match(content.textContent, /2 个币种/)
  async function select(id) {
    doc.querySelector('.settings-nav a[href$="#' + id + '"]').click()
    await flush()
    assert.equal(router.currentRoute.value.fullPath, '/?from=bookmark#' + id)
  }
  await select('documents')
  assert.deepEqual(requests.slice(6).map(r => r.path), ['query/kb_status'])
  assert.match(content.textContent, /80 份资料已就绪.*5 份资料正在整理/)
  assert.match(content.querySelector('a[href="/knowledge?space=lib"]').textContent, /等待来源扫描/)
  assert.ok(!content.querySelector('.overview-resume, .overview-task'))
  await select('conversations')
  assert.deepEqual([...content.querySelectorAll('a[href*="conversation="]')].map(a => a.search), ['?conversation=active', '?conversation=recent'])
  await click('刷新')
  assert.deepEqual(requests.slice(7).map(r => r.path), ['assistant/conversations', 'assistant/conversations'])
  router.back()
  await flush()
  assert.deepEqual(active(), ['资料动态'])
  language.value = 'en'
  await flush()
  assert.equal(doc.querySelector('.settings-nav').getAttribute('aria-label'), 'Overview categories')
  assert.deepEqual(active(), ['Library activity'])
  assert.ok(requests.every(r => r.method === 'GET' && !r.body))
})

test('overview on a phone preserves query parameters, ledger amounts and month bounds on resize', async t => {
  const { doc, content, requests, media, router } = await mountOverview(t, { path: '/?from=mobile#tasks', width: 320 })
  const menu = doc.querySelector('.settings-switcher [role=combobox]')
  assert.equal(menu.textContent.trim(), '待办进度')
  assert.ok(!doc.querySelector('.settings-nav'))
  assert.deepEqual(requests.map(r => r.path), ['auth/me', 'query/todo_summary', 'query/todo_list_items'])
  const press = async key => {
    menu.dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key, bubbles: true }))
    await flush()
  }
  menu.focus()
  await press('Enter')
  assert.equal(doc.querySelectorAll('[role=option]').length, 5)
  await press('Escape')
  assert.equal(doc.activeElement, menu)
  assert.ok(!doc.querySelector('[role=listbox]'))
  for (const key of ['Enter', 'End', 'Enter']) await press(key)
  assert.equal(router.currentRoute.value.fullPath, '/?from=mobile#finance')
  assert.equal(doc.activeElement, menu)
  assert.deepEqual(requests.slice(3).map(r => r.path), ['query/finance_summarize'])
  const { start_date, end_date } = overviewParams(requests.at(-1))
  const first = new Date(start_date)
  assert.equal(first.getUTCDate(), 1)
  first.setUTCMonth(first.getUTCMonth() + 1)
  assert.equal(first.toISOString().slice(0, 10), end_date)
  const cards = content.querySelectorAll('.overview-balance')
  assert.equal(cards.length, 2)
  assert.match(cards[0].textContent, /¥ 112.35/)
  assert.match(cards[1].textContent, /USD 9007199254740993\.07/)
  assert.equal(cards[1].search, '?book=all&from=' + start_date + '&until=' + end_date + '&currency=USD')
  media.matches = false
  media.dispatchEvent(new doc.defaultView.Event('change'))
  await flush()
  assert.equal(doc.querySelector('.settings-nav [aria-current]').textContent.trim(), '本月收支')
  assert.equal(content.querySelector('.overview-balance'), cards[0])
  assert.equal(requests.length, 4)
})

test('overview isolates failed and empty resources and retries without replacing successful summaries', async t => {
  let failed = true
  const { content, requests, click } = await mountOverview(t, { reply: req => {
    if (req.path === 'query/finance_summarize') return failed ? { error: { message: 'Unavailable' } } : { record_count: 0, totals: [] }
    if (req.path === 'query/kb_list_documents') return { total: 0, items: [] }
  } })
  assert.match(content.querySelector('[role=alert]').textContent, /本月支出.*Unavailable/)
  assert.match(content.textContent, /确认行程/)
  assert.match(content.textContent, /还没有资料/)
  assert.doesNotMatch(content.textContent, /暂无收支/)
  const link = content.querySelector('a[href^="/finance"]')
  assert.match(link.search, /book=all&from=\d{4}-\d{2}-01&until=\d{4}-\d{2}-01/)
  failed = false
  await click('重新读取')
  assert.deepEqual(requests.slice(6).map(r => r.path), ['query/finance_summarize'])
  assert.ok(!content.querySelector('[role=alert]'))
  assert.match(content.textContent, /暂无收支/)
  failed = true
  await click('刷新')
  assert.match(content.querySelector('[role=alert]').textContent, /保留上次成功读取的结果/)
  assert.match(content.textContent, /暂无收支/)
})

test('overview waits for assistant history, retries a disconnected read and skips hidden refreshes', async t => {
  let offline = true
  const { doc, content, click, requests } = await mountOverview(t, { path: '/#conversations', reply: req => {
    if (req.path !== 'assistant/conversations') return
    if (offline) return { offline: true }
    return { items: [] }
  } })
  assert.match(content.querySelector('[role=alert]').textContent, /最近对话.*网络未连接/)
  assert.ok(!content.querySelector('.overview-resume'))
  assert.deepEqual(requests.map(r => r.path), ['auth/me', 'assistant/conversations'])
  offline = false
  await click('重新读取')
  assert.equal(content.querySelector('.overview-resume').getAttribute('href'), '/assistant')
  assert.match(content.textContent, /和助手开始对话/)
  const win = doc.defaultView
  let hidden = true
  Object.defineProperty(doc, 'hidden', { get: () => hidden })
  doc.dispatchEvent(new win.Event('visibilitychange'))
  win.dispatchEvent(new win.Event('focus'))
  await flush()
  assert.equal(requests.length, 3)
  hidden = false
  doc.dispatchEvent(new win.Event('visibilitychange'))
  win.dispatchEvent(new win.Event('focus'))
  await flush()
  assert.deepEqual(requests.slice(3).map(r => r.path), ['assistant/conversations'])
  assert.ok(requests.every(r => r.method === 'GET'))
})

test('overview task filters ignore out-of-order results and never offer completion of closed work', async t => {
  let resolveWeek
  const { content, requests } = await mountOverview(t, { path: '/#tasks', reply: req => {
    if (req.path !== 'query/todo_list_items') return
    const { view } = overviewParams(req)
    if (view === 'week') return new Promise(resolve => { resolveWeek = resolve })
    if (view === 'completed') return { total: 1, items: [{ id: 'done', status: 'done', assignee_type: 'human', title: '已确认' }] }
    if (view === 'overdue') return { total: 0, items: [] }
  } })
  async function filter(label) {
    const target = [...content.querySelectorAll('[aria-pressed]')].find(b => b.textContent.includes(label))
    target.click()
    await flush()
    assert.equal(target.getAttribute('aria-pressed'), 'true')
  }
  await filter('未来七天')
  assert.ok(!content.querySelector('[type=checkbox]'))
  await filter('已完成')
  resolveWeek({ total: 0, items: [] })
  await flush()
  assert.match(content.textContent, /已确认/)
  assert.ok(!content.querySelector('[type=checkbox]'))
  await filter('已逾期')
  assert.match(content.textContent, /该分类下暂无待办/)
  assert.ok(requests.every(r => r.method === 'GET'))
})

test('overview completes only an eligible personal task once and refreshes both affected reads', async t => {
  let resolveWrite, finishSummary
  const { doc, requests, content } = await mountOverview(t, { reply: req => {
    if (req.path === 'commands/todo_set_status') return new Promise(resolve => { resolveWrite = resolve })
    if (req.path === 'query/todo_summary' && !resolveWrite) return new Promise(resolve => { finishSummary = resolve })
  } })
  const win = doc.defaultView
  win.TextEncoder = TextEncoder
  Object.defineProperty(win.crypto, 'subtle', { value: { digest: async () => new ArrayBuffer(32) } })
  assert.equal(content.querySelectorAll('input[type=checkbox]').length, 1)
  const checkbox = content.querySelector('input[aria-label="完成待办 确认行程"]')
  checkbox.click()
  checkbox.click()
  await flush()
  assert.ok(checkbox.disabled)
  const writes = requests.filter(r => r.method !== 'GET')
  assert.equal(writes.length, 1)
  assert.equal(writes[0].path, 'commands/todo_set_status')
  assert.ok(writes[0].headers['Idempotency-Key'])
  assert.deepEqual(writes[0].body, {
    item_id: 'personal', status: 'done', expected_version: 7, result: '', take_over: false, complete_children: false,
  })
  resolveWrite({ ok: true })
  await flush()
  finishSummary({ today: 999 })
  await flush()
  assert.deepEqual(requests.slice(-2).map(r => r.path), ['query/todo_summary', 'query/todo_list_items'])
  assert.equal(content.querySelector('.overview-metrics strong').textContent, '11')
})

async function mountSettings(t, { path = '/settings', width = 1360, failActivity = false } = {}) {
  const fixtures = {
    'auth/me': { user_id: 'synthetic', username: 'demo', timezone: 'UTC' },
    'auth/recovery-email': { available: false },
    'assistant/attachments': { bytes: 0, limit: 1024, count: 0, drafts: 0, draft_items: [] },
    'assistant/memories': { allowed: true, settings: {}, usage: { count: 0, bytes: 0 }, limits: { count: 5, bytes: 512 }, items: [] },
    clients: { items: [] }, audit: failActivity ? { error: { message: 'Unavailable' } } : { items: [] },
  }
  const view = await mount(t, null, ({ path }) => fixtures[path], { preference, path, width })
  async function select(id) {
    const link = view.doc.querySelector('.settings-nav a[href$="#' + id + '"]')
    assert.ok(link, id)
    link.click()
    await flush()
    assert.equal(link.getAttribute('aria-current'), 'page')
    assert.equal(view.doc.querySelectorAll('.settings-nav [aria-current]').length, 1)
  }
  return { ...view, select }
}

async function mountMembership(t, { path = '/membership', width = 1360, admin = false, reply } = {}) {
  const limits = {
    token_limit: 8000, cycle_days: 30, web_search_limit: 0, web_fetch_limit: null, asr_seconds_limit: 600,
    storage_bytes: 1024, assistant_storage_bytes: 1024, library_limit: 2, document_limit: 20, file_bytes: 512,
    allowed_models: null,
  }
  const plan = { id: 'free', kind: 'free', name: '免费套餐', limits }
  const totals = { confirmed: 0, used: 0, held: 0, unknown: 0 }
  const fixtures = {
    'auth/me': { user_id: 'synthetic', username: 'demo', timezone: 'UTC', admin },
    membership: {
      entitlement: { kind: 'free', plan, limits, expired: true, period_end: '2027-01-01T00:00:00Z' },
      plans: [plan, { ...plan, id: 'pro', kind: 'vip', name: 'Plus' }],
      tokens: { used: 9000, confirmed: 8900, held: 100, unresolved: 1 },
      web: { search: totals, fetch: totals }, speech: totals,
      storage: { bytes: 127, documents: 1, libraries: 1 }, attachments: { bytes: 0, count: 0, drafts: 0 },
    },
    billing: { sandbox_enabled: false, products: [], subscriptions: [], orders: [], transactions: [], total: 0 },
    'membership/usage': { items: [], total: 0 },
    'membership/web-usage': { items: [], total: 0, totals: { search: totals, fetch: totals } },
    'membership/speech-usage': { items: [], total: 0, totals },
  }
  const view = await mount(t, null, req => reply?.(req) ?? fixtures[req.path], { preference, path, width })
  t.after(() => assert.ok(view.requests.every(r => r.method === 'GET' && !r.body && !r.path.startsWith('admin/'))))
  return view
}

test('membership shares one summary, links to personal records and keeps the selected section in history', async t => {
  const { doc, requests, router, click, language } = await mountMembership(t, { path: '/membership?source=profile#unknown' })
  const active = () => [...doc.querySelectorAll('.settings-nav [aria-current=page]')].map(a => a.textContent.trim())
  const content = doc.querySelector('.settings-content')
  assert.equal(doc.querySelectorAll('.settings-nav a').length, 6)
  assert.deepEqual(active(), ['用量概览'])
  assert.deepEqual(requests.map(r => r.path), ['auth/me', 'membership'])
  assert.ok(!content.querySelector('a[href^="/admin"], .billing-panel, .plan-grid, .usage-entry'))
  assert.match(content.textContent, /VIP 已到期/)
  assert.match(content.textContent, /等待核对/)
  assert.equal(content.querySelectorAll('.membership-meter').length, 6)
  assert.equal(content.querySelectorAll('[role=meter]').length, 4)
  assert.ok(content.querySelector('[role=meter][aria-valuenow="8000"][aria-valuetext="9,000 / 8,000"]'))
  const meter = id => content.querySelector('.meter-label a[href$="#' + id + '"]')
  assert.ok(meter('models') && meter('speech'))
  assert.match(meter('web').closest('section').textContent, /0 次/)
  assert.match(content.querySelectorAll('.meter-label a[href$="#web"]')[1].closest('section').textContent, /不限/)
  doc.querySelector('.settings-nav a[href$="#plans"]').click()
  await flush()
  assert.deepEqual(active(), ['可用套餐'])
  assert.equal(content.querySelectorAll('.plan-card').length, 2)
  assert.equal(content.querySelectorAll('.plan-card.current').length, 1)
  assert.ok(!content.querySelector('.member-banner'))
  assert.equal(requests.length, 2)
  await click('刷新可用套餐')
  assert.equal(requests.at(-1).path, 'membership')
  router.back()
  await flush()
  meter('web').click()
  await flush()
  assert.equal(router.currentRoute.value.query.source, 'profile')
  assert.deepEqual(active(), ['联网调用记录'])
  assert.equal(requests.at(-1).path, 'membership/web-usage')
  router.back()
  await flush()
  assert.deepEqual(active(), ['用量概览'])
  router.forward()
  await flush()
  language.value = 'en'
  await flush()
  assert.deepEqual(active(), ['Web activity'])
  assert.equal(doc.querySelector('.settings-nav').getAttribute('aria-label'), 'Plan and usage categories')
  assert.equal(requests.filter(r => r.path === 'membership/web-usage').length, 2)
})

test('mobile membership opens billing directly and keeps the active panel across a breakpoint', async t => {
  const { doc, requests, router, media, click } = await mountMembership(t, { path: '/membership?from=profile#billing', width: 320, admin: true })
  const menu = doc.querySelector('.settings-switcher [role=combobox]')
  assert.equal(menu.textContent.trim(), '订阅与账单')
  assert.ok(!doc.querySelector('.settings-nav'))
  assert.deepEqual(requests.map(r => r.path), ['auth/me', 'billing'])
  assert.match(doc.querySelector('.billing-panel').textContent, /真实收款尚未开启/)
  await click('刷新账单')
  assert.equal(requests.at(-1).path, 'billing')
  menu.click()
  await flush()
  assert.equal(doc.querySelectorAll('[role=option]').length, 6)
  for (const key of ['End', 'Enter']) {
    menu.dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key, bubbles: true }))
    await flush()
  }
  assert.equal(router.currentRoute.value.fullPath, '/membership?from=profile#speech')
  assert.equal(requests.at(-1).path, 'membership/speech-usage')
  assert.ok(!doc.querySelector('.billing-panel'))
  const panel = doc.querySelector('.web-usage-panel')
  media.matches = false
  media.dispatchEvent(new doc.defaultView.Event('change'))
  await flush()
  assert.equal(doc.querySelector('.web-usage-panel'), panel)
  assert.equal(doc.querySelector('.settings-nav [aria-current]').textContent.trim(), '语音识别记录')
  assert.equal(requests.length, 4)
  await router.push('/membership#overview')
  await flush()
  assert.ok(doc.querySelector('.member-banner a[href="/admin#members"]'))
})

test('personal usage filters keep their values, submit only the current category and clear to page one', async t => {
  const { doc, requests, router, click } = await mountMembership(t, { path: '/membership?owner_id=other#web', width: 390 })
  for (const [hash, endpoint, label, key, value] of [
    ['web', 'membership/web-usage', '网页抓取', 'operation', 'fetch'],
    ['speech', 'membership/speech-usage', '已结算', 'state', 'settled'],
  ]) {
    if (hash === 'speech') { await router.push('/membership#speech'); await flush() }
    assert.equal(requests.at(-1).path, endpoint)
    const toggle = doc.querySelector('.usage-filter-toggle')
    Object.defineProperty(toggle, 'offsetWidth', { value: 300 })
    assert.equal(toggle.getAttribute('aria-expanded'), 'false')
    const form = doc.getElementById(toggle.getAttribute('aria-controls'))
    toggle.click()
    await flush()
    assert.equal(toggle.getAttribute('aria-expanded'), 'true')
    form.querySelector('[role=combobox]').click()
    await flush()
    const option = [...doc.querySelectorAll('[role=option]')].find(o => o.textContent.trim() === label)
    option.click()
    await flush()
    await click('筛选')
    assert.equal(requests.at(-1).path, endpoint)
    assert.equal(requests.at(-1).query, 'offset=0&' + key + '=' + value)
    assert.match(toggle.textContent, /已应用 1 项/)
    assert.equal(toggle.getAttribute('aria-expanded'), 'false')
    toggle.click()
    await flush()
    assert.equal(form.querySelector('[role=combobox]').textContent.trim(), label)
    await click('清除')
    assert.equal(requests.at(-1).query, 'offset=0')
    assert.ok(!toggle.querySelector('.badge'))
  }
  assert.ok(!requests.some(r => r.path === 'membership' || r.query.includes('owner_id')))
})

test('hidden web filter drafts stay separate from the results until a successful submission', async t => {
  let fail = true
  const { doc, requests, click } = await mountMembership(t, { path: '/membership#web', width: 390, reply: req => {
    if (req.path !== 'membership/web-usage') return
    if (req.query.includes('operation=search') && fail) {
      fail = false
      return { error: { message: 'Unavailable' } }
    }
    return { total: 72, items: [{ id: 'call', operation: 'search', state: 'settled', charged_count: 1,
      created_at: '2026-12-01T00:00:00Z', connection_version: 2, result_count: 3 }],
      totals: { search: { confirmed: 1, held: 0, unknown: 0 }, fetch: { confirmed: 0, held: 0, unknown: 0 } } }
  } })
  const toggle = doc.querySelector('.usage-filter-toggle')
  Object.defineProperty(toggle, 'offsetWidth', { value: 300 })
  toggle.click()
  await flush()
  doc.querySelector('.web-usage-filters [role=combobox]').click()
  await flush()
  const search = [...doc.querySelectorAll('[role=option]')].find(o => o.textContent.trim() === '网页搜索')
  search.click()
  await flush()
  toggle.click()
  await flush()
  await click('下一页')
  assert.equal(requests.at(-1).query, 'offset=50')
  assert.equal(doc.activeElement, doc.querySelector('.panel-head h2'))
  toggle.click()
  await flush()
  await click('筛选')
  assert.equal(toggle.getAttribute('aria-expanded'), 'true')
  assert.ok(!toggle.querySelector('.badge'))
  assert.match(doc.querySelector('.pagination').textContent, /51–72/)
  assert.match(doc.querySelector('[role=alert]').textContent, /Unavailable/)
  doc.querySelector('.usage-filter-actions button').focus()
  await click('筛选')
  assert.equal(doc.activeElement, toggle)
  assert.match(toggle.textContent, /已应用 1 项/)
  assert.match(doc.querySelector('.pagination').textContent, /1–50/)
  await click('下一页')
  assert.equal(requests.at(-1).query, 'offset=50&operation=search')
})

test('an account switch clears the previous member’s history before a new read completes', async t => {
  const pending = Promise.withResolvers()
  let first = true
  const { doc, requests, ui } = await mountMembership(t, { path: '/membership#models', reply: req => {
    if (req.path !== 'membership/usage') return
    if (!first) return pending.promise
    first = false
    return { total: 1, items: [{ id: 'demo', model: 'Example model', state: 'settled', charged_tokens: 10,
      source: 'assistant', created_at: '2026-12-01T00:00:00Z' }] }
  } })
  assert.match(doc.querySelector('.usage-entry').textContent, /Example model/)
  ui.user = { user_id: 'second', username: 'second', timezone: 'UTC', admin: false }
  await flush()
  assert.ok(!doc.querySelector('.usage-entry'))
  assert.ok(doc.querySelector('.model-usage-panel [aria-busy=true]'))
  pending.resolve({ items: [], total: 0 })
  await flush()
  assert.match(doc.querySelector('.settings-content').textContent, /还没有模型用量记录/)
  assert.equal(requests.filter(r => r.path === 'membership/usage').length, 2)
})

test('leaving a pending membership section isolates a delayed failure from the new section', async t => {
  const pending = Promise.withResolvers()
  const { doc, requests, router } = await mountMembership(t, { path: '/membership#billing',
    reply: req => req.path === 'billing' ? pending.promise : undefined })
  assert.ok(doc.querySelector('.billing-panel [aria-busy=true]'))
  await router.push('/membership#models')
  await flush()
  pending.resolve({ error: { message: 'Unavailable' } })
  await flush()
  assert.match(doc.querySelector('.settings-content').textContent, /还没有模型用量记录/)
  assert.ok(!doc.querySelector('.billing-panel, .read-error'))
  assert.deepEqual(requests.map(r => r.path), ['auth/me', 'billing', 'membership/usage'])
})

test('model history retries the failed page without relabeling the last successful results', async t => {
  let fail = true
  const { doc, click, requests } = await mountMembership(t, { path: '/membership#models', reply: req => {
    if (req.path !== 'membership/usage') return
    const next = req.query === 'offset=50'
    if (next && fail) { fail = false; return { error: { message: 'Unavailable' } } }
    return { total: 51, items: [{ id: 'demo', source: 'assistant', model: next ? 'Last' : 'First',
      state: 'settled', created_at: '2026-11-01T00:00:00Z', charged_tokens: 42, usage: { input_tokens: 31 } }] }
  } })
  assert.deepEqual(requests.map(r => r.path), ['auth/me', 'membership/usage'])
  await click('下一页')
  assert.match(doc.querySelector('[role=alert]').textContent, /Unavailable/)
  assert.match(doc.querySelector('.usage-entry').textContent, /First/)
  assert.match(doc.querySelector('.pagination').textContent, /1–50/)
  await click('重新读取')
  assert.match(doc.querySelector('.usage-entry').textContent, /Last/)
  assert.match(doc.querySelector('.pagination').textContent, /51–51/)
  assert.equal(doc.querySelector('.pagination button:last-child').disabled, true)
  await click('上一页')
  assert.deepEqual(requests.slice(1).map(r => r.query), ['offset=0', 'offset=50', 'offset=50', 'offset=0'])
})

async function mountAdmin(t, { path = '/admin', width = 1360, admin = true, health } = {}) {
  const fixtures = {
    'auth/me': { user_id: 'synthetic', username: 'demo', timezone: 'UTC', admin, backup_alert: health && !!health.alerts.length },
    'admin/membership': {
      users: [], total: 0, plans: [], stats: { users: 0, vip: 0, disabled: 0, unresolved: 0 },
      settings: { registration_enabled: false, daily_registration_limit: 10 },
    },
    'admin/billing': { integrations: [], products: [], testers: [], callback_base: '/callback/' },
    'assistant/connections': { items: [] },
    'admin/speech/usage': { items: [], total: 0, totals: { confirmed: 0, held: 0, unknown: 0 } },
    'admin/web-tools/usage': { items: [], total: 0, totals: { search: {}, fetch: {} } },
    embedding: { current: { name: 'Local', model: 'demo', dimensions: 1024 }, profiles: [], migrations: [] },
    storage: { current: { version: 1 }, connections: [], migrations: [], backup: health && { current: { mode: 'nas' }, jobs: [], health } },
    'storage/backup/health': health,
    'system/status': { source_available: true },
  }
  return mount(t, null, req => fixtures[req.path], { preference, path, width })
}

test('admin backup alert opens status on mobile, shows recovery history and vanishes on demotion', async t => {
  const end = '2026-08-15T19:00:00Z'
  const health = {
    monitoring: true, alerts: ['full_overdue', 'timer_stale'], last_database_at: end, last_full_at: end,
    last_full_gap: { hours: 696, start: '2026-07-17T19:00:00Z', end },
    retention: { at: end, nas_enabled: true, server_removed: 2, nas_removed: 5, server_protected: 1, nas_protected: 3 },
  }
  const { doc, requests, router, ui, language } = await mountAdmin(t, { width: 320, health })
  const alert = doc.querySelector('[role=alert].warning')
  assert.match(alert.textContent, /备份需要处理/)
  alert.querySelector('a').click()
  await flush()
  assert.equal(router.currentRoute.value.hash, '#storage-config')
  const panel = doc.querySelector('.backup-health')
  assert.match(panel.textContent, /26 小时/)
  assert.match(panel.textContent, /5 分钟/)
  assert.match(panel.textContent, /696 小时/)
  assert.match(panel.textContent, /NAS 上有 3 份/)
  assert.match(panel.textContent, /最近 3 次成功升级/)
  assert.match(panel.textContent, /更早的包按常规策略轮换/)
  language.value = 'en'
  await flush()
  assert.match(panel.textContent, /last 3 successful upgrades/)
  assert.match(panel.textContent, /regular retention policy/)
  assert.ok(requests.every(r => r.method === 'GET'))
  ui.user.admin = false
  await flush()
  assert.ok(!doc.querySelector('.backup-health, [role=alert].warning'))
})

test('admin shows legacy protection until host review and translates the three-upgrade policy', async t => {
  const health = {
    monitoring: true, alerts: [],
    rollback: { status: 'review' },
    retention: { at: '2026-08-15T19:00:00Z', nas_enabled: true, server_removed: 0, nas_removed: 0,
      server_protected: 3, nas_protected: 12, upgrade_review: true },
  }
  const { doc, language, requests } = await mountAdmin(t, { path: '/admin#storage-config', health })
  const panel = doc.querySelector('.backup-health details')
  assert.match(panel.textContent, /旧版升级保护名单仍然生效/)
  assert.match(panel.textContent, /旧版源码包和回滚镜像等待核对/)
  assert.doesNotMatch(panel.textContent, /最近 3 次成功升级/)
  language.value = 'en'
  await flush()
  assert.match(panel.textContent, /previous upgrade protection list is still active/)
  assert.match(panel.textContent, /Legacy source archives/)
  assert.ok(requests.every(r => r.method === 'GET'))
})

test('application rollback failure is actionable on mobile and the counts remain read-only', async t => {
  const health = {
    monitoring: true, alerts: ['rollback_failed'],
    rollback: { status: 'success', at: '2026-08-15T19:00:00Z', upgrades: 3, archives_removed: 1, tags_removed: 2 },
  }
  const { doc, language, requests } = await mountAdmin(t, { path: '/admin#storage-config', width: 320, health })
  const panel = doc.querySelector('.backup-health')
  assert.match(panel.textContent, /重新预演/)
  assert.match(panel.textContent, /3 套源码包和配套镜像/)
  assert.match(panel.textContent, /1 份源码包和 2 个镜像标签/)
  language.value = 'en'
  await flush()
  assert.match(panel.textContent, /preview again/)
  assert.match(panel.textContent, /2 image tags/)
  assert.ok(requests.every(r => r.method === 'GET'))
  assert.ok(!panel.querySelector('button'))
})

test('special rollback status is bilingual, read-only and admin-only', async t => {
  const health = {
    monitoring: true, alerts: ['special_failed', 'special_acceptance_required'],
    special: { status: 'success', at: '2026-08-15T19:00:00Z', models: 1, model_tags: 2, migrations: 1,
      migration_tags: 0, observing: 1, awaiting: 1, approved: 0 },
  }
  const { doc, ui, language, requests } = await mountAdmin(t, { path: '/admin#storage-config', width: 320, health })
  const panel = doc.querySelector('.backup-health')
  assert.match(panel.textContent, /上一个验证可用的镜像，当前保留 1 个/)
  assert.match(panel.textContent, /30 天并通过验收/)
  assert.match(panel.textContent, /隔离恢复验收/)
  assert.match(panel.textContent, /模型镜像、迁移记录/)
  language.value = 'en'
  await flush()
  assert.match(panel.textContent, /30 successful operating days/)
  assert.match(panel.textContent, /2 old model tags/)
  assert.match(panel.textContent, /isolated recovery/)
  assert.equal(panel.querySelector('button'), null)
  assert.ok(requests.every(r => r.method === 'GET'))
  ui.user.admin = false
  await flush()
  assert.ok(!doc.querySelector('.backup-health'))
})

test('admin links keep the query, highlight only one section and preserve browser history', async t => {
  const { doc, requests, router } = await mountAdmin(t, { path: '/admin?source=bookmark#members' })
  const rail = doc.querySelector('.admin-workspace .settings-nav')
  assert.equal(rail.querySelectorAll('a').length, 7)
  assert.equal(rail.querySelectorAll('[aria-current=page]').length, 1)
  assert.ok(!doc.querySelector('.settings-switcher'))
  assert.deepEqual(requests.map(r => r.path), ['auth/me', 'admin/membership'])
  rail.querySelector('a[href$="#embedding-settings"]').click()
  await flush()
  assert.equal(router.currentRoute.value.query.source, 'bookmark')
  assert.equal(rail.querySelector('[aria-current=page]').textContent.trim(), '检索模型')
  assert.equal(rail.querySelectorAll('[aria-current=page]').length, 1)
  assert.ok(doc.querySelector('#embedding-settings') && !doc.querySelector('.admin-stats'))
  assert.equal(requests.at(-1).path, 'embedding')
  router.back()
  await flush()
  assert.ok(doc.querySelector('.admin-stats'))
  router.forward()
  await flush()
  assert.ok(doc.querySelector('#embedding-settings'))
  assert.ok(requests.every(r => !r.body))
})

test('mobile admin actions refresh only the active panel and protect drafts on resize', async t => {
  const { doc, requests, router, media, ui } = await mountAdmin(t, { width: 390 })
  const menu = () => doc.querySelector('.settings-switcher [role=combobox]')
  const refresh = () => doc.querySelector('.settings-switcher > .icon-button')
  const resize = async small => {
    media.matches = small
    media.dispatchEvent(new doc.defaultView.Event('change'))
    await flush()
  }
  assert.equal(menu().textContent.trim(), '用户与套餐')
  assert.ok(!doc.querySelector('.settings-nav'))
  refresh().click()
  await flush()
  assert.equal(requests.filter(r => r.path === 'admin/membership').length, 2)
  menu().click()
  await flush()
  assert.equal(doc.querySelectorAll('[role=option]').length, 7)
  const option = label => [...doc.querySelectorAll('[role=option]')].find(el => el.textContent.trim() === label)
  option('联网服务').click()
  await flush()
  assert.equal(router.currentRoute.value.hash, '#web-tools')
  const field = doc.querySelector('.settings-content input[type=password]')
  field.value = 'local-draft'
  field.dispatchEvent(new doc.defaultView.Event('input', { bubbles: true }))
  const reads = requests.length
  await resize(false)
  assert.equal(doc.querySelector('.settings-nav [aria-current]').textContent.trim(), '联网服务')
  await resize(true)
  assert.equal(doc.querySelector('.settings-content input[type=password]'), field)
  assert.equal(requests.length, reads)
  await router.push('/admin#billing')
  await flush()
  assert.ok(!doc.querySelector('.settings-content input[type=password]'))
  assert.equal(menu().textContent.trim(), '订阅与账单')
  refresh().click()
  await flush()
  assert.deepEqual(requests.slice(-2).map(r => r.path), ['admin/billing','admin/membership'])
  await router.push('/admin#web-tools')
  await flush()
  assert.equal(doc.querySelector('.settings-content input[type=password]').value, '')
  menu().click()
  await flush()
  for (const key of ['End', 'Enter']) {
    menu().dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key, bubbles: true }))
    await flush()
  }
  assert.equal(router.currentRoute.value.hash, '#storage-config')
  assert.deepEqual(requests.slice(-2).map(r => r.path), ['storage','system/status'])
  assert.ok(doc.querySelector('.storage-status') && !refresh())
  ui.user.admin = false
  await flush()
  assert.ok(!doc.querySelector('.admin-workspace, .settings-switcher, .storage-status'))
  assert.ok(doc.querySelector('main').textContent.includes('仅管理员可访问'))
  assert.ok(requests.every(r => !r.body))
})

test('member management tabs respond to arrows and Home/End without issuing new requests', async t => {
  const { doc, requests } = await mountAdmin(t)
  const active = () => doc.querySelector('.membership-tabs [aria-selected=true]')
  const count = requests.length
  for (const [key, label] of [['ArrowRight','套餐设置'], ['End','注册设置'], ['Home','用户与用量'], ['ArrowLeft','注册设置']]) {
    active().dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key, bubbles: true }))
    await flush()
    assert.equal(active().textContent.trim(), label)
    assert.equal(doc.activeElement, active())
    assert.equal(doc.querySelectorAll('.membership-tabs [tabindex="0"]').length, 1)
    assert.equal(doc.getElementById(active().getAttribute('aria-controls')).getAttribute('aria-labelledby'), active().id)
  }
  assert.equal(requests.length, count)
})

test('a non-admin mobile direct link exposes no sections and makes no admin requests', async t => {
  const { doc, requests } = await mountAdmin(t, { path: '/admin#storage-config', width: 320, admin: false })
  assert.ok(doc.querySelector('main').textContent.includes('仅管理员可访问'))
  assert.ok(!doc.querySelector('.settings-switcher, .settings-content'))
  assert.deepEqual(requests.map(r => r.path), ['auth/me'])
})

test('personal settings own language and local motion, and preserve other workspace choices', async t => {
  const { doc, click, storage, requests } = await mountSettings(t)
  assert.ok(doc.querySelector('.workspace-sidebar a[href$="/settings"]'))
  assert.equal(doc.querySelector('.workspace-sidebar .language-toggle'), null)
  assert.deepEqual(requests.map(r => r.path), ['auth/me'])
  assert.equal(doc.querySelectorAll('.settings-nav a').length, 9)
  assert.ok(!doc.querySelector('#recovery-email, #ai-memory, .profile-panel'))
  const open = doc.querySelector('.settings-page .motion-choice')
  assert.match(open.textContent, /星轨/)
  const count = requests.length
  open.focus()
  open.click()
  await flush()
  for (const name of ['绽放','声波','思考中','调用工具','已完成','减少动态效果','完成']) await click(name)
  assert.equal(doc.querySelector('.motion-review'), null)
  assert.equal(doc.activeElement, open)
  assert.equal(doc.querySelector('.app-shell').dataset.motion, 'off')
  assert.deepEqual(JSON.parse(storage.getItem('trovedeck.ui.synthetic')), { ...preference, mark: 'wave', reduced: true })
  await click('English')
  assert.match(open.textContent, /Wave/)
  assert.equal(storage.getItem('trove.interface.language'), 'en')
  await click('简体中文')
  assert.match(open.textContent, /声波/)
  open.click()
  await flush()
  doc.dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await flush()
  assert.equal(doc.querySelector('.motion-review'), null)
  assert.equal(requests.length, count, 'preferences must not trigger a model, tool or server request')
  doc.querySelector('.workspace-sidebar a[href$="/assistant"]').click()
  await flush()
  assert.equal(doc.querySelector('.app-shell').dataset.view, 'desk')
  assert.ok(doc.querySelector('.assistant-welcome .agent-mark.wave'))
  assert.equal(doc.querySelector('.motion-choice, .language-toggle'), null)
  assert.ok(!requests.some(request => request.path === 'assistant/runs'))
})

test('timezone follows account refreshes without saving or losing edits between categories', async t => {
  const { doc, requests, select, ui, button } = await mountSettings(t)
  const zone = () => doc.querySelector('.settings-content [role=combobox]')
  assert.equal(zone().textContent.trim(), 'UTC')
  ui.user.timezone = 'Europe/London'
  await flush()
  assert.equal(zone().textContent.trim(), 'Europe/London')
  zone().click()
  await flush()
  const tokyo = [...doc.querySelectorAll('[role=option]')].find(el => el.textContent.trim() === 'Asia/Tokyo')
  tokyo.click()
  await flush()
  await select('profile')
  await select('general')
  assert.equal(zone().textContent.trim(), 'Asia/Tokyo')
  assert.equal(button('保存时区').disabled, false)
  assert.ok(requests.every(r => !r.body))
})

test('personal links isolate data loads, preserve query and drafts, and support history', async t => {
  const { doc, requests, router, select, ui } = await mountSettings(t, { path: '/settings?from=profile#profile' })
  const field = doc.querySelector('#profile input[autocomplete=nickname]')
  field.value = '草稿'
  field.dispatchEvent(new doc.defaultView.Event('input', { bubbles: true }))
  await select('appearance')
  assert.equal(router.currentRoute.value.query.from, 'profile')
  assert.ok(!doc.querySelector('#profile'))
  doc.querySelectorAll('.theme-modes [role=radio]')[1].click()
  await flush()
  assert.equal(ui.themePreview.mode, 'dark')
  router.back()
  await flush()
  assert.equal(ui.themePreview, null)
  assert.equal(doc.querySelector('#profile input[autocomplete=nickname]').value, '草稿')
  router.forward()
  await flush()
  assert.equal(ui.themePreview.mode, 'dark')
  await select('general')
  assert.equal(ui.themePreview, null)
  assert.ok(requests.every(r => r.path === 'auth/me' && !r.body))
  await select('assistant-attachments')
  assert.ok(doc.querySelector('#assistant-attachments'))
  assert.equal(requests.at(-1).path, 'assistant/attachments')
  await select('ai-memory')
  assert.ok(doc.querySelector('#ai-memory'))
  assert.deepEqual(requests.slice(-2).map(r => r.path), ['assistant/memories', 'query/kb_list_libraries'])
  await select('personal-mcp')
  assert.ok(doc.querySelector('#personal-mcp'))
  assert.equal(requests.at(-1).path, 'assistant/connections')
  assert.ok(!requests.some(r => ['audit', 'clients', 'auth/recovery-email'].includes(r.path)))
})

test('category changes discard credentials and a failed activity load leaves other sections usable', async t => {
  const { doc, requests, router, select, click } = await mountSettings(t, { path: '/settings#recovery-email', failActivity: true })
  assert.ok(doc.querySelector('#recovery-email .notice.warning'))
  const pass = doc.querySelector('input[type=password]')
  pass.value = 'placeholder'
  pass.dispatchEvent(new doc.defaultView.Event('input', { bubbles: true }))
  await select('activity')
  assert.ok(!doc.querySelector('input[type=password]'))
  assert.ok(doc.querySelector('.settings-content [role=alert]'))
  assert.deepEqual(requests.map(r => r.path), ['auth/me','auth/recovery-email','audit'])
  await select('mcp-clients')
  assert.ok(!doc.querySelector('.settings-content [role=alert]'))
  assert.equal(requests.at(-1).path, 'clients')
  await click('添加客户端')
  assert.ok(doc.querySelector('[role=dialog]'))
  await router.push('/settings#security')
  await flush()
  assert.ok(!doc.querySelector('[role=dialog]'))
  assert.equal(doc.querySelector('input[type=password]').value, '')
  await router.push('/settings#unknown')
  await flush()
  assert.ok(doc.querySelector('.interface-settings'))
  assert.ok(requests.every(r => !r.body))
})

test('mobile settings support keyboard selection, actions, and switching to the desktop rail', async t => {
  const { doc, router, click, media } = await mountSettings(t, { width: 390 })
  const selector = doc.querySelector('.settings-switcher [role=combobox]')
  assert.ok(selector && !doc.querySelector('.settings-nav'))
  selector.click()
  await flush()
  assert.equal(doc.querySelectorAll('[role=option]').length, 9)
  for (const key of ['End', 'Enter']) {
    selector.dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key, bubbles: true }))
    await flush()
  }
  assert.equal(router.currentRoute.value.hash, '#activity')
  assert.equal(selector.textContent.trim(), '最近操作')
  assert.ok(doc.querySelector('.settings-content .empty'))
  await click('更多账户操作')
  assert.ok(doc.querySelector('.settings-more a[href$="/membership"]'))
  assert.ok(!doc.querySelector('.settings-more a[href$="/admin"]'))
  media.matches = false
  media.dispatchEvent(new doc.defaultView.Event('change'))
  await flush()
  assert.ok(!doc.querySelector('.settings-more, .settings-switcher'))
  assert.equal(doc.querySelector('.settings-nav [aria-current]').textContent.trim(), '最近操作')
})

test('reviewing a proposal in split view survives new results and a list refresh', async t => {
  const old = { id: 'a', kind: 'todos', title: '第一份建议', state: 'proposed', created_at: '2026-10-10T10:20:30Z',
    sources: [], payload: { items: [{ title: '要核对的事项', priority: 1 }] } }
  const { doc, streams, click, requests } = await mount(t, run(), ({ path }) => {
    if (path === 'assistant/conversations/one/artifacts') return { items: [old] }
    if (path === 'assistant/artifacts/a') return old
  })
  await click('分栏')
  doc.querySelector('.assistant-artifact-panel .assistant-artifact-card').click()
  await flush()
  const check = doc.querySelector('.assistant-todo-proposal input')
  check.click()
  streams[0].push(1, 'artifact', { id: 'b', title: '第二份建议', kind: 'document', state: 'proposed' })
  await flush()
  assert.match(doc.querySelector('.assistant-artifact-panel').textContent, /第一份建议/)
  assert.equal(doc.querySelector('.assistant-todo-proposal input').checked, false)
  assert.match(doc.querySelector('.assistant-turn-artifacts').textContent, /第二份建议/)
  assert.equal(requests.filter(r => r.path.includes('assistant/artifacts/')).length, 1)
})

test('a lost approval response disables both actions and never automatically replays the write', async t => {
  const record = { ...run('awaiting_approval'), blocks: [tool('pending')] }
  const { doc, click, button, requests } = await mount(t, record, ({ path }) => {
    if (path === 'assistant/approvals/call') {
      Object.assign(record, { state: 'interrupted', blocks: [tool('unknown')] })
      return { error: { message: 'unavailable' } }
    }
  })
  await click('允许一次')
  assert.equal(button('允许一次').disabled, true)
  assert.equal(button('拒绝').disabled, true)
  assert.match(doc.querySelector('.assistant-stream-notice').textContent, /尚未确认/)
  await click('重新载入')
  assert.equal(button('允许一次'), undefined)
  assert.match(doc.querySelector('.needs-review').textContent, /不要直接重复执行/)
  assert.equal(requests.filter(r => r.path === 'assistant/approvals/call').length, 1)
})

test('language changes update the live approval without sending, granting or changing the payload', async t => {
  const proposal = tool('pending')
  const original = '登录 {0} · 创建待办清单'
  proposal.preview.label = '创建待办清单'
  proposal.preview.risk = '将修改所列记录。请核对目标和全部参数后决定。'
  proposal.preview.targets = [{ id:'target', title: original }]
  proposal.arguments.name = original
  const record = { ...run('awaiting_approval'), prompt: original, blocks: [proposal] }
  const { doc, language, requests, streams, button } = await mount(t, record, ({ path }) =>
    path === 'assistant/approvals/call' ? { ...run('completed'), blocks: [tool('denied')] } : undefined)
  const count = requests.length
  const streamCount = streams.length
  const card = doc.querySelector('.needs-approval')
  assert.ok(button('拒绝'))
  language.value = 'en'
  await flush()
  assert.equal(doc.querySelector('.needs-approval'), card)
  assert.equal(card.getAttribute('aria-label'), 'Create task list')
  assert.match(card.textContent, /Review the targets and all arguments/)
  assert.match(card.querySelector('.assistant-targets').textContent, /登录 \{0\} · 创建待办清单/)
  assert.equal(JSON.parse(card.querySelector('pre').textContent).name, original)
  assert.equal(doc.querySelector('.assistant-user-message').textContent, original)
  assert.ok(button('Deny'))
  assert.ok(button('Allow once'))
  assert.equal(requests.length, count)
  assert.equal(streams.length, streamCount)
  language.value = 'zh-CN'
  await flush()
  assert.equal(card.getAttribute('aria-label'), '创建待办清单')
  button('拒绝').click()
  await flush()
  assert.deepEqual(requests.filter(r => r.path.startsWith('assistant/approvals')).map(a => a.body),
    [{ allow: false, fingerprint: 'current' }])
})
