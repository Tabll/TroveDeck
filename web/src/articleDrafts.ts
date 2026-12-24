import { tr } from './i18n.ts'
// Working-copy sync is deliberately separate from publishing an original.
export interface DraftBody {
  library_id:string; document_id:string|null; parent_id:string|null; title:string; body:string
  source_url:string; format:'html'|'markdown'|'text'; search_enabled:boolean
  base_hash:string|null; base_version:number|null
}
export interface DraftRecord {
  key:string; owner:string; id:string; version:number; data:DraftBody; updated_at:string
  synced:string; pending?:{key:string; version:number; data:DraftBody}
}
export interface DraftStore {
  put:(record:DraftRecord)=>Promise<void>
  remove:(key:string)=>Promise<void>
}
interface DraftOptions {store:DraftStore;save:(record:DraftRecord,pending:NonNullable<DraftRecord['pending']>)=>Promise<any>;active:()=>boolean;changed:()=>void}
export const draftFingerprint=(value:DraftBody)=>JSON.stringify(value)
export const draftData=(value:any):DraftBody=>({library_id:value.library_id,document_id:value.document_id||null,parent_id:value.parent_id||null,
  title:value.title||'',body:value.body||'',source_url:value.source_url||'',format:value.format||'html',search_enabled:value.search_enabled!==false,
  base_hash:value.base_hash||null,base_version:value.base_version||null})

export class DraftSession {
  record:DraftRecord
  status:'idle'|'dirty'|'saving'|'saved'|'local'|'conflict'|'closed'='idle'
  error=''; localError=''; localSaved=false; disposed=false
  private task:Promise<void>|null=null
  private writes:Promise<void>=Promise.resolve()
  private generation=0
  private cacheTimer:ReturnType<typeof setTimeout>|undefined
  private options:DraftOptions
  constructor(record:DraftRecord,options:DraftOptions){
    this.options=options
    this.record=structuredClone(record)
    this.status=record.synced===draftFingerprint(record.data)?'saved':'dirty'
  }
  get dirty(){return this.record.synced!==draftFingerprint(this.record.data)||!!this.record.pending}
  update(data:DraftBody){
    if(this.disposed||!this.options.active())return
    this.record.data={...data};this.record.updated_at=new Date().toISOString();this.generation++
    if(!['conflict','closed'].includes(this.status))this.status='dirty'
    this.localSaved=false;this.options.changed();if(!this.cacheTimer)this.cacheTimer=setTimeout(()=>void this.cache(),250)
  }
  async cache(){
    clearTimeout(this.cacheTimer)
    this.cacheTimer=undefined
    const snapshot=structuredClone(this.record),generation=this.generation
    this.writes=this.writes.catch(()=>{}).then(async()=>{
      if(!this.options.active())return
      try{await this.options.store.put(snapshot);if(generation===this.generation){this.localSaved=true;this.localError=''}}
      catch{this.localSaved=false;this.localError=tr('此浏览器暂时无法保存本机副本，请保持页面打开直到服务器保存成功。')}
      this.options.changed()
    })
    await this.writes
  }
  async flush(){
    if(this.task)return this.task
    if(this.disposed||!this.options.active()||['conflict','closed'].includes(this.status))return
    this.task=this.sync().finally(()=>{this.task=null})
    return this.task
  }
  private async sync(){
    while(this.dirty&&!this.disposed&&this.options.active()){
      if(!this.record.pending)this.record.pending={key:crypto.randomUUID(),version:this.record.version,data:{...this.record.data}}
      const pending=structuredClone(this.record.pending)
      this.status='saving';this.error='';this.options.changed();await this.cache()
      if(!this.options.active())return
      try{
        const result=await this.options.save(this.record,pending)
        if(!this.options.active())return
        this.record.version=result.version;this.record.synced=draftFingerprint(pending.data);this.record.pending=undefined
        if(!this.dirty&&result.updated_at)this.record.updated_at=result.updated_at
        this.error='';this.status=this.dirty?'dirty':'saved';await this.cache();this.options.changed()
      }catch(error:any){
        if(!this.options.active())return
        this.error=error.message==='Failed to fetch'?tr('网络中断，恢复连接后将继续同步草稿。'):error.message||tr('草稿同步尚未确认。')
        if(error.code==='draft_closed'){this.status='closed';this.record.pending=undefined}
        else if(['draft_conflict','version_conflict','not_found','draft_target_changed','account_changed'].includes(error.code)){this.status='conflict';this.record.pending=undefined}
        else{this.status='local';if(error.status&&error.status<500)this.record.pending=undefined}
        await this.cache();this.options.changed();return
      }
    }
  }
  async remove(){clearTimeout(this.cacheTimer);await this.writes;await this.options.store.remove(this.record.key)}
  dispose(){this.disposed=true;clearTimeout(this.cacheTimer)}
}
