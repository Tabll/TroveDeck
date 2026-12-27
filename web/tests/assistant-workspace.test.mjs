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
          const app = createApp(window.openSettings ? App : { render() { return h(Page, {
            ...state, ref: 'page', 'onUpdate:layout': v => state.layout = v,
          }) } })
          for (const [name, component] of Object.entries({ ${controls.join(',')} })) app.component(name, component)
          window.ready = router.push(window.openSettings ? '/settings' : '/assistant?conversation=one').then(() => {
            installDialogs()
            const view = app.use(router).mount('#app')
            return { app, view, state, language }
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
async function mount(t, record, answer, appearance) {
  const errors = [], requests = [], streams = []
  const virtualConsole = new VirtualConsole()
  virtualConsole.on('jsdomError', e => errors.push(e.message)).on('error', e => errors.push(String(e)))
  const dom = new JSDOM('<!doctype html><div id="app"></div>', {
    url: 'http://localhost/app/assistant', runScripts: 'outside-only', pretendToBeVisual: true, virtualConsole,
  })
  const win = dom.window, doc = win.document
  win.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
  win.innerWidth = 1360
  win.EventSource = class {
    constructor(url) { this.url = url; streams.push(this) }
    addEventListener() {}
    close() { this.closed = true }
    push(seq, kind, payload) { this.onmessage({ data: JSON.stringify({ seq, kind, payload }) }) }
  }
  win.fetch = async (url, options) => {
    const path = url.split('?')[0].replace('/api/v1/', '')
    const request = { path, body: options.body && JSON.parse(options.body), headers: options.headers }
    requests.push(request)
    const custom = await answer?.(request)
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
  if (appearance) {
    win.openSettings = true
    win.localStorage.setItem('trovedeck.ui.synthetic', JSON.stringify(appearance))
  }
  win.eval(script)
  const { app, state, view, language } = await win.ready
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
  return { doc, requests, streams, state, language, storage: win.localStorage, page: view.$refs.page, button, click, type }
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

test('personal settings own language and local motion, and preserve other workspace choices', async t => {
  const preference = { layout: 'desk', mark: 'orbit', reduced: false, collapsed: false }
  const fixtures = {
    'auth/me': { user_id: 'synthetic', username: 'demo', timezone: 'UTC' },
    'auth/recovery-email': { available: false },
    'assistant/attachments': { bytes: 0, limit: 1024, count: 0, drafts: 0, draft_items: [] },
    'assistant/memories': { allowed: true, settings: {}, usage: { count: 0, bytes: 0 }, limits: { count: 5, bytes: 512 }, items: [] },
    clients: { items: [] }, audit: { items: [] },
  }
  const { doc, click, storage, requests } = await mount(t, null, ({ path }) => fixtures[path], preference)
  assert.ok(doc.querySelector('.workspace-sidebar a[href$="/settings"]'))
  assert.equal(doc.querySelector('.workspace-sidebar .language-toggle'), null)
  assert.ok(doc.querySelector('#recovery-email .notice.warning'))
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
