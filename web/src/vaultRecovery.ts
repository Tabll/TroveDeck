import { tr } from './i18n.ts'
export type RecoveryStatus = {state:'pending'|'saved'|'external'; delivery_id?:string; downloaded_at?:string|null; confirmed_at?:string|null}

// Keep key bytes in a short-lived Blob only; never persist them in browser storage.
export function saveRecoveryFile(material:Record<string,unknown>) {
  if(material.format_version!==1 || typeof material.vault_id!=='string' || !/^[a-f0-9-]{36}$/.test(material.vault_id) || typeof material.key!=='string') throw new Error(tr('恢复文件格式无效，请重试。'))
  const url=URL.createObjectURL(new Blob([JSON.stringify(material,null,2)+'\n'],{type:'application/json'}))
  const link=document.createElement('a')
  link.href=url;link.download=`TroveDeck-vault-recovery-${material.vault_id}.json`
  document.body.append(link)
  try{link.click()}finally{link.remove();window.setTimeout(()=>URL.revokeObjectURL(url),1000)}
}
