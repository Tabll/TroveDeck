import { moduleURL as url } from './module-url.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom=new JSDOM('<body></body>',{url:'http://localhost/app/knowledge'})
for(const key of ['window','document','Element','HTMLElement','SVGElement','DOMParser'])globalThis[key]=dom.window[key]
const {createApp,h,nextTick}=await import('vue')
const vue=import.meta.resolve('vue')
const fixtures=url(`
import {reactive} from '${vue}';
export const ui=reactive({user:{user_id:'owner'},message:''});
export const requests=[]; export const cache=new Map();
export const api=async(path,options)=>new Promise(resolve=>requests.push({path,options,resolve}));
export const query=async()=>({items:[]});
export const command=async()=>{throw Error('Publishing is outside this test')};
export const dateText=value=>value;
export const allowDraftCache=()=>{};
export const cacheDraft=async row=>cache.set(row.key,structuredClone(row));
export const localDrafts=async()=>[...cache.values()];
export const removeLocalDraft=async key=>cache.delete(key);
export const removeUnchangedDraft=async row=>cache.delete(row.key);
export const registerDraftEditor=()=>()=>{};
export const onBeforeRouteLeave=()=>{};
export const ARTICLE_MAX_BYTES=20*1024*1024;
export const sanitizeArticle=value=>value;
export const documentTemplates=[];
export default {render(){return null}};
`)
const fixture=await import(fixtures)
const session=url(stripTypeScriptTypes(readFileSync(new URL('../src/articleDrafts.ts',import.meta.url),'utf8')))
const {descriptor}=parse(readFileSync(new URL('../src/components/ArticleComposer.vue',import.meta.url),'utf8'))
let code=stripTypeScriptTypes(compileScript(descriptor,{id:'ArticleComposer',inlineTemplate:true}).content)
for(const dependency of ['vue','@lucide/vue'])code=code.replaceAll(`from '${dependency}'`,`from '${import.meta.resolve(dependency)}'`).replaceAll(`from "${dependency}"`,`from '${import.meta.resolve(dependency)}'`)
code=code.replace("from '../articleDrafts'",`from '${session}'`)
for(const dependency of ['vue-router','../api','../articleDraftCache','../richArticle','../documentWorkspace','./RichArticleEditor.vue','./ui/UiDialog.vue'])code=code.replace(`from '${dependency}'`,`from '${fixtures}'`)
code=code.replace("from './DocumentLinkPicker.vue'",`from '${fixtures}'`).replace("from '../documentBlocks'",`from '${new URL('../src/documentBlocks.ts',import.meta.url).href}'`)
const {default:Composer}=await import(url(code))
const passthrough=tag=>({inheritAttrs:false,setup(_, {slots,attrs}){return()=>h(tag,attrs,slots.default?.())}})
const input={props:['modelValue'],emits:['update:modelValue'],setup(props,{attrs,emit}){return()=>h('input',{...attrs,value:props.modelValue,onInput:event=>emit('update:modelValue',event.target.value)})}}
async function settle(){for(let i=0;i<8;i++)await nextTick()}
after(()=>dom.window.close())

test('composer visibly advances from local saving to server acknowledgment without remounting',async()=>{
 const root=document.createElement('div');document.body.append(root)
 const app=createApp(Composer,{open:true,embedded:true,libraries:[{id:'library',name:'Library'}],initialLibrary:'library'})
 for(const [name,tag] of [['UiField','label'],['UiButton','button'],['UiSelect','span'],['UiCheckbox','span']])app.component(name,passthrough(tag))
 app.component('UiInput',input);app.mount(root)
 try{
  await settle();const title=root.querySelector('input[maxlength="300"]');assert.ok(title)
  title.value='Unfinished title';title.dispatchEvent(new dom.window.Event('input',{bubbles:true}));await settle()
  await new Promise(resolve=>setTimeout(resolve,300));await settle()
  assert.match(root.querySelector('[role="status"]').textContent,/此浏览器/)
  await new Promise(resolve=>setTimeout(resolve,1000));await settle()
  assert.equal(fixture.requests.length,1);assert.match(root.querySelector('[role="status"]').textContent,/正在同步/)
  fixture.requests[0].resolve({version:1,updated_at:'2026-11-15T10:00:00Z'});await settle()
  assert.match(root.querySelector('[role="status"]').textContent,/草稿已保存到服务器/)
  assert.match(root.querySelector('[role="status"]').textContent,/2026-11-15T10:00:00Z/)
  assert.equal([...fixture.cache.values()][0].version,1)
 }finally{app.unmount();root.remove()}
})

test('explicit account cleanup invalidates other live tabs and blocks their late cache writes',async()=>{
 const channels=[]
 const previous=globalThis.BroadcastChannel,previousDB=globalThis.indexedDB
 globalThis.BroadcastChannel=class {constructor(name){this.name=name;channels.push(this)}postMessage(data){for(const peer of channels)if(peer!==this&&!peer.closed)peer.onmessage?.({data})}close(){this.closed=true}}
 let opens=0
 globalThis.indexedDB={open(){opens++;const request={};queueMicrotask(()=>request.onerror?.());return request}}
 try{
  const source=stripTypeScriptTypes(readFileSync(new URL('../src/articleDraftCache.ts',import.meta.url),'utf8'))
  const one=await import(url(source+'\n// tab one')),two=await import(url(source+'\n// tab two'))
  let signedIn='owner';const offOne=one.onAccountDraftsCleared(()=>{}),offTwo=two.onAccountDraftsCleared(owner=>{if(signedIn===owner)signedIn=null})
  await one.clearAccountDrafts('owner');assert.equal(signedIn,null);assert.deepEqual(await two.localDrafts('owner'),[])
  const before=opens;await two.cacheDraft({owner:'owner'});assert.equal(opens,before)
  offOne();offTwo();assert.ok(channels.every(channel=>channel.closed))
 }finally{globalThis.BroadcastChannel=previous;globalThis.indexedDB=previousDB}
})
