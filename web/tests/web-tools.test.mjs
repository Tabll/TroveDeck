import { moduleURL as url } from './module-url.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom=new JSDOM('<body></body>',{url:'http://localhost/app/admin#web-tools'})
for(const key of ['window','document','Element','HTMLElement','SVGElement','location'])globalThis[key]=dom.window[key]
const {createApp,h,nextTick}=await import('vue')
const fixtureURL=url(`
export const state={calls:[],source:null,connection:{id:'web',kind:'web',name:'联网服务',endpoint:'https://web.example',enabled:false,version:3,key_configured:true,config:{daily_search_limit:5,daily_fetch_limit:2,web_max_calls_per_run:4,search_enabled:true,fetch_enabled:true,allow_private:false}}};
export async function api(path){state.calls.push({path});return path.startsWith('assistant/sources/')?state.source:{items:[state.connection]}}
export async function assistantMutation(path,data,method){state.calls.push({path,data,method});return state.connection}
export async function membershipMutation(path,data){state.calls.push({path,data});return {state:'unknown',charged_count:0,http_status:null}}
export async function attempt(fn){await fn()}
export const dateText=value=>value;
`)
const fixture=await import(fixtureURL)
const child=url(`export default {render(){return null}}`)
async function compile(name){
 const {descriptor}=parse(readFileSync(new URL('../src/components/'+name+'.vue',import.meta.url),'utf8'))
 let code=stripTypeScriptTypes(compileScript(descriptor,{id:name,inlineTemplate:true}).content)
 for(const dep of ['vue','@lucide/vue'])code=code.replaceAll(`from '${dep}'`,`from '${import.meta.resolve(dep)}'`).replaceAll(`from "${dep}"`,`from '${import.meta.resolve(dep)}'`)
 for(const dep of ['api','membershipApi'])code=code.replace(`from '../${dep}'`,`from '${fixtureURL}'`)
 for(const dep of ['readState','assistantResults','documentSearch'])code=code.replace(`from '../${dep}'`,`from '${new URL('../src/'+dep+'.ts',import.meta.url).href}'`)
 code=code.replace("from './WebUsageList.vue'",`from '${child}'`)
 return (await import(url(code))).default
}
const Settings=await compile('WebToolsSettings'),Source=await compile('AssistantSourcePanel')
const pass=tag=>({inheritAttrs:false,setup(_, {slots,attrs}){return()=>h(tag,attrs,[slots.label?.(),slots.default?.()])}})
const input={props:['modelValue'],emits:['update:modelValue'],setup(p,{emit,attrs}){return()=>h('input',{...attrs,value:p.modelValue,onInput:e=>emit('update:modelValue',e.target.value)})}}
const checkbox={props:['modelValue'],emits:['update:modelValue'],setup(p,{emit,slots}){return()=>h('label',[h('input',{type:'checkbox',checked:p.modelValue,onChange:e=>emit('update:modelValue',e.target.checked)}),slots.default?.()])}}
async function flush(){for(let i=0;i<10;i++)await nextTick()}
async function mount(component,props={}){const root=document.createElement('div');document.body.append(root);const app=createApp(component,props);for(const [name,tag] of [['UiButton','button'],['UiDialog','section'],['UiField','label'],['UiLoadState','div'],['RouterLink','a']])app.component(name,pass(tag));app.component('UiInput',input).component('UiCheckbox',checkbox);app.mount(root);await flush();return{root,close(){app.unmount();root.remove()}}}
const button=(root,label)=>[...root.querySelectorAll('button')].find(el=>el.textContent.trim()===label)
after(()=>dom.window.close())

test('an assistant document excerpt opens the exact historical chunk without leaking user text',async()=>{
  fixture.state.source={document_id:'doc',revision:'revision',chunk_id:'chunk',title:'私人标题',freshness:'stale',
    location:{heading_path:['售后'],table:1,row:4},context:[{selected:true,text:'原文'}]}
  const view=await mount(Source,{sourceId:'document-source'})
  try{
    assert.match(view.root.textContent,/原件已有新版/)
    assert.match(view.root.textContent,/售后 · 表 1 · 第 4 行/)
    assert.equal(view.root.querySelector('a').getAttribute('href'),'/app/knowledge?id=doc&revision=revision&chunk=chunk')
  }finally{view.close()}
})

test('opening configuration never incurs a paid request and testing requires explicit confirmation',async()=>{
 fixture.state.calls=[];const view=await mount(Settings)
 try{assert.equal(fixture.state.calls.length,1);assert.ok(fixture.state.calls[0].path.includes('admin=true'));button(view.root,'测试搜索').click();await flush();assert.match(view.root.textContent,/付费调用/);assert.equal(fixture.state.calls.length,1);button(view.root,'取消').click();await flush();assert.equal(fixture.state.calls.length,1);button(view.root,'测试抓取').click();await flush();button(view.root,'确认测试').click();await flush();const call=fixture.state.calls.find(c=>c.path==='admin/web-tools/test');assert.deepEqual(call.data,{connection_id:'web',expected_version:3,operation:'fetch'});assert.match(view.root.textContent,/结果未知/);assert.match(view.root.textContent,/预占 1/)}finally{view.close()}
})

test('saving existing limits preserves the encrypted key unless replacement is selected',async()=>{
 fixture.state.calls=[];const view=await mount(Settings)
 try{assert.equal(view.root.querySelector('input[type=password]'),null);view.root.querySelector('form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await flush();const call=fixture.state.calls.find(c=>c.method==='PUT');assert.equal(call.path,'connections/web');assert.equal(call.data.kind,'web');assert.equal(call.data.protocol,'deepseek_tools');assert.equal(call.data.expected_version,3);assert.equal(call.data.daily_fetch_limit,2);assert.equal(Object.hasOwn(call.data,'api_key'),false)}finally{view.close()}
})

test('web citations display captured evidence and an external link without masquerading as a document version',async()=>{
 fixture.state.source={kind:'web',title:'网页来源',url:'https://example.com/article',web_kind:'search',truncated:true,recorded_at:'2026-11-15 12:30:00',content_hash:'hash',location:{section:'搜索摘要'},context:[{selected:true,text:'<script>unsafe()</script>',location:{section:'搜索摘要'}}]}
 const view=await mount(Source,{sourceId:'source'})
 try{assert.match(view.root.textContent,/不是网页全文/);assert.match(view.root.textContent,/已截断/);assert.match(view.root.textContent,/2026-11-15 12:30:00/);assert.equal(view.root.querySelector('script'),null);const link=view.root.querySelector('a');assert.equal(link.href,'https://example.com/article');assert.equal(link.rel,'noopener noreferrer');assert.equal(link.getAttribute('referrerpolicy'),'no-referrer');assert.equal(view.root.querySelector('a[href*="/app/knowledge"]'),null)}finally{view.close()}
})
