import { before, test } from 'node:test'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'
import { renderReview } from '../lab/build.mjs'

let html
before(async () => { html = await renderReview() })
const flush = () => new Promise(resolve => setImmediate(resolve))

// Exercise the portable HTML, with no HTTP server, no clock sleeps and no preview backend.
async function open(t, query = '') {
  const timers = new Map()
  let seq = 0
  const requests = []
  const dom = new JSDOM(html, {
    url: 'file:///design/index.html' + query, runScripts: 'dangerously', pretendToBeVisual: true,
    beforeParse(window) {
      window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
      window.setTimeout = (fn, delay) => {
        timers.set(++seq, { fn, delay })
        return seq
      }
      window.clearTimeout = id => timers.delete(id)
      window.fetch = url => { requests.push(url); throw new Error('Unexpected network request') }
    },
  })
  const doc = dom.window.document
  t.after(() => {
    dom.window.close()
    assert.deepEqual(requests, [])
  })
  await flush()
  function button(name) {
    return [...doc.querySelectorAll('button')].find(b => (b.ariaLabel || b.textContent.trim()) === name)
  }
  async function click(name) {
    const control = button(name)
    assert.ok(control, 'Expected button ' + name)
    assert.ok(!control.disabled)
    control.focus()
    control.click()
    await flush()
  }
  async function tick() {
    const [id, timer] = [...timers].sort((a, b) => a[1].delay - b[1].delay)[0] ?? []
    assert.ok(timer, 'Expected a scheduled replay event')
    timers.delete(id)
    timer.fn()
    await flush()
  }
  return { doc, button, click, timers, tick }
}

test('the standalone review loads offline, reuses a single decision, and transfers focus to the receipt', async t => {
  const { doc, click, button, tick, timers } = await open(t)
  assert.match(doc.querySelector('meta[http-equiv]').content, /connect-src 'none'/)
  assert.equal(doc.querySelectorAll('script[src], link[rel="stylesheet"], img:not([src^="data:"])').length, 0)
  assert.match(doc.querySelector('.cover img').src, /^data:image\/jpeg/)
  const allow = button('允许一次')
  await click('允许一次')
  assert.ok(allow.disabled)
  assert.equal(doc.activeElement.className, 'attention-slot')
  allow.click()
  assert.equal(timers.size, 1)
  await tick()
  assert.equal(doc.activeElement, button('查看待办'))
  await click('查看待办')
  const tasks = [...doc.querySelectorAll('.todo')].filter(row => row.textContent.includes('预约岚山'))
  assert.equal(tasks.length, 1)
  tasks[0].querySelector('input').click()
  await flush()
  await click('已完成')
  assert.ok(doc.querySelector('.checked').textContent.includes('预约岚山'))
  await click('总览')
  assert.equal(doc.querySelector('.todo .checked'), null)
  assert.deepEqual([...doc.querySelectorAll('.todo time')].map(d => d.textContent), ['2026-12-28', '2026-12-31'])
})

test('external uncertainty is visible without retry, even with the activity list closed', async t => {
  const { doc, click, button, tick, timers } = await open(t, '?case=share&view=quiet')
  await click('允许一次')
  await tick()
  assert.match(doc.querySelector('[role=alert]').textContent, /结果待核对/)
  assert.equal(doc.querySelector('[role=alert]').closest('[inert]'), null)
  for (const name of ['重播演示', '重播示例', '允许一次', '重试读取']) assert.equal(button(name), undefined)
  assert.equal(timers.size, 0)
})

test('the motion sampler, reduced motion, step and stop controls leave the active scenario intact', async t => {
  const { doc, click, button, timers } = await open(t, '?demo=motion&play=1')
  await click('声波')
  await click('减少动态效果')
  await click('已完成')
  assert.equal(doc.querySelector('.motion-frame .is-live'), null)
  assert.equal(doc.documentElement.dataset.motion, 'off')
  await click('完成')
  assert.match(button('选择思考动效').textContent, /声波/)
  await click('暂停回放')
  assert.equal(timers.size, 0)
  await click('下一步')
  await click('下一步')
  await click('下一步')
  assert.equal(doc.querySelectorAll('.trace-row.executing').length, 2)
  assert.match(doc.querySelector('.summary-text').textContent, /已暂停 · 并行查询 2 项/)
  await click('停止本轮')
  assert.match(doc.querySelector('.receipt').textContent, /已停止/)
  assert.equal(timers.size, 0)
  assert.equal(button('允许一次'), undefined)
})
