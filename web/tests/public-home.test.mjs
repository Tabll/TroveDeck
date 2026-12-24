import { moduleURL } from './module-url.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'
import { cyclePose, cycleDuration, spring } from '../src/publicHome/motion.ts'

const dom = new JSDOM('<html><head><title>TroveDeck</title></head><body></body></html>', {url:'http://localhost/app/'})
for (const key of ['window','document','Element','HTMLElement','SVGElement','location','history']) globalThis[key] = dom.window[key]
const {createApp, h, nextTick, reactive} = await import('vue')
const {createRouter, createMemoryHistory} = await import('vue-router')
const fixturesURL = moduleURL(`
import {reactive} from '${import.meta.resolve('vue')}'
export const ui = reactive({user:null,error:'',message:''})
export const requests = [], events = [], scenes = [], behavior = {}
export async function api(path, options) { requests.push([path, options]); return behavior.api(path, options) }
export async function membershipMutation(path, body) { requests.push([path, body]); return behavior.register(path, body) }
export async function attempt(fn) { ui.error='';try {return await fn()}catch(e){ui.error=e.message} }
export const bytes = value => String(value), quantity = value => String(value)
export function createVaultScene(mount, stage, fail) {
 if(behavior.sceneFailure)throw new Error('WebGL unavailable')
 const scene={disposed:0,motions:[],selections:[],rotations:[],fail,
 setMotion(...args){this.motions.push(args)},selectModule(id){this.selections.push(id)},
 explore(){},rotate(...args){this.rotations.push(args)},resetView(){},dispose(){this.disposed++}}
 scenes.push(scene); return scene
}
export const ParticleVault = {template:'<div data-vault />'}
`)
const fixtures = await import(fixturesURL)
function compile(path, substitutions={}) {
 const {descriptor} = parse(readFileSync(new URL(path,import.meta.url),'utf8'))
 let code = stripTypeScriptTypes(compileScript(descriptor,{id:path,inlineTemplate:true}).content)
 for (const pkg of ['vue','vue-router','@lucide/vue']) code=code.replaceAll(`from '${pkg}'`,`from '${import.meta.resolve(pkg)}'`).replaceAll(`from "${pkg}"`,`from '${import.meta.resolve(pkg)}'`)
 for (const [from,to] of Object.entries(substitutions)) code=code.replaceAll(from,to)
 return moduleURL(code)
}
const languageURL = compile('../src/components/LanguageSwitch.vue')
const authURL=compile('../src/components/AuthForm.vue',Object.fromEntries(['../api','../membershipApi','../membership'].map(path=>[`from '${path}'`,`from '${fixturesURL}'`])))
const {default:AuthForm} = await import(authURL)
const {default:PublicHome} = await import(compile('../src/pages/PublicHomePage.vue',{
 "from '../api'":`from '${fixturesURL}'`,
 "from '../components/LanguageSwitch.vue'":`from '${languageURL}'`,
 "from '../components/AuthForm.vue'":`from '${authURL}'`,
 "import ParticleVault from '../components/ParticleVault.vue'":`import {ParticleVault} from '${fixturesURL}'`,
 "import '../publicHome/publicHome.css'":'',
}))
const {default:ParticleVault} = await import(compile('../src/components/ParticleVault.vue',{
 "import('../publicHome/particleScene')":`import('${fixturesURL}')`,
}))
let mediaListener
const media = {matches:false,addEventListener(_,fn){mediaListener=fn},removeEventListener(_,fn){if(fn===mediaListener)mediaListener=undefined}}
window.matchMedia=()=>media
const Button={setup(_,{slots,attrs}){return()=>h('button',attrs,slots.default?.())}}
const Field={setup(_,{slots}){return()=>h('label',[slots.label?.(),slots.default?.()])}}
const Input={props:['modelValue'],emits:['update:modelValue'],setup(props,{emit,attrs}){return()=>h('input',{...attrs,value:props.modelValue,onInput:e=>emit('update:modelValue',e.target.value)})}}
const Dialog={setup(_,{slots,attrs}){return()=>h('section',{...attrs,role:'dialog'},slots.default?.())}}
const flush=async()=>{await new Promise(resolve=>setImmediate(resolve));await nextTick()}
async function mount(Component,props={},path='/') {
 const routing=createRouter({history:createMemoryHistory('/app/'),routes:[{path:'/:page?',component:{template:'<div/>'}}]})
 await routing.push(path)
 const container=document.createElement('div');document.body.append(container)
 const state=reactive(props)
 const app=createApp({render:()=>h(Component,state)}).use(routing)
 for(const [name,value] of Object.entries({UiButton:Button,UiField:Field,UiInput:Input,UiDialog:Dialog}))app.component(name,value)
 app.mount(container);await flush()
 return {container,routing,async update(props){Object.assign(state,props);await flush()},async click(text){[...container.querySelectorAll('button')].find(x=>x.textContent.includes(text)).click();await flush()},destroy(){app.unmount();container.remove()}}
}
function reset() {
 fixtures.ui.user=null;fixtures.ui.error='';fixtures.requests.length=0
 fixtures.behavior.api=async path=>path==='auth/registration'?{enabled:true,free_plan:{limits:{token_limit:1000,cycle_days:30,storage_bytes:100}}}:path==='auth/login'?{vault_recovery_pending:false}:{user_id:'synthetic'}
 fixtures.behavior.register=async(_,body)=>({username:body.username})
}
function input(view,placeholder,value){const input=[...view.container.querySelectorAll('input')].find(x=>x.placeholder===placeholder);input.value=value;input.dispatchEvent(new window.Event('input',{bubbles:true}))}
async function submit(view){view.container.querySelector('form').dispatchEvent(new window.Event('submit',{bubbles:true,cancelable:true}));await flush()}
after(()=>dom.window.close())

test('the automatic loop opens, presents all three modules, closes and rejoins without a jump',()=>{
 assert.equal(cyclePose(0,0).open,0);assert.equal(cyclePose(12,1).open,1);assert.equal(cyclePose(22,0).open,0)
 for(let index=0;index<3;index++)assert.ok(cyclePose(9.1+index*2.8,1).focus[index]>.7)
 const end=cyclePose(cycleDuration-1e-6,0),start=cyclePose(cycleDuration+1e-6,0)
 assert.ok(Math.abs(end.scatter-start.scatter)<1e-6)
 assert.equal(cyclePose(23,0,29).open,1);assert.equal(cyclePose(29,0,29).open,0)
 for(let t=0;t<100;t+=.013){const p=cyclePose(t,.5);assert.ok(p.open>=0&&p.open<=1);assert.ok(p.scatter>=0&&p.scatter<=.24)}
})
test('critical damping is frame-rate independent and pause leaves the pose unchanged',()=>{
 function integrate(hz){let result=[0,0];for(let i=0;i<hz*2;i++)result=spring(...result,1,5,1/hz);return result}
 const a=integrate(30),b=integrate(120);assert.ok(Math.abs(a[0]-b[0])<1e-12);assert.ok(Math.abs(a[1]-b[1])<1e-12)
 assert.deepEqual(spring(.4,.2,1,5,0),[.4,.2])
})
test('registration is unavailable until the server explicitly enables it; failure still allows login',async()=>{
 for(const result of ['closed','failed']) {
  reset();fixtures.behavior.api=async()=>{if(result==='failed')throw new Error('offline');return {enabled:false}}
  const view=await mount(AuthForm,{initialMode:'register'})
  try{assert.equal(view.container.querySelectorAll('input').length,2);assert.match(view.container.textContent,/登录/);assert.match(view.container.textContent,result==='closed'?/暂未开放/:/暂时无法获取/);assert.ok(!view.container.textContent.includes('创建账户'))}
  finally{view.destroy()}
 }
})
test('registration checks confirmation, creates once, signs in and preserves the recovery handoff',async()=>{
 reset();fixtures.behavior.api=async path=>path==='auth/registration'?{enabled:true,free_plan:{limits:{}}}:path==='auth/login'?{vault_recovery_pending:true}:{user_id:'synthetic'}
 const view=await mount(AuthForm,{initialMode:'register'},'/knowledge?document=synthetic')
 try{
  input(view,'3–40 位字母、数字、点、横线或下划线','synthetic-new-user');input(view,'输入密码','synthetic-password');input(view,'再次输入密码','different');await submit(view)
  assert.match(fixtures.ui.error,/不一致/);assert.equal(fixtures.requests.filter(x=>x[0]==='auth/register').length,0)
  input(view,'再次输入密码','synthetic-password');await submit(view)
  assert.equal(fixtures.requests.filter(x=>x[0]==='auth/register').length,1);assert.equal(view.routing.currentRoute.value.path,'/secrets');assert.equal(fixtures.ui.user.user_id,'synthetic')
 }finally{view.destroy()}
})
test('login retains a saved business URL and reports an invalid login without navigating',async()=>{
 reset();const view=await mount(AuthForm,{},'/knowledge?document=synthetic#details')
 try{
  fixtures.behavior.api=async path=>{if(path==='auth/login')throw new Error('登录信息不正确');return {}}
  input(view,'输入用户名','assistant-preview');input(view,'输入密码','incorrect-synthetic');await submit(view)
  assert.match(view.container.textContent,/登录信息不正确/);assert.equal(view.routing.currentRoute.value.fullPath,'/knowledge?document=synthetic#details')
  fixtures.behavior.api=async path=>path==='auth/login'?{}:{user_id:'synthetic'};await submit(view)
  assert.equal(view.routing.currentRoute.value.fullPath,'/knowledge?document=synthetic#details');assert.equal(fixtures.ui.user.user_id,'synthetic')
 }finally{view.destroy()}
})
test('in-flight login prevents duplicate submissions and releases the busy state after error',async()=>{
 reset();const busy=[];const view=await mount(AuthForm,{onBusy:value=>busy.push(value)})
 try{
  let reject;fixtures.behavior.api=()=>new Promise((_,fail)=>{reject=fail})
  await submit(view);await submit(view);assert.equal(fixtures.requests.filter(x=>x[0]==='auth/login').length,1);assert.ok(view.container.querySelector('button').disabled)
  reject(new Error('offline'));await flush();assert.deepEqual(busy,[true,false]);assert.ok(!view.container.querySelector('button').disabled)
 }finally{view.destroy()}
})
test('root shows the homepage, entry opens registration, a saved link opens login and cancel returns home',async()=>{
 reset();const view=await mount(PublicHome)
 try{
  assert.equal(document.title,'TroveDeck · 你的私密空间')
  assert.equal(view.container.querySelector('[aria-label="TroveDeck 首页"]').textContent.trim(),'TroveDeck')
  assert.equal(view.container.querySelector('[role=dialog]'),null);await view.click('开始使用');assert.match(view.container.querySelector('[role=dialog]').textContent,/创建你的工作台/)
  assert.equal(view.container.querySelector('.public-dialog-top span').textContent,'TroveDeck')
  view.container.querySelector('[aria-label="关闭对话框"]').click();await flush();assert.equal(view.container.querySelector('[role=dialog]'),null)
  await view.routing.push('/assistant?conversation=synthetic');await flush();assert.match(view.container.querySelector('[role=dialog]').textContent,/登录个人工作台/)
  view.container.querySelector('[aria-label="关闭对话框"]').click();await flush();assert.equal(view.routing.currentRoute.value.fullPath,'/')
  await view.routing.push('/knowledge');await flush();assert.ok(view.container.querySelector('[role=dialog]'))
  await view.routing.replace('/');await flush();assert.equal(view.container.querySelector('[role=dialog]'),null)
 }finally{view.destroy()}
})
test('scene wrapper respects reduced motion, pause, modal suspension, keyboard controls and disposal',async()=>{
 media.matches=true;fixtures.scenes.length=0
 const view=await mount(ParticleVault,{selected:null})
 try{
  const scene=fixtures.scenes.at(-1);assert.deepEqual(scene.motions.at(-1),[false,true]);assert.equal(view.container.querySelector('[aria-label="暂停自动展演"]'),null)
  media.matches=false;mediaListener();await flush();assert.deepEqual(scene.motions.at(-1),[true,false])
  await view.update({suspended:true});assert.deepEqual(scene.motions.at(-1),[false,false]);await view.update({suspended:false});assert.deepEqual(scene.motions.at(-1),[true,false])
  view.container.querySelector('[aria-label="暂停自动展演"]').click();await flush();assert.deepEqual(scene.motions.at(-1),[false,false])
  view.container.querySelector('.public-scene').dispatchEvent(new window.KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,cancelable:true}));assert.deepEqual(scene.rotations.at(-1),[-1,0])
  scene.fail();await flush();assert.equal(scene.disposed,1);assert.match(view.container.textContent,/仍可登录/)
  await view.click('重试场景');assert.equal(fixtures.scenes.length,2)
 }finally{const scene=fixtures.scenes.at(-1);view.destroy();assert.equal(scene.disposed,1);assert.equal(mediaListener,undefined)}
})
test('leaving before the lazy scene import resolves does not create a renderer',async()=>{
 const before=fixtures.scenes.length
 const container=document.createElement('div');document.body.append(container)
 const app=createApp(ParticleVault,{selected:null});app.component('UiButton',Button);app.mount(container);app.unmount();container.remove();await flush()
 assert.equal(fixtures.scenes.length,before)
})

test('renderer initialization failure shows a recoverable fallback without blocking the page',async()=>{
 fixtures.behavior.sceneFailure=true
 const view=await mount(ParticleVault,{selected:null})
 try{assert.match(view.container.textContent,/此设备暂时无法/);assert.ok(view.container.querySelector('[aria-label="向左旋转"]').disabled);fixtures.behavior.sceneFailure=false;await view.click('重试场景');assert.ok(!view.container.querySelector('[aria-label="向左旋转"]').disabled)}
 finally{fixtures.behavior.sceneFailure=false;view.destroy()}
})

test('changing the login language preserves the deep link and both inputs without making a request', async () => {
  reset()
  const { installLanguage, selectLanguage } = await import('../src/webLanguage.ts')
  const stop = await installLanguage()
  const path = '/knowledge?document=synthetic#details'
  const view = await mount(PublicHome, {}, path)
  try {
    const form = view.container.querySelector('.login-card form')
    const toggle = view.container.querySelector('[role=dialog] .language-toggle')
    const requests = fixtures.requests.length
    input(view, '输入用户名', '登录 {0}')
    input(view, '输入密码', 'synthetic {1}')
    toggle.click()
    await import('../src/locales/english.ts')
    await flush()
    assert.equal(document.documentElement.lang, 'en')
    assert.equal(document.title, 'TroveDeck · Your private space')
    assert.equal(toggle.getAttribute('lang'), 'zh-CN')
    assert.match(view.container.querySelector('.login-card').textContent, /Sign in to your workspace/)
    assert.equal(form, view.container.querySelector('.login-card form'))
    assert.equal(form.querySelector('[autocomplete=username]').value, '登录 {0}')
    assert.equal(form.querySelector('[autocomplete=current-password]').value, 'synthetic {1}')
    assert.equal(view.routing.currentRoute.value.fullPath, path)
    assert.equal(fixtures.requests.length, requests)
    toggle.click()
    await flush()
    assert.equal(document.documentElement.lang, 'zh-CN')
    assert.equal(form.querySelector('[autocomplete=username]').value, '登录 {0}')
    assert.equal(fixtures.requests.length, requests)
  } finally {
    view.destroy()
    selectLanguage('zh-CN')
    stop()
    window.localStorage.clear()
  }
})
