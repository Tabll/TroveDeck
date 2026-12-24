import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync, readdirSync } from 'node:fs'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<!doctype html><html></html>', { url: 'https://workspace.test/app/' })
globalThis.window = dom.window
globalThis.document = dom.window.document
const { computed } = await import('vue')
const { language, tr, serviceText, toolLabel } = await import('../src/i18n.ts')
const { installLanguage, selectLanguage } = await import('../src/webLanguage.ts')
const { monthTitle, monthLabel, yearLabel, recurrenceLabel } = await import('../src/calendarText.ts')
const { planName, planDescription } = await import('../src/membership.ts')
const { navigation } = await import('../src/navigation.ts')
const { stateLabel } = await import('../src/assistant.ts')
const { traceItem } = await import('../src/assistantActivity.ts')
const read = path => readFileSync(new URL(path, import.meta.url), 'utf8')
const web = JSON.parse(read('../src/locales/en.json'))
const shared = JSON.parse(read('../src/locales/shared/interface.en.json'))
const service = JSON.parse(read('../src/locales/shared/service.en.json'))
const all = { ...shared, ...web }
const slots = text => (text.match(/\{\d+\}/g) || []).sort()
const tags = text => text.match(/<\/?[a-z][^>]*>/gi) || []
after(() => dom.window.close())

test('UI catalogs have disjoint keys and every translation preserves placeholders and markup', () => {
  assert.deepEqual(Object.keys(web).filter(key => Object.hasOwn(shared, key)), [])
  for (const [key, value] of [...Object.entries(all), ...Object.entries(service)]) {
    assert.ok(value.trim(), key)
    assert.doesNotMatch(value, /\p{Script=Han}/u, key)
    assert.deepEqual(slots(value), slots(key), key)
    if (key.includes('</')) assert.deepEqual(tags(value), tags(key), key)
    if (key.endsWith('#one')) assert.ok(Object.hasOwn(all, key.slice(0, -4)), key)
  }
})

test('English covers literal labels in Vue, the phone editor and both native apps', () => {
  const missing = new Set()
  for (const root of ['../src/', '../../ios/KnowledgeCenter/', '../../android/app/src/main/java/']) {
    for (const file of readdirSync(new URL(root, import.meta.url), { recursive: true })) {
      if (!/\.(vue|ts|kt|swift)$/.test(file)) continue
      const code = read(root + file)
      const mobile = !root.startsWith('../src') || file.startsWith('mobile/')
        || file === 'richArticle.ts' || file === 'assistantMarkdown.ts'
      const check = (source, table = mobile ? shared : all) => {
        const key = source.replaceAll('\\n', '\n').replaceAll("\\'", "'").replaceAll('\\"', '"')
        if (/\p{Script=Han}/u.test(key) && !Object.hasOwn(table, key))
          missing.add(file + ' – ' + key)
      }
      for (const hit of code.matchAll(/\btr\(\s*(['"])((?:\\.|(?!\1)[^\\])*)\1/g)) check(hit[2])
      for (const map of code.matchAll(/\btranslatedLabels\(\{([\s\S]*?)\}\)/g))
        for (const hit of map[1].matchAll(/:\s*'([^']+)'/g)) check(hit[1])
      // The editor also imports sourceLocation, but not the web-only scope picker.
      if (file === 'assistantResults.ts') {
        const location = code.match(/export function sourceLocation\b[\s\S]+?\n\}/)?.[0]
        assert.ok(location)
        for (const hit of location.matchAll(/tr\('([^']+)'/g)) check(hit[1], shared)
      }
      if (file.endsWith('AssistantActivity.kt'))
        for (const hit of code.matchAll(/(?:Bloom|Orbit|Wave|Flow|Desk|Quiet)\("([^"]+)"\)/g)) check(hit[1])
      if (file === 'mobile/editor.ts')
        for (const hit of code.matchAll(/(?:action\(|labelButton\(\w+,\s*)'([^']+)'/g)) check(hit[1])
    }
  }
  assert.deepEqual([...missing], [])
})

test('a late English download cannot override a newer language choice', async () => {
  const stop = await installLanguage()
  try {
    const first = selectLanguage('en')
    await selectLanguage('zh-CN')
    await first
    assert.equal(language.value, 'zh-CN')
    assert.equal(document.documentElement.lang, 'zh-CN')
    assert.equal(window.localStorage.getItem('trove.interface.language'), 'zh-CN')
  } finally { stop(); window.localStorage.clear() }
})

test('preference persists, updates other tabs, and keeps navigation and status codes stable', async () => {
  const storage = window.localStorage
  storage.clear()
  const stop = await installLanguage()
  const assistant = navigation.find(item => item.path === 'assistant')
  const label = computed(() => assistant.label + ' · ' + stateLabel.completed)
  try {
    assert.equal(document.documentElement.lang, 'zh-CN')
    assert.match(label.value, /^智能助手/)
    await selectLanguage('en')
    assert.equal(document.documentElement.lang, 'en')
    assert.equal(assistant.path, 'assistant')
    assert.equal(label.value, 'Assistant · ' + all['已完成'])
    assert.equal(storage.getItem('trove.interface.language'), 'en')
  } finally { stop() }
  language.value = 'zh-CN'
  const cleanup = await installLanguage()
  try {
    assert.equal(language.value, 'en')
    const change = (key, newValue) => window.dispatchEvent(new window.StorageEvent('storage', { key, newValue }))
    change('another-preference', 'zh-CN')
    assert.equal(language.value, 'en')
    change('trove.interface.language', 'unsupported')
    assert.equal(language.value, 'zh-CN')
    assert.equal(assistant.label, '智能助手')
    change('trove.interface.language', 'en')
    change('trove.interface.language', null)
    assert.equal(document.documentElement.lang, 'zh-CN')
    change('trove.interface.language', 'en')
    change(null, null)
    assert.equal(language.value, 'zh-CN')
  } finally { cleanup(); storage.clear() }
})

test('localization still works in a tab when browser storage is blocked', async () => {
  const original = Object.getOwnPropertyDescriptor(window, 'localStorage')
  Object.defineProperty(window, 'localStorage', { configurable: true, get() { throw new Error('blocked') } })
  const stop = await installLanguage()
  try {
    assert.equal(language.value, 'zh-CN')
    await selectLanguage('en')
    assert.equal(tr('登录'), 'Sign in')
    selectLanguage('zh-CN')
    assert.equal(tr('登录'), '登录')
  } finally { stop(); Object.defineProperty(window, 'localStorage', original) }
})

test('calendar labels, plural counts and parameters switch without translating user data', async () => {
  const stop = await installLanguage()
  try {
    const date = new Date(2026, 11, 24)
    const title = '登录 {0} {1} $& <tag>'
    const tool = { kind: 'tool', name: 'kb_read_article', key: 'test', preview: { label: '阅读文章原文', targets: [{ title }] } }
    assert.equal(yearLabel(2026), '2026 年')
    assert.equal(monthTitle(date), '2026 年 12 月')
    assert.equal(recurrenceLabel('weekly', 2), '每 2 周')
    await selectLanguage('en')
    assert.equal(monthTitle(date), 'December 2026')
    assert.equal(monthLabel(12), 'Dec')
    assert.equal(yearLabel(2026), '2026')
    assert.equal(recurrenceLabel('weekly', 2), 'every 2 weeks')
    assert.equal(tr('{0} 项', 0), '0 items')
    assert.equal(tr('{0} 项', 1), '1 item')
    assert.equal(tr('{0} 项', 2), '2 items')
    assert.equal(tr('{0} 字符', '1'), '1 character')
    assert.equal(tr('{0} 字符', '1,001'), '1,001 characters')
    assert.equal(tr('{0}：{1}', title, 3), title + ': 3')
    assert.equal(serviceText('用户名或密码不正确'), 'Incorrect username or password.')
    assert.equal(serviceText('未收录的提示 {1}'), '未收录的提示 {1}')
    assert.equal(serviceText('登录'), '登录')
    assert.equal(toolLabel('网页搜索 · 登录 · example', 'web_search'), 'Web search · 登录 · example')
    assert.equal(traceItem(tool).label, 'Read original article')
    assert.equal(traceItem(tool).detail, title)
    assert.equal(tool.preview.label, '阅读文章原文')
    assert.equal(tr('Unrecognized {0}', title), 'Unrecognized ' + title)
    assert.equal(tr('toString'), 'toString')
  } finally { selectLanguage('zh-CN'); stop(); window.localStorage.clear() }
})

test('only the built-in plan copy changes, including names that coincide with UI labels', async () => {
  const stop = await installLanguage()
  try {
    const free = { kind: 'free', name: '免费套餐', description: '开始整理你的知识与计划' }
    assert.equal(planName(free), free.name)
    await selectLanguage('en')
    assert.equal(planName(free), 'Free')
    assert.equal(planDescription(free), 'Organize your notes and plans')
    assert.equal(planName({ ...free, name: '登录' }), '登录')
    assert.equal(planName({ ...free, kind: 'custom' }), free.name)
    assert.equal(planDescription({ ...free, kind: 'custom' }), free.description)
    assert.equal(planDescription({ ...free, description: '登录 {0}' }), '登录 {0}')
  } finally { selectLanguage('zh-CN'); stop(); window.localStorage.clear() }
})
