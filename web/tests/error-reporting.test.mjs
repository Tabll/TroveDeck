import assert from 'node:assert/strict'
import { test } from 'node:test'
import { JSDOM } from 'jsdom'
import { installErrorReporting } from '../src/errorReporting.ts'

function setup(t) {
  const dom = new JSDOM('<div>private-content</div>', { url: 'https://kb.example/app/secrets?q=private-query' })
  const win = dom.window
  const reports = [], previous = []
  const app = { config: { errorHandler: (...args) => previous.push(args) } }
  const original = app.config.errorHandler
  win.document.cookie = 'kc_csrf=synthetic-csrf; path=/'
  win.fetch = async (url, options) => {
    reports.push({ url, options, body: JSON.parse(options.body) })
    throw new Error('unreachable')
  }
  const remove = installErrorReporting(app, win)
  t.after(() => { remove(); win.close() })
  const reject = reason => {
    const event = new win.Event('unhandledrejection')
    Object.defineProperty(event, 'reason', { value: reason })
    win.dispatchEvent(event)
  }
  return { win, app, original, previous, reports, reject, remove }
}

test('Vue, window and promise reports contain only classifications and own static asset positions', t => {
  const { win, app, previous, reports, reject } = setup(t)
  const error = new TypeError('private-message')
  error.stack = 'private-message\n at handler (https://kb.example/app/assets/index-x_4.js:18:77)\n at private-path'
  app.config.errorHandler(error, { data: 'private-info' }, 'private-context')
  assert.equal(previous[0][0], error)
  win.dispatchEvent(new win.ErrorEvent('error', {
    error: new ReferenceError('private-name'), filename: 'https://kb.example/app/assets/page-D0.js',
    lineno: 4, colno: 15,
  }))
  reject({ name: 'private-type', stack: 'at fn (https://external.example/app/assets/private-code.js:1:2)' })
  assert.deepEqual(reports.map(r => r.body), [
    { source: 'vue', kind: 'TypeError', asset: 'index-x_4.js', line: 18, column: 77 },
    { source: 'window', kind: 'ReferenceError', asset: 'page-D0.js', line: 4, column: 15 },
    { source: 'unhandledrejection', kind: 'Error' },
  ])
  assert.equal(new Set(reports.map(r => r.options.headers['Idempotency-Key'])).size, 3)
  for (const { url, options } of reports) {
    assert.equal(url, '/api/v1/diagnostics/web-error')
    assert.equal(options.method, 'POST')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.referrerPolicy, 'origin')
    assert.equal(options.headers['X-CSRF-Token'], 'synthetic-csrf')
    assert.doesNotMatch(options.body, /private-|synthetic|https:|cookie|stack|message/)
  }
})

test('Errors are bounded, deduplicated and detached on logout, without recursion on failed delivery', t => {
  const { win, app, original, previous, reports, reject, remove } = setup(t)
  for (const reason of [{ status: 403 }, { status: 503 }, { name: 'AbortError' }]) reject(reason)
  reject({ get name() { throw Error('bad getter') } })
  assert.equal(reports.length, 0)
  for (let i = 0; i < 20; i++) {
    const error = { stack: `https://kb.example/app/assets/page.js:5:${i + 1}` }
    reject(error)
    reject(error)
  }
  assert.equal(reports.length, 10)
  assert.equal(reports[9].body.column, 10)
  remove()
  assert.equal(app.config.errorHandler, original)
  app.config.errorHandler(new Error('private'))
  assert.equal(previous.length, 1)
  assert.doesNotThrow(() => win.dispatchEvent(new win.ErrorEvent('error', { error: Error('private') })))
  assert.equal(reports.length, 10)
})

test('No reports without a session cookie and no untrusted paths, message or URL queries in a report', t => {
  const { win, reject, reports } = setup(t)
  win.document.cookie = 'kc_csrf=; max-age=0; path=/'
  reject(Error('private'))
  assert.equal(reports.length, 0)
  win.document.cookie = 'kc_csrf=synthetic; path=/'
  reject({ stack: 'https://kb.example/app/assets/index.js?private-query:3:2' })
  assert.deepEqual(reports[0].body, { source: 'unhandledrejection', kind: 'Error' })
})

test('Window diagnostics keep line-only frames and separate location classes without sending identifiers', t => {
  const { win, reports } = setup(t)
  function windowError(filename, lineno = 0, colno = 0, stack = '') {
    win.dispatchEvent(new win.ErrorEvent('error', {
      message: 'private-content', error: { name: 'Error', stack }, filename, lineno, colno,
    }))
  }
  windowError('https://kb.example/app/assets/panel-2.js', 19)
  windowError('https://kb.example/app/assets/panel-2.js', 19, 0,
    'onReady@https://kb.example/app/assets/panel-2.js:19:41')
  windowError('https://kb.example/app/assets/panel-2.js?private-token', 9, 7)
  windowError('chrome-extension://private-id/script.js', 1, 1)
  windowError('https://private-host.invalid/app/assets/name.js', 3, 8)
  windowError('blob:private-content')
  windowError('moz-extension://another-private-id/path', 1, 1)
  assert.deepEqual(reports.map(r => r.body), [
    { source: 'window', kind: 'Error', asset: 'panel-2.js', line: 19 },
    { source: 'window', kind: 'Error', asset: 'panel-2.js', line: 19, column: 41 },
    { source: 'window', kind: 'Error', script_context: 'same_origin' },
    { source: 'window', kind: 'Error', script_context: 'extension' },
    { source: 'window', kind: 'Error', script_context: 'external' },
    { source: 'window', kind: 'Error', script_context: 'unknown' },
  ])
  for (const { options } of reports) {
    assert.doesNotMatch(options.body, /private-|https?:|\.invalid|token|stack|message|chrome-extension/)
  }
})

test('Line-only frames never copy query strings, paths or foreign asset locations', t => {
  const { reject, reports } = setup(t)
  reject({ name: 'TypeError', stack: 'at test (https://kb.example/app/assets/view.js:57)' })
  reject({ name: 'Error', stack: 'https://elsewhere.invalid/?url=https://kb.example/app/assets/private.js:1:2' })
  reject({ name: 'ReferenceError', stack: 'https://kb.example/app/assets/not-approved.js?private=1:29:3' })
  assert.deepEqual(reports.map(r => r.body), [
    { source: 'unhandledrejection', kind: 'TypeError', asset: 'view.js', line: 57 },
    { source: 'unhandledrejection', kind: 'Error' },
    { source: 'unhandledrejection', kind: 'ReferenceError' },
  ])
})
