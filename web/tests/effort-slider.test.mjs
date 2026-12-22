import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body></body>')
for (const key of ['window','document','Element','HTMLElement','SVGElement']) globalThis[key] = dom.window[key]
const { createApp, h, nextTick, ref } = await import('vue')
const { descriptor } = parse(readFileSync(new URL('../src/components/AssistantEffortSlider.vue', import.meta.url), 'utf8'))
const compiled = compileScript(descriptor, { id:'effort-test', inlineTemplate:true }).content
const code = stripTypeScriptTypes(compiled).replace(/from (['"])vue\1/g, `from '${import.meta.resolve('vue')}'`)
const { default: Slider } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'))
after(() => dom.window.close())

function mount() {
 const value = ref('default'), options = ref(['default','low','high','ultra'].map(value => ({value,label:value})))
 const container = document.createElement('div'); document.body.append(container)
 const app = createApp({ render:() => h(Slider, {modelValue:value.value, options:options.value, 'onUpdate:modelValue':next => value.value=next}) })
 app.mount(container)
 const slider = container.querySelector('[role=slider]'), captured = new Set()
 slider.getBoundingClientRect = () => ({left:100,width:318})
 slider.setPointerCapture = id => captured.add(id)
 slider.hasPointerCapture = id => captured.has(id)
 slider.releasePointerCapture = id => captured.delete(id)
 return {
  value,options,slider,captured,
  progress:() => Number(slider.style.getPropertyValue('--effort-progress')),
  async pointer(type, ratio, extra={}) {
   const {button=0,...pointerProperties}=extra
   const event = new dom.window.MouseEvent(type, {bubbles:true,cancelable:true,clientX:119+ratio*280,button})
   Object.assign(event, {pointerId:1,isPrimary:true,pointerType:'mouse',...pointerProperties})
   slider.dispatchEvent(event); await nextTick()
  },
  async key(key) { slider.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true})); await nextTick() },
  destroy() { app.unmount(); container.remove() },
 }
}

test('drag follows the pointer between model levels, snaps on release and keeps particle nodes alive',async()=>{
 const ui=mount()
 try {
  const particles=[...ui.slider.querySelectorAll('.assistant-effort-stream')]
  await ui.pointer('pointerdown',.4)
  assert.ok(ui.captured.has(1)); assert.equal(document.activeElement,ui.slider)
  assert.equal(ui.value.value,'low'); assert.equal(ui.slider.getAttribute('aria-valuenow'),'1')
  assert.equal(ui.progress(),.4)
  await ui.pointer('pointermove',.46)
  assert.equal(ui.progress(),.46); assert.equal(ui.value.value,'low')
  await ui.pointer('pointerup',.46)
  assert.equal(ui.progress(),1/3); assert.equal(ui.captured.size,0)
  assert.deepEqual([...ui.slider.querySelectorAll('.assistant-effort-stream')],particles)
  await ui.pointer('pointerdown',1)
  assert.equal(ui.value.value,'ultra'); assert.equal(ui.slider.style.getPropertyValue('--effort-peak'),'1')
 } finally { ui.destroy() }
})

test('captured touch drags clamp outside the rail and ignore other pointers and right clicks',async()=>{
 const ui=mount()
 try {
  await ui.pointer('pointerdown',.5,{button:2}); assert.equal(ui.captured.size,0)
  await ui.pointer('pointerdown',.5,{pointerType:'touch'}); assert.equal(ui.value.value,'high')
  await ui.pointer('pointerdown',0,{pointerId:2,isPrimary:false}); assert.equal(ui.value.value,'high')
  await ui.pointer('pointermove',1,{pointerId:2}); assert.equal(ui.progress(),.5)
  await ui.pointer('pointermove',3,{pointerType:'touch'}); assert.equal(ui.progress(),1); assert.equal(ui.value.value,'ultra')
  await ui.pointer('pointermove',-2,{pointerType:'touch'}); assert.equal(ui.progress(),0); assert.equal(ui.value.value,'default')
  await ui.pointer('pointerup',-2,{pointerType:'touch'}); assert.equal(ui.captured.size,0)
 } finally { ui.destroy() }
})

test('cancellation, capture loss, window blur and model changes end the drag without a stuck thumb',async()=>{
 const ui=mount()
 try {
  for (const event of ['pointercancel','lostpointercapture']) {
   await ui.pointer('pointerdown',.6); await ui.pointer(event,.6)
   assert.equal(ui.progress(),2/3); assert.equal(ui.captured.size,0)
   await ui.pointer('pointermove',0); assert.equal(ui.value.value,'high')
  }
  await ui.pointer('pointerdown',.45)
  window.dispatchEvent(new dom.window.Event('blur')); await nextTick()
  assert.equal(ui.progress(),1/3); assert.equal(ui.captured.size,0)
  await ui.pointer('pointerdown',.8)
  ui.options.value=[{value:'default',label:'模型默认'}]; ui.value.value='default'; await nextTick()
  assert.equal(ui.progress(),0); assert.equal(ui.captured.size,0)
  assert.equal(ui.slider.getAttribute('aria-disabled'),'true')
  assert.equal(ui.slider.getAttribute('aria-valuetext'),'模型默认')
 } finally { ui.destroy() }
})

test('keyboard uses configured levels and single-option models stay stable',async()=>{
 const ui=mount()
 try {
  await ui.key('End'); assert.equal(ui.value.value,'ultra')
  await ui.key('ArrowUp'); assert.equal(ui.value.value,'ultra')
  await ui.key('ArrowLeft'); assert.equal(ui.value.value,'high')
  await ui.key('Home'); assert.equal(ui.value.value,'default')
  await ui.key('ArrowDown'); assert.equal(ui.value.value,'default')
  await ui.key('ArrowRight'); assert.equal(ui.value.value,'low')
  ui.options.value=[{value:'default',label:'模型默认'}]; ui.value.value='default'; await nextTick()
  await ui.pointer('pointerdown',1); await ui.key('End')
  assert.equal(ui.value.value,'default'); assert.equal(ui.progress(),0)
  assert.equal(ui.captured.size,0); assert.equal(ui.slider.getAttribute('aria-valuemax'),'0')
  assert.equal(ui.slider.style.getPropertyValue('--effort-peak'),'0')
 } finally { ui.destroy() }
})
