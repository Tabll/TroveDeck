import { moduleURL } from './module-url.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body></body>', {url:'http://localhost/app/'})
for (const key of ['window','document','Element','HTMLElement','SVGElement','location','history']) globalThis[key] = dom.window[key]
const { createApp, nextTick } = await import('vue')
const { createRouter, createMemoryHistory } = await import('vue-router')
const navigationURL = moduleURL(stripTypeScriptTypes(readFileSync(new URL('../src/adminNavigation.ts', import.meta.url),'utf8')))
const { redirectLegacyAdminSettings, activeAdminSection } = await import(navigationURL)
const fixturesURL = moduleURL(`
import { reactive, h, onMounted, onUnmounted } from '${import.meta.resolve('vue')}'
export const ui = reactive({user:{admin:true}})
export const mounted = [], unmounted = []
const panel = name => ({setup(_, {expose}) { onMounted(()=>mounted.push(name)); onUnmounted(()=>unmounted.push(name)); expose({refresh(){}}); return ()=>h('section', {'data-panel':name}, name) }})
export const MembershipAdmin=panel('members'), BillingAdmin=panel('billing'), AssistantSettings=panel('assistant'), WebToolsSettings=panel('web'), SpeechSettings=panel('speech'), EmbeddingSettings=panel('embedding'), StorageSettings=panel('storage'), StorageStatus=panel('status')
`)
const fixtures = await import(fixturesURL)
dom.window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} })
function compile(file) {
 const { descriptor } = parse(readFileSync(new URL('../src/' + file, import.meta.url), 'utf8'))
 let source = stripTypeScriptTypes(compileScript(descriptor, { id:'admin-test', inlineTemplate:true }).content)
 for (const name of ['vue','vue-router','@lucide/vue']) {
  const url = import.meta.resolve(name)
  source = source.replaceAll(`from '${name}'`, `from '${url}'`).replaceAll(`from "${name}"`, `from '${url}'`)
 }
 return source.replace(/^import '.*\.css'$/gm, '')
}
const layoutURL = moduleURL(compile('components/SettingsLayout.vue'))
let code = compile('pages/AdminPage.vue').replace("from '../components/SettingsLayout.vue'", `from '${layoutURL}'`)
code = code.replace("from '../api'", `from '${fixturesURL}'`).replace("from '../adminNavigation'", `from '${navigationURL}'`)
code = code.replace(/import (\w+) from '..\/components\/\w+.vue'/g, (_,name) => `import { ${name} } from '${fixturesURL}'`)
const {default: AdminPage} = await import(moduleURL(code))
after(() => dom.window.close())
function router() {
 const instance=createRouter({history:createMemoryHistory('/app/'),routes:[{path:'/:page?',component:AdminPage}]})
 instance.beforeEach(redirectLegacyAdminSettings)
 return instance
}
async function mount(isAdmin, path) {
 fixtures.ui.user.admin=isAdmin; fixtures.mounted.length=0; fixtures.unmounted.length=0
 const routing=router(); await routing.push(path); await routing.isReady()
 const container=document.createElement('div');document.body.append(container)
 const app=createApp(AdminPage).use(routing).component('UiSelect', {}); app.mount(container); await nextTick()
 return {routing,container, async navigate(path){await routing.push(path); await nextTick()}, destroy(){app.unmount();container.remove()}}
}

test('saved system configuration links redirect while personal anchors and query parameters survive',async()=>{
 const routing=router()
 for (const hash of ['#billing','#assistant-config','#web-tools','#speech-settings','#embedding-settings','#storage-config']) {
  await routing.push({path:'/settings',hash,query:{source:'saved-link'}})
  assert.equal(routing.currentRoute.value.path,'/admin')
  assert.equal(routing.currentRoute.value.hash,hash)
  assert.equal(routing.currentRoute.value.query.source,'saved-link')
 }
 for (const hash of ['','#appearance','#profile','#unknown']) {
  await routing.push({path:'/settings',hash})
  assert.equal(routing.currentRoute.value.path,'/settings'); assert.equal(routing.currentRoute.value.hash,hash)
 }
 await routing.push('/assistant#assistant-config');assert.equal(routing.currentRoute.value.path,'/assistant')
})

test('direct admin links select their section, with membership as the stable default',()=>{
 assert.equal(activeAdminSection(''),'members'); assert.equal(activeAdminSection('#unknown'),'members')
 for (const id of ['members','billing','assistant-config','web-tools','speech-settings','embedding-settings','storage-config']) assert.equal(activeAdminSection('#'+id),id)
})

test('admin navigation mounts only the selected settings and disposes the previous section',async()=>{
 const view=await mount(true,'/admin#assistant-config')
 try {
  assert.deepEqual(fixtures.mounted,['assistant'])
  assert.equal(view.container.querySelector('[aria-current=page]').getAttribute('href'),'/app/admin#assistant-config')
  await view.navigate('/admin#embedding-settings');assert.deepEqual(fixtures.unmounted,['assistant'])
  await view.navigate('/admin#storage-config')
  assert.deepEqual([...view.container.querySelectorAll('[data-panel]')].map(x=>x.dataset.panel),['storage','status'])
  await view.navigate('/admin');assert.deepEqual(fixtures.mounted,['assistant','embedding','storage','status','members'])
  assert.deepEqual(fixtures.unmounted,['assistant','embedding','storage','status'])
 } finally {view.destroy()}
})

test('ordinary users cannot mount admin panels through direct or legacy links, including after role loss',async()=>{
 const view=await mount(false,'/settings#assistant-config')
 try {
  for (const path of ['/admin','/admin#embedding-settings','/settings#storage-config']) {
   await view.navigate(path)
   assert.match(view.container.textContent,/仅管理员可访问/)
   assert.equal(view.container.querySelector('a').getAttribute('href'),'/app/settings')
   assert.deepEqual(fixtures.mounted,[])
  }
  fixtures.ui.user.admin=true;await nextTick();assert.deepEqual(fixtures.mounted,['storage','status'])
  fixtures.ui.user.admin=false;await nextTick();assert.equal(view.container.querySelector('[data-panel]'),null)
  assert.deepEqual(fixtures.unmounted,['storage','status'])
 } finally {view.destroy()}
})
