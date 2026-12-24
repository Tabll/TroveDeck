import { tr } from './i18n.ts'
import type {DraftRecord} from './articleDrafts'

const database='knowledgecenter-article-drafts'
let opening:Promise<IDBDatabase>|undefined
const revoked=new Set<string>()
const clearedListeners=new Set<(owner:string)=>void>()
let channel:BroadcastChannel|undefined
const clearEvent='knowledgecenter-drafts-cleared'
function receiveClear(value:any){if(value?.kind==='clear'&&typeof value.owner==='string'&&value.owner.length<100)void clearAccountDrafts(value.owner,false)}
function storageClear(event:StorageEvent){if(event.key===clearEvent&&event.newValue){try{receiveClear(JSON.parse(event.newValue))}catch{ /* Ignore unrelated storage data. */ }}}
export function onAccountDraftsCleared(listener:(owner:string)=>void){
  if(!clearedListeners.size){
    if(typeof BroadcastChannel!=='undefined'){channel=new BroadcastChannel(clearEvent);channel.onmessage=event=>receiveClear(event.data)}
    else window.addEventListener('storage',storageClear)
  }
  clearedListeners.add(listener)
  return()=>{clearedListeners.delete(listener);if(!clearedListeners.size){channel?.close();channel=undefined;window.removeEventListener('storage',storageClear)}}
}
const editors=new Set<()=>Promise<void>>()
export function registerDraftEditor(save:()=>Promise<void>){editors.add(save);return()=>editors.delete(save)}
export async function flushDraftEditors(){return(await Promise.allSettled([...editors].map(save=>save()))).every(result=>result.status==='fulfilled')}
function db(){
  if(!opening)opening=new Promise<IDBDatabase>((resolve,reject)=>{
    const request=indexedDB.open(database,1)
    request.onupgradeneeded=()=>{const store=request.result.createObjectStore('drafts',{keyPath:'key'});store.createIndex('owner','owner')}
    request.onerror=()=>{opening=undefined;reject(request.error)}
    request.onsuccess=()=>{request.result.onversionchange=()=>{request.result.close();opening=undefined};resolve(request.result)}
    request.onblocked=()=>{opening=undefined;reject(new Error(tr('本机草稿存储被另一页面占用')))}
  })
  return opening
}
function completed(transaction:IDBTransaction){return new Promise<void>((resolve,reject)=>{transaction.oncomplete=()=>resolve();transaction.onerror=transaction.onabort=()=>reject(transaction.error||new Error(tr('本机草稿未保存')))})}
export function allowDraftCache(owner:string){revoked.delete(owner)}
export async function cacheDraft(record:DraftRecord){
  if(revoked.has(record.owner))return
  const database=await db()
  if(revoked.has(record.owner))return
  const transaction=database.transaction('drafts','readwrite'),done=completed(transaction)
  // A finite device buffer; browser quota errors are surfaced instead of evicting unsynced work.
  const store=transaction.objectStore('drafts'),request=store.index('owner').getAll(record.owner)
  request.onsuccess=()=>{
    const rows=request.result as DraftRecord[]
    const bytes=(row:DraftRecord)=>new TextEncoder().encode(JSON.stringify(row)).length
    const total=rows.filter(row=>row.key!==record.key).reduce((sum,row)=>sum+bytes(row),0)
    if(rows.filter(row=>row.key!==record.key).length>=60||total+bytes(record)>100*1024*1024)transaction.abort()
    else if(!revoked.has(record.owner))store.put(record)
  }
  await done
}
export async function localDrafts(owner:string){
  if(revoked.has(owner))return []
  const database=await db(),transaction=database.transaction('drafts','readonly')
  const rows=await new Promise<DraftRecord[]>((resolve,reject)=>{const request=transaction.objectStore('drafts').index('owner').getAll(owner);request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(request.error)})
  return revoked.has(owner)?[]:rows.sort((a,b)=>b.updated_at.localeCompare(a.updated_at))
}
export async function removeLocalDraft(key:string){const database=await db(),transaction=database.transaction('drafts','readwrite'),done=completed(transaction);transaction.objectStore('drafts').delete(key);await done}
export async function removeUnchangedDraft(record:DraftRecord){
  const database=await db(),transaction=database.transaction('drafts','readwrite'),done=completed(transaction),store=transaction.objectStore('drafts')
  const request=store.get(record.key)
  request.onsuccess=()=>{if(JSON.stringify(request.result)===JSON.stringify(record))store.delete(record.key)}
  await done
}
export async function clearAccountDrafts(owner:string,broadcast=true){
  revoked.add(owner)
  for(const listener of clearedListeners)listener(owner)
  if(broadcast){
    const message={kind:'clear',owner,nonce:crypto.randomUUID()}
    if(channel)channel.postMessage(message)
    else try{localStorage.setItem(clearEvent,JSON.stringify(message));localStorage.removeItem(clearEvent)}catch{ /* Single-tab cleanup still works when browser storage is restricted. */ }
  }
  try{
    const database=await db(),transaction=database.transaction('drafts','readwrite'),done=completed(transaction)
    const request=transaction.objectStore('drafts').index('owner').openKeyCursor(owner)
    request.onsuccess=()=>{const cursor=request.result;if(cursor){transaction.objectStore('drafts').delete(cursor.primaryKey);cursor.continue()}}
    await done
  }catch{ /* Account-scoped reads remain closed even if this browser denies storage access. */ }
}
