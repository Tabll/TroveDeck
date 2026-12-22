import assert from 'node:assert/strict'
import test from 'node:test'
import { JSDOM } from 'jsdom'
import { saveRecoveryFile } from '../src/vaultRecovery.ts'

test('recovery download uses a short-lived Blob and removes its DOM link',()=>{
 const dom=new JSDOM('<body></body>')
 let captured,clicked=false,revoked=false,timer
 const previous={document:globalThis.document,window:globalThis.window,create:URL.createObjectURL,revoke:URL.revokeObjectURL}
 globalThis.document=dom.window.document;globalThis.window={setTimeout:(fn)=>{timer=fn}}
 URL.createObjectURL=blob=>{captured=blob;return 'blob:synthetic-recovery'}
 URL.revokeObjectURL=url=>{assert.equal(url,'blob:synthetic-recovery');revoked=true}
 dom.window.HTMLAnchorElement.prototype.click=function(){clicked=true;assert.match(this.download,/^knowledgecenter-vault-recovery-.*\.json$/)}
 try{
  saveRecoveryFile({format_version:1,vault_id:'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',key:'synthetic-only'})
  assert.ok(clicked);assert.equal(document.querySelectorAll('a').length,0);assert.equal(captured.type,'application/json')
  timer();assert.ok(revoked)
  assert.throws(()=>saveRecoveryFile({vault_id:'../../other'}),/格式无效/)
 }finally{globalThis.document=previous.document;globalThis.window=previous.window;URL.createObjectURL=previous.create;URL.revokeObjectURL=previous.revoke;dom.window.close()}
})
