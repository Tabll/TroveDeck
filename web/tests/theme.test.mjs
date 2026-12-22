import assert from 'node:assert/strict'
import test from 'node:test'
import { JSDOM } from 'jsdom'
import {accessibleAccent,applyAppearance,applyThemeColor,contrastRatio,defaultThemeColor,hexToHsl,hslToHex,normalizeThemeColor,normalizeThemeMode,resolvedThemeMode,retainNewerAppearance,themePresets,themeTokens,watchSystemTheme} from '../src/theme.ts'

test('theme accepts only six-digit hex colors and restores the original palette',()=>{
  assert.equal(normalizeThemeColor(' #3B5CCC '),'#3b5ccc')
  for(const value of ['red','#fff','#12345678','url(https://evil.example)',null,123]) assert.equal(normalizeThemeColor(value),null)
  const root=new JSDOM('').window.document.documentElement
  root.style.setProperty('--unrelated','keep')
  applyThemeColor('#3b5ccc',root)
  assert.ok(root.style.getPropertyValue('--accent'))
  applyThemeColor(defaultThemeColor,root)
  assert.equal(root.style.getPropertyValue('--accent'),'')
  assert.equal(root.style.getPropertyValue('--sidebar'),'')
  assert.equal(root.style.getPropertyValue('--unrelated'),'keep')
  applyThemeColor('url(https://evil.example)',root)
  assert.equal(root.style.getPropertyValue('--accent'),'')
})

test('custom palettes retain readable text and progressively deeper fixed-width control states',()=>{
  const colors=[...themePresets.map(x=>x.value),'#ffffff','#000000','#ffff00','#00ff00','#ff00ff','#00ffff', '#ff0000']
  for(const color of colors){
    if(color===defaultThemeColor)continue
    const p=themeTokens(color)
    for(const [ink,background] of [['--accent','--surface-selected'],['--text','--canvas'],['--muted','--canvas'],['--sidebar-text','--sidebar-selected'],['--sidebar-muted','--sidebar']]){
      assert.ok(contrastRatio(p[ink],p[background])>=4.5,`${color}: ${ink} on ${background}`)
    }
    for(const state of ['--accent','--accent-hover','--accent-pressed'])assert.ok(contrastRatio(p[state],'#ffffff')>=4.5)
    assert.ok(contrastRatio(p['--control-border'],'#ffffff')<contrastRatio(p['--control-hover'],'#ffffff'))
    assert.ok(contrastRatio(p['--control-hover'],'#ffffff')<contrastRatio(p['--control-focus'],'#ffffff'))
    assert.ok(!('--danger' in p)&&!('--positive' in p)&&!('--border-width' in p))
  }
  assert.notEqual(accessibleAccent('#ffff00'),'#ffff00')
})

test('color controls convert primary colors and retain bounded grayscale values',()=>{
  for(const [color,h,s,l] of [['#ff0000',0,100,50],['#00ff00',120,100,50],['#0000ff',240,100,50],['#ffffff',0,0,100],['#000000',0,0,0]]){
    assert.deepEqual(hexToHsl(color),{h,s,l});assert.equal(hslToHex(h,s,l),color)
  }
  assert.equal(hslToHex(360,100,50),'#ff0000')
})

test('late identity reads cannot undo a saved theme or copy it to a different account',()=>{
  const current={user_id:'a',theme_color:'#7656a6',theme_mode:'dark',theme_version:4}
  const stale={user_id:'a',theme_color:'#2d624c',theme_version:3,username:'fresh-name'}
  assert.deepEqual(retainNewerAppearance(current,stale),{...stale,...current})
  const other={...stale,user_id:'b'}
  assert.equal(retainNewerAppearance(current,other),other)
  const newer={...stale,theme_version:5}
  assert.equal(retainNewerAppearance(current,newer),newer)
})

test('dark palettes keep custom accents, controls, status text and chart labels readable',()=>{
  const colors=[...themePresets.map(x=>x.value),'#ffffff','#000000','#ffff00','#00ff00','#ff00ff','#00ffff','#ff0000']
  for(const color of colors){
    const p=themeTokens(color,'dark')
    for(const [ink,bg] of [['--accent','--surface-selected'],['--text','--canvas'],['--muted','--surface-selected'],['--placeholder','--surface'],['--sidebar-text','--sidebar-selected'],['--sidebar-muted','--sidebar'],['--positive','--positive-soft'],['--warning','--warning-soft'],['--danger','--danger-soft'],['--calendar-blue','--calendar-blue-soft'],['--calendar-rose','--calendar-rose-soft'],['--avatar-violet','--avatar-violet-soft'],['--avatar-slate','--avatar-slate-soft'],['--heat-3-ink','--heat-3'],['--on-accent','--heat-4']])
      assert.ok(contrastRatio(p[ink],p[bg])>=4.5,`${color}: ${ink} on ${bg}: ${contrastRatio(p[ink],p[bg])}`)
    for(const state of ['--accent','--accent-hover','--accent-pressed'])assert.ok(contrastRatio(p[state],p['--on-accent'])>=4.5)
    assert.ok(contrastRatio(p['--control-border'],p['--surface'])<contrastRatio(p['--control-hover'],p['--surface']))
    assert.ok(contrastRatio(p['--control-hover'],p['--surface'])<contrastRatio(p['--control-focus'],p['--surface']))
    assert.ok(!('--border-width' in p))
  }
})

test('switching modes clears dark-only tokens and applies system changes only when selected',()=>{
  const root=new JSDOM('').window.document.documentElement
  applyAppearance('#7656a6','dark',false,root)
  const darkSurface=root.style.getPropertyValue('--surface')
  assert.equal(root.dataset.theme,'dark');assert.equal(root.style.colorScheme,'dark')
  applyAppearance('#7656a6','light',true,root)
  for(const token of ['--surface','--on-accent','--danger','--heat-3-ink']) assert.equal(root.style.getPropertyValue(token),'')
  assert.equal(root.dataset.theme,'light')
  assert.ok(root.style.getPropertyValue('--accent'))
  applyAppearance('#7656a6','system',true,root)
  assert.equal(root.style.getPropertyValue('--surface'),darkSurface)
  applyAppearance(defaultThemeColor,'system',false,root)
  assert.equal(root.style.length,1) // color-scheme only: original CSS palette restored
  assert.equal(root.style.colorScheme,'light')
  for(const invalid of [null,'auto','DARK',{},123])assert.equal(normalizeThemeMode(invalid),'light')
  assert.equal(resolvedThemeMode('dark',false),'dark')
  assert.equal(resolvedThemeMode('light',true),'light')
})

test('system preference observes live changes and disposes its exact listener',()=>{
  const events=new EventTarget(),seen=[]
  events.matches=false
  const stop=watchSystemTheme(value=>seen.push(value),events)
  events.matches=true;events.dispatchEvent(new Event('change'))
  events.matches=false;events.dispatchEvent(new Event('change'))
  stop();events.matches=true;events.dispatchEvent(new Event('change'))
  assert.deepEqual(seen,[false,true,false])
})
