import { api } from './api'
const pending=new Map<string,string>()
export async function membershipMutation(path:string,payload:object,method='POST'){
 const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(method+path+JSON.stringify(payload)))
 const signature=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('')
 let key=pending.get(signature);if(!key){key=crypto.randomUUID();pending.set(signature,key)}
 try{const result=await api(path,{method,body:JSON.stringify(payload),headers:{'Idempotency-Key':key}});pending.delete(signature);return result}
 catch(error:any){if(error.status&&error.status<500)pending.delete(signature);throw error}
}
