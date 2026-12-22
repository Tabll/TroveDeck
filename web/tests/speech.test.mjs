import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'
import { durationText, encodeWav, SpeechRecorder } from '../src/speech.ts'

test('PCM normalization writes exact duration, clamps samples and never invents a container', () => {
 const data=encodeWav(new Float32Array([-2,-1,0,1,2,NaN])),view=new DataView(data)
 assert.equal(new TextDecoder().decode(new Uint8Array(data).slice(0,4)),'RIFF')
 assert.equal(view.getUint32(4,true),48);assert.equal(view.getUint32(24,true),16000)
 assert.equal(view.getUint16(22,true),1);assert.equal(view.getUint16(34,true),16)
 assert.deepEqual(Array.from({length:6},(_,i)=>view.getInt16(44+i*2,true)),[-32768,-32768,0,32767,32767,0])
 assert.equal(durationText(60.1),'1 分 1 秒')
})

test('cancelling a pending microphone permission stops a later stream without creating a recorder', async () => {
 let resolve,stops=0,started=0
 Object.defineProperty(globalThis,'navigator',{configurable:true,value:{mediaDevices:{getUserMedia:()=>new Promise(r=>{resolve=r})}}})
 globalThis.MediaRecorder=class{constructor(){started++}}
 const recorder=new SpeechRecorder(120,()=>{},()=>assert.fail('cancelled recording completed'),()=>assert.fail('cancelled permission errored'))
 const pending=recorder.start();recorder.cancel();resolve({getTracks:()=>[{stop(){stops++}}]});await pending
 assert.equal(stops,1);assert.equal(started,0)
})

test('stop releases microphone tracks and emits captured audio once; cancel discards it', async () => {
 let stops=0,complete=0,ticks=0
 Object.defineProperty(globalThis,'navigator',{configurable:true,value:{mediaDevices:{getUserMedia:async()=>({getTracks:()=>[{stop(){stops++}}]})}}})
 globalThis.MediaRecorder=class{
  static isTypeSupported(){return true}
  state='inactive';mimeType='audio/webm'
  start(){this.state='recording';this.ondataavailable({data:new Blob(['synthetic'])})}
  stop(){this.state='inactive';queueMicrotask(()=>this.onstop())}
 }
 const recorder=new SpeechRecorder(120,()=>ticks++,blob=>{assert.equal(blob.size,9);complete++},()=>assert.fail())
 await recorder.start();recorder.stop();await Promise.resolve();assert.equal(complete,1);assert.equal(stops,1);assert.equal(ticks,1)
 const cancelled=new SpeechRecorder(120,()=>{},()=>assert.fail(),()=>assert.fail())
 await cancelled.start();cancelled.cancel();await Promise.resolve();assert.equal(stops,2)
})

const dom=new JSDOM('<body></body>',{url:'http://localhost/app/assistant'})
for(const key of ['window','document','Element','HTMLElement','SVGElement','location'])globalThis[key]=dom.window[key]
const {createApp,h,nextTick}=await import('vue')
const url=code=>'data:text/javascript;base64,'+Buffer.from(code).toString('base64')
const fixtureURL=url(`
export const state={calls:[],recent:[],delayUpload:false,resolveUpload:null,result:{id:'speech-request',state:'settled',http_status:200,charged_seconds:1,result_available:true,text:'合成转写文字'},connection:{id:'speech',kind:'speech',name:'合成 ASR',endpoint:'https://asr.example',enabled:false,version:2,key_configured:true,asr_max_seconds:120,config:{asr_daily_seconds:60,asr_max_seconds:120,asr_max_concurrent:2}}};
export async function api(path,options){state.calls.push({path,options});if(options?.method==='PUT'&&state.delayUpload)return new Promise(resolve=>state.resolveUpload=resolve);if(path==='assistant/speech/recent')return {items:state.recent};if(path.startsWith('assistant/speech/'))return state.result;if(path==='admin/speech/test')return {state:'settled',charged_seconds:1,http_status:200};return {items:[state.connection]}}
export async function assistantMutation(path,data,method){state.calls.push({path,data,method});return state.connection}
export async function attempt(fn){await fn()}
export const dateText=value=>value;
export {durationText,SpeechRecorder} from '${new URL('../src/speech.ts',import.meta.url).href}';
export async function normalizeAudio(){return {blob:new Blob(['synthetic']),seconds:1,waveform:[0.1]}};
`)
const fixture=await import(fixtureURL),child=url(`export default {render(){return null}}`)
async function compile(name){
 const {descriptor}=parse(readFileSync(new URL('../src/components/'+name+'.vue',import.meta.url),'utf8'))
 let code=stripTypeScriptTypes(compileScript(descriptor,{id:name,inlineTemplate:true}).content)
 for(const dep of ['vue','@lucide/vue'])code=code.replaceAll(`from '${dep}'`,`from '${import.meta.resolve(dep)}'`).replaceAll(`from "${dep}"`,`from '${import.meta.resolve(dep)}'`)
 code=code.replace("from '../api'",`from '${fixtureURL}'`)
 code=code.replace("from '../readState'",`from '${new URL('../src/readState.ts',import.meta.url).href}'`).replace("from '../speech'",`from '${fixtureURL}'`)
 code=code.replace("from './SpeechUsageList.vue'",`from '${child}'`)
 return (await import(url(code))).default
}
const Settings=await compile('SpeechSettings'),Panel=await compile('AssistantSpeech')
const pass=tag=>({inheritAttrs:false,setup(_, {slots,attrs}){return()=>h(tag,attrs,[slots.label?.(),slots.default?.()])}})
const input={props:['modelValue','as'],emits:['update:modelValue'],setup(p,{emit,attrs}){return()=>h(p.as||'input',{...attrs,value:p.modelValue,onInput:e=>emit('update:modelValue',e.target.value)})}}
const checkbox={props:['modelValue'],emits:['update:modelValue'],setup(p,{emit,slots}){return()=>h('label',[h('input',{type:'checkbox',checked:p.modelValue,onChange:e=>emit('update:modelValue',e.target.checked)}),slots.default?.()])}}
async function flush(){for(let i=0;i<10;i++)await nextTick()}
async function mount(component,props={}){const root=document.createElement('div');document.body.append(root);const app=createApp(component,props);for(const [name,tag] of [['UiButton','button'],['UiDialog','section'],['UiField','label'],['UiLoadState','div'],['RouterLink','a']])app.component(name,pass(tag));app.component('UiInput',input).component('UiCheckbox',checkbox);app.mount(root);await flush();return{root,close(){app.unmount();root.remove()}}}
const button=(root,label)=>[...root.querySelectorAll('button')].find(el=>el.textContent.trim()===label)
after(()=>dom.window.close())

test('admin test is explicit, fixed silence and never runs on opening settings',async()=>{
 fixture.state.calls=[];const view=await mount(Settings)
 try{
  assert.equal(fixture.state.calls.length,1);button(view.root,'测试连接').click();await flush();assert.match(view.root.textContent,/1 秒合成静音/);assert.equal(fixture.state.calls.length,1)
  button(view.root,'确认测试').click();await flush();const call=fixture.state.calls.find(c=>c.path==='admin/speech/test');const data=JSON.parse(call.options.body)
  assert.equal(data.connection_id,'speech');assert.equal(data.expected_version,2);assert.ok(data.request_id);assert.match(view.root.textContent,/不验证识别准确率/)
 }finally{view.close()}
})

test('editing ASR config preserves the encrypted key and uses the independent duration fields',async()=>{
 fixture.state.calls=[];const view=await mount(Settings)
 try{assert.equal(view.root.querySelector('input[type=password]'),null);view.root.querySelector('form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await flush();const call=fixture.state.calls.find(c=>c.method==='PUT');assert.equal(call.data.protocol,'deepseek_asr');assert.equal(call.data.asr_daily_seconds,60);assert.equal(Object.hasOwn(call.data,'api_key'),false)}finally{view.close()}
})

test('recent transcript is editable and inserts only after confirmation, then clears private cache',async()=>{
 fixture.state.calls=[];fixture.state.recent=[{...fixture.state.result,reserved_seconds:1,created_at:'2026-11-15 12:00:00'}]
 let inserted='',closed=0
 const view=await mount(Panel,{connection:fixture.state.connection,remaining:16000,disabled:false,onInsert:text=>{inserted=text},onClose:()=>closed++})
 try{
  assert.equal(inserted,'');assert.equal(fixture.state.calls.filter(c=>c.options?.method==='PUT').length,0)
  document.querySelector('.speech-recent-open').click();await flush()
  const field=document.querySelector('textarea');field.value='用户修改后的文字';field.dispatchEvent(new dom.window.Event('input',{bubbles:true}));await flush()
  assert.equal(inserted,'');button(document,'插入输入框').click();await flush();assert.equal(inserted,'用户修改后的文字');assert.equal(closed,1)
  assert.ok(fixture.state.calls.some(c=>c.path.endsWith('/result')&&c.options.method==='DELETE'))
 }finally{view.close()}
})

test('text exceeding remaining prompt capacity cannot be silently truncated or inserted',async()=>{
 fixture.state.recent=[{...fixture.state.result,reserved_seconds:1}]
 const view=await mount(Panel,{connection:fixture.state.connection,remaining:2,disabled:false,onInsert:()=>assert.fail()})
 try{document.querySelector('.speech-recent-open').click();await flush();assert.equal(button(document,'插入输入框').disabled,true);assert.match(document.body.textContent,/剩余的 2 字/)}finally{view.close()}
})

test('a late upload response cannot replace a newly reset input after status recovery',async()=>{
 fixture.state.recent=[];fixture.state.delayUpload=true
 dom.window.HTMLMediaElement.prototype.pause=function(){}
 const view=await mount(Panel,{connection:fixture.state.connection,remaining:16000,disabled:false})
 try{
  const input=document.querySelector('input[type=file]');Object.defineProperty(input,'files',{value:[{name:'synthetic.wav'}]})
  input.dispatchEvent(new dom.window.Event('change',{bubbles:true}));await flush()
  button(document,'确认识别').click();await flush();assert.equal(typeof fixture.state.resolveUpload,'function')
  button(document,'查询结果').click();await flush();assert.ok(document.querySelector('textarea'))
  button(document,'重新选择').click();await flush();fixture.state.resolveUpload({...fixture.state.result,text:'stale result'});await flush()
  assert.equal(document.querySelector('textarea'),null);assert.match(document.body.textContent,/把想法说出来/)
 }finally{fixture.state.delayUpload=false;view.close()}
})
