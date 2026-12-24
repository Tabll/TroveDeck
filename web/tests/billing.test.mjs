import { moduleURL } from './module-url.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'


const dom = new JSDOM('<body></body>',{url:'https://example.test/app/recover#reset:'+ 'a'.repeat(43)})
for(const key of ['window','document','Element','HTMLElement','SVGElement','location','history']) globalThis[key]=dom.window[key]
const {createApp,nextTick}=await import('vue')
const { sandboxDestination } = await import('../src/billing.ts')

test('billing redirects accept only sandbox providers and Apple account management',()=>{
 for(const value of ['https://sandbox.pay.paddle.io/checkout/hsc_demo?transaction_id=txn_demo','https://sandbox-customer-portal.paddle.com/demo','https://apps.apple.com/account/subscriptions']) assert.ok(sandboxDestination(value))
 for(const value of ['https://pay.paddle.io/checkout/demo','https://sandbox.pay.paddle.io.evil.example','javascript:alert(1)','https://user:pass@sandbox.pay.paddle.io','https://sandbox.pay.paddle.io:8443/','//sandbox.pay.paddle.io']) assert.equal(sandboxDestination(value),undefined)
})

const fixturesURL=moduleURL(`export const calls=[];export const ui={user:{id:'owner'}};export async function api(path,options){calls.push({path,payload:JSON.parse(options.body)});return {ok:true,message:'已排队'}}`)
const fixtures=await import(fixturesURL)
const switchSource = readFileSync(new URL('../src/components/LanguageSwitch.vue',import.meta.url),'utf8')
let switchCode = stripTypeScriptTypes(compileScript(parse(switchSource).descriptor,{id:'language-switch',inlineTemplate:true}).content)
for (const name of ['vue','@lucide/vue']) switchCode=switchCode.replaceAll(`from '${name}'`,`from '${import.meta.resolve(name)}'`).replaceAll(`from "${name}"`,`from '${import.meta.resolve(name)}'`)
const {descriptor}=parse(readFileSync(new URL('../src/pages/RecoveryPage.vue',import.meta.url),'utf8'))
let code=stripTypeScriptTypes(compileScript(descriptor,{id:'recovery-test',inlineTemplate:true}).content)
for(const name of ['vue','@lucide/vue'])code=code.replaceAll(`from '${name}'`,`from '${import.meta.resolve(name)}'`).replaceAll(`from "${name}"`,`from '${import.meta.resolve(name)}'`)
code=code.replace("from '../components/LanguageSwitch.vue'",`from '${moduleURL(switchCode)}'`)
code=code.replace("from '../api'",`from '${fixturesURL}'`)
const {default:RecoveryPage}=await import(moduleURL(code))
const Input={props:['modelValue'],emits:['update:modelValue'],template:'<input :value="modelValue" @input="$emit(\'update:modelValue\',$event.target.value)"/>'}
const Field={template:'<label><slot name="label"/><slot/></label>'}
after(()=>dom.window.close())

test('recovery consumes the fragment once, validates confirmation, and removes session after reset',async()=>{
 const container=document.createElement('div');document.body.append(container)
 const app=createApp(RecoveryPage).component('UiInput',Input).component('UiField',Field).component('UiButton',{template:'<button><slot/></button>'}).component('RouterLink',{template:'<a><slot/></a>'})
 app.mount(container);await nextTick()
 try {
  assert.equal(location.hash,'');assert.match(container.textContent,/设置新密码/)
  const [password,confirm]=container.querySelectorAll('input')
  const enter=(node,value)=>{node.value=value;node.dispatchEvent(new dom.window.Event('input',{bubbles:true}))}
  enter(password,'new-synthetic-password');enter(confirm,'different-password');await nextTick()
  container.querySelector('form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await nextTick()
  assert.equal(fixtures.calls.length,0);assert.match(container.textContent,/两次密码/)
  enter(confirm,'new-synthetic-password');await nextTick()
  container.querySelector('form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await nextTick();await nextTick()
  assert.equal(fixtures.calls[0].path,'auth/recovery/consume');assert.equal(fixtures.calls[0].payload.token,'a'.repeat(43))
  assert.equal(fixtures.ui.user,null);assert.equal(container.querySelector('input'),null);assert.match(container.textContent,/原会话与客户端授权已失效/)
 } finally {app.unmount();container.remove()}
})
