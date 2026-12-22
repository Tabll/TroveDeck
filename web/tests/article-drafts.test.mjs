import assert from 'node:assert/strict'
import test from 'node:test'
import { DraftSession, draftData, draftFingerprint } from '../src/articleDrafts.ts'

const initial=()=>({key:'owner:draft:tab',owner:'owner',id:'draft',version:0,data:draftData({library_id:'library',title:'Draft',body:'<p>first</p>'}),updated_at:new Date().toISOString(),synced:''})
const defer=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return{promise,resolve,reject}}
const tick=()=>new Promise(resolve=>setImmediate(resolve))
function setup(save,overrides={}){
 const records=new Map(),calls=[]
 const options={store:{put:async row=>records.set(row.key,structuredClone(row)),remove:async key=>records.delete(key)},save:async(row,pending)=>{calls.push(structuredClone(pending));return save(row,pending)},active:()=>true,changed:()=>{},...overrides}
 return{session:new DraftSession(initial(),options),records,calls,options}
}

test('continuous edits serialize against the last acknowledged version and publish the latest working copy',async()=>{
 const first=defer();const {session,records,calls}=setup(async(_row,pending)=>pending.version===0?first.promise:{version:pending.version+1})
 const flushing=session.flush();await tick();assert.equal(calls.length,1)
 session.update({...session.record.data,body:'<p>typed while saving</p>'})
 const same=session.flush();first.resolve({version:1});await Promise.all([flushing,same])
 assert.deepEqual(calls.map(row=>row.version),[0,1]);assert.equal(calls[1].data.body,'<p>typed while saving</p>')
 assert.equal(session.record.version,2);assert.equal(session.status,'saved');assert.equal(session.dirty,false)
 assert.equal(records.get(session.record.key).data.body,'<p>typed while saving</p>');session.dispose()
})

test('lost responses retain their exact durable key and payload through reload before later edits',async()=>{
 const failure=Object.assign(Error('Network lost'),{status:503})
 const one=setup(async()=>{throw failure});await one.session.flush()
 const stored=one.records.get(one.session.record.key),original=structuredClone(stored.pending);one.session.dispose()
 const calls=[];const two=new DraftSession(stored,{...one.options,save:async(_row,pending)=>{calls.push(structuredClone(pending));return{version:pending.version+1}}})
 two.update({...two.record.data,body:'after reconnect'});await two.flush()
 assert.equal(calls[0].key,original.key);assert.deepEqual(calls[0].data,original.data)
 assert.equal(calls[1].version,1);assert.equal(calls[1].data.body,'after reconnect');assert.notEqual(calls[1].key,original.key)
 assert.equal(two.dirty,false);two.dispose()
})

test('a conflicting or closed cloud draft keeps local edits and never retries an overwrite',async()=>{
 for(const code of ['draft_conflict','draft_closed']){
  const {session,records,calls}=setup(async()=>{throw Object.assign(Error(code),{code,status:409})})
  await session.flush();assert.equal(session.status,code==='draft_closed'?'closed':'conflict')
  assert.equal(session.record.pending,undefined);assert.equal(records.get(session.record.key).data.body,'<p>first</p>')
  session.update({...session.record.data,body:'recover this version'});await session.flush()
  assert.equal(calls.length,1);assert.equal(session.dirty,true);await session.cache();assert.equal(records.get(session.record.key).data.body,'recover this version');session.dispose()
 }
})

test('browser quota failure is visible while server saving still succeeds; both failures stay dirty',async()=>{
 const store={put:async()=>{throw Error('QuotaExceeded')},remove:async()=>{}}
 const successful=setup(async()=>({version:1}),{store});await successful.session.flush()
 assert.equal(successful.session.status,'saved');assert.equal(successful.session.dirty,false);assert.equal(successful.session.localSaved,false);assert.ok(successful.session.localError);successful.session.dispose()
 const offline=setup(async()=>{throw Error('Failed to fetch')},{store});await offline.session.flush()
 assert.equal(offline.session.dirty,true);assert.equal(offline.session.localSaved,false);assert.ok(offline.session.record.pending);offline.session.dispose()
})

test('changing accounts stops further writes and does not acknowledge another account response',async()=>{
 let active=true;const response=defer()
 const {session,calls,records}=setup(async()=>response.promise,{active:()=>active})
 const flushing=session.flush();await tick();const copy=structuredClone(records.get(session.record.key));active=false
 response.resolve({version:1});await flushing
 session.update({...session.record.data,body:'other account'});await session.flush()
 assert.equal(calls.length,1);assert.equal(session.record.version,0);assert.deepEqual(records.get(session.record.key),copy);session.dispose()
})

test('local recovery writes are bounded during continuous typing and removing a disposed editor stays removed',async()=>{
 const {session,records}=setup(async()=>({version:1}))
 for(let i=0;i<7;i++){session.update({...session.record.data,body:'typing '+i});await new Promise(resolve=>setTimeout(resolve,60))}
 assert.ok(records.size);assert.ok(session.dirty)
 await session.cache();assert.equal(records.get(session.record.key).data.body,'typing 6')
 session.dispose();await session.remove();await new Promise(resolve=>setTimeout(resolve,270));assert.equal(records.size,0)
})

test('quota rejection has no uncertain retry and reducing a draft can be retried with a new key',async()=>{
 let rejected=true
 const {session,calls}=setup(async(_row,pending)=>{if(rejected)throw Object.assign(Error('Too large'),{code:'draft_storage_quota',status:409});return{version:pending.version+1}})
 await session.flush();assert.equal(session.status,'local');assert.equal(session.record.pending,undefined)
 rejected=false;session.update({...session.record.data,body:'small'});await session.flush()
 assert.notEqual(calls[0].key,calls[1].key);assert.equal(session.record.synced,draftFingerprint(session.record.data));session.dispose()
})
