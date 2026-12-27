import { moduleURL as url } from './module-url.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom=new JSDOM('<body></body>',{url:'http://localhost/app/assistant'})
for(const key of ['window','document','Element','HTMLElement','SVGElement','location','DOMParser'])globalThis[key]=dom.window[key]
const {createApp,h,nextTick,reactive}=await import('vue')
const fixtureURL=url(`
export const state={decisions:[],item:null,fail:false};
export async function api(path){if(path.includes('/artifacts?'))return {items:[state.item],has_more:false};return structuredClone(state.item)}
export async function query(name){return {items:[{id:name==='kb_list_libraries'?'library':'list',name:'合成目标'}]}}
export async function assistantMutation(path,data){state.decisions.push({path,data});if(state.fail)throw Error('结果未确认，请重试');state.item={...state.item,state:'adopted',payload:{},receipt:{todo_ids:['new-todo']},version:2};return state.item}
export const dateText=value=>value;
`)
const fixture=await import(fixtureURL)
const helpers=new URL('../src/assistantResults.ts',import.meta.url).href
const inertChild=url(`export default {props:['text','diff'],template:'<div>安全预览</div>'}`)
const {descriptor}=parse(readFileSync(new URL('../src/components/AssistantArtifactPanel.vue',import.meta.url),'utf8'))
let code=stripTypeScriptTypes(compileScript(descriptor,{id:'artifact-panel',inlineTemplate:true}).content)
for(const dep of ['vue','@lucide/vue'])code=code.replaceAll(`from '${dep}'`,`from '${import.meta.resolve(dep)}'`).replaceAll(`from "${dep}"`,`from '${import.meta.resolve(dep)}'`)
code=code.replace("from '../api'",`from '${fixtureURL}'`).replace("from '../assistantResults'",`from '${helpers}'`).replace("from '../richArticle'",`from '${new URL('../src/richArticle.ts',import.meta.url).href}'`)
code=code.replace("from './AssistantMarkdown.vue'",`from '${inertChild}'`).replace("from './AssistantChangePreview.vue'",`from '${inertChild}'`)
code=code.replace("from './ParagraphReview.vue'",`from '${inertChild}'`)
const {default:Panel}=await import(url(code))
const pass=tag=>({setup(_,ctx){return()=>h(tag,ctx.attrs,ctx.slots.default?.())}})
const checkbox={props:['modelValue','disabled'],emits:['update:modelValue'],setup(p,{emit,slots}){return()=>h('label',[h('input',{type:'checkbox',checked:p.modelValue,disabled:p.disabled,onChange:e=>emit('update:modelValue',e.target.checked)}),slots.default?.()])}}
const select={props:['modelValue','options','disabled'],emits:['update:modelValue','change'],setup(p,{emit}){return()=>h('select',{value:p.modelValue,disabled:p.disabled,onChange:e=>{emit('update:modelValue',e.target.value);emit('change')}},p.options.map(o=>h('option',{value:o.value},o.label)))}}
async function flush(){for(let i=0;i<14;i++)await nextTick()}
async function mount(){const root=document.createElement('div');document.body.append(root);const app=createApp(Panel,{conversationId:'conv',revision:0,initialId:'artifact'});app.component('UiButton',pass('button')).component('UiField',pass('label')).component('UiCheckbox',checkbox).component('UiSelect',select);app.mount(root);await flush();return {root,close(){app.unmount();root.remove()}}}
const button=(root,text)=>[...root.querySelectorAll('button')].find(b=>b.textContent.includes(text))
function seed(){fixture.state.decisions=[];fixture.state.fail=false;fixture.state.item={id:'artifact',kind:'todos',title:'合成建议',state:'proposed',version:1,fingerprint:'f'.repeat(64),created_at:'2026-11-15T01:00:00Z',expires_at:'2099-01-01T00:00:00Z',sources:[],payload:{items:[{title:'第一项',description:'核对来源',priority:2},{title:'不创建',description:'未勾选',priority:1}]}}}
after(()=>dom.window.close())

test('todo proposals stay inert until exact selected rows and destination are explicitly confirmed',async()=>{
 seed();const view=await mount()
 try{assert.equal(fixture.state.decisions.length,0);const boxes=view.root.querySelectorAll('input');boxes[1].checked=false;boxes[1].dispatchEvent(new window.Event('change',{bubbles:true}));await flush();button(view.root,'创建所选待办').click();await flush();assert.equal(fixture.state.decisions.length,0);assert.match(view.root.textContent,/确认将 1 项/);button(view.root,'确认创建').click();await flush();assert.equal(fixture.state.decisions.length,1);const data=fixture.state.decisions[0].data;assert.deepEqual(data.selected,[0]);assert.equal(data.list_id,'list');assert.equal(data.fingerprint,'f'.repeat(64));assert.equal(data.confirmed,true);assert.match(view.root.textContent,/已按你确认的选择/)}finally{view.close()}
})

test('a missing response preserves the proposal and reviewed selection for an explicit retry',async()=>{
 seed();fixture.state.fail=true;const view=await mount()
 try{button(view.root,'创建所选待办').click();await flush();button(view.root,'确认创建').click();await flush();assert.match(view.root.textContent,/结果未确认/);assert.ok(button(view.root,'创建所选待办'));assert.deepEqual(fixture.state.decisions[0].data.selected,[0,1]);assert.equal(view.root.querySelectorAll('input:checked').length,2)}finally{view.close()}
})

test('revoked sources disable saving but still allow rejecting an inert proposal',async()=>{
 seed();fixture.state.item.source_unavailable=true;const view=await mount()
 try{assert.equal(button(view.root,'创建所选待办').disabled,true);button(view.root,'拒绝提案').click();await flush();assert.equal(fixture.state.decisions[0].data.operation,'reject');assert.equal(fixture.state.decisions[0].data.confirmed,false);assert.equal('list_id' in fixture.state.decisions[0].data,false)}finally{view.close()}
})

test('opening a source picker copies reactive scope safely and cancel leaves the selected scope intact',async()=>{
 const {descriptor}=parse(readFileSync(new URL('../src/components/AssistantSourceScope.vue',import.meta.url),'utf8'))
 let code=stripTypeScriptTypes(compileScript(descriptor,{id:'source-picker',inlineTemplate:true}).content)
 for(const dep of ['vue','@lucide/vue'])code=code.replaceAll(`from '${dep}'`,`from '${import.meta.resolve(dep)}'`).replaceAll(`from "${dep}"`,`from '${import.meta.resolve(dep)}'`)
 code=code.replace("from '../api'",`from '${fixtureURL}'`).replace("from '../assistantResults'",`from '${helpers}'`)
 const {default:Picker}=await import(url(code)),scope=reactive({mode:'libraries',library_ids:['library'],document_ids:[]})
 const root=document.createElement('form');document.body.append(root);let updates=0,submits=0
 root.addEventListener('submit',e=>{e.preventDefault();submits++})
 const app=createApp(Picker,{modelValue:scope,'onUpdate:modelValue':()=>{updates++}})
 app.component('UiButton',pass('button')).component('UiDialog',pass('section')).component('UiCheckbox',checkbox).component('UiSelect',select).component('UiInput',pass('input'));app.mount(root)
 try {
   root.querySelector('button').click()
   await flush()
   const panel = document.body.querySelector('.assistant-source-dialog')
   assert.ok(panel && !root.contains(panel), 'the modal stays outside the composer form')
   assert.match(panel.textContent,/本轮资料范围/)
   assert.match(panel.textContent,/仅阅读文档不会/)
   button(panel,'取消').click()
   await flush()
   assert.equal(document.querySelector('.assistant-source-dialog'), null)
   assert.equal(submits,0)
   assert.equal(updates,0)
   assert.deepEqual([...scope.library_ids],['library'])
 } finally {app.unmount();root.remove()}
})
