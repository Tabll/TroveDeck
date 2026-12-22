import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom=new JSDOM('<body></body>',{url:'http://localhost/app/admin'})
for(const key of ['window','document','Element','HTMLElement','SVGElement','location'])globalThis[key]=dom.window[key]
const {createApp,h,nextTick}=await import('vue')
const url=code=>'data:text/javascript;base64,'+Buffer.from(code).toString('base64')
const helpers=url(stripTypeScriptTypes(readFileSync(new URL('../src/assistant.ts',import.meta.url),'utf8')))
const fixtureURL=url(`
export const calls=[];
export const fixture={active:null,items:[]};
export async function api(path,options={}){calls.push({path,options});if(path.endsWith('/capabilities'))return {items:fixture.items,active_run:fixture.active};if(path.startsWith('assistant/runs/'))return {id:'active-probe',state:'completed'};throw Error('Unexpected call '+path)}
export async function assistantMutation(){throw Error('Unexpected paid test start')}
export async function attempt(fn){await fn()}
export const dateText=value=>value;
`)
const fixture=await import(fixtureURL)
function compile(name){
 const {descriptor}=parse(readFileSync(new URL('../src/components/'+name+'.vue',import.meta.url),'utf8'))
 let code=stripTypeScriptTypes(compileScript(descriptor,{id:name,inlineTemplate:true}).content)
 for(const dependency of ['vue','@lucide/vue'])code=code.replaceAll(`from '${dependency}'`,`from '${import.meta.resolve(dependency)}'`).replaceAll(`from "${dependency}"`,`from '${import.meta.resolve(dependency)}'`)
 code=code.replace("from '../api'",`from '${fixtureURL}'`).replace("from '../assistant'",`from '${helpers}'`)
 return import(url(code))
}
const {default:Capabilities}=await compile('AssistantCapabilities')
const passthrough=tag=>({inheritAttrs:false,setup(_, {slots,attrs}){return()=>h(tag,attrs,slots.default?.())}})
async function mount(){
 const root=document.createElement('div');document.body.append(root)
 const app=createApp(Capabilities,{model:{id:'model',name:'Synthetic',version:2,supports_images:true,reasoning_options:['default','low']}})
 app.component('UiDialog',passthrough('section')).component('UiButton',passthrough('button')).component('UiField',passthrough('label')).component('UiCheckbox',passthrough('span')).component('UiSelect',passthrough('span'))
 app.mount(root);for(let i=0;i<8;i++)await nextTick()
 return {root,close(){app.unmount();root.remove()}}
}
after(()=>dom.window.close())

test('capability results distinguish stale configuration, unsupported summary and missing usage without auto-testing',async()=>{
 fixture.calls.length=0;fixture.fixture.active=null
 fixture.fixture.items=[{id:'old',state:'completed',connection_version:1,current:false,created_at:'2026-11-08 12:00:00',report:{checks:{reasoning:{state:'unverified',reason:'summary_not_exposed',calls:[{usage_id:'usage',stream_events:2,usage_complete:false,missing_usage_fields:['input_tokens']}]}}}}]
 const view=await mount()
 try{const text=view.root.textContent;assert.match(text,/旧配置/);assert.match(text,/未证实/);assert.match(text,/不代表模型未思考/);assert.match(text,/用量不完整/);assert.match(text,/input_tokens/);assert.equal(fixture.calls.length,1);assert.ok(fixture.calls[0].path.endsWith('/capabilities'))}finally{view.close()}
})

test('reopening the test panel resumes observing the existing owned run without starting another billed suite',async()=>{
 fixture.calls.length=0;fixture.fixture.items=[];fixture.fixture.active={id:'active-probe',state:'running'}
 const view=await mount()
 try{for(let i=0;i<12;i++)await nextTick();assert.ok(fixture.calls.some(c=>c.path==='assistant/runs/active-probe'));assert.ok(fixture.calls.every(c=>!c.options.method));assert.match(view.root.textContent,/已完成/)}finally{view.close();fixture.fixture.active=null}
})

test('capability SSE progress replaces the report and duplicate events never apply twice',async()=>{
 const {applyAssistantEvent}=await import(helpers)
 const run={event_seq:0,blocks:[],capability_report:{}}
 const event={seq:1,kind:'capability',payload:{checks:{text:{state:'passed'}}}}
 assert.equal(applyAssistantEvent(run,event,[]),true)
 assert.equal(applyAssistantEvent(run,event,[]),false)
 assert.equal(run.capability_report.checks.text.state,'passed')
})
