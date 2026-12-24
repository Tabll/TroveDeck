<script setup lang="ts">
import { tr } from '../i18n.ts'
import { onMounted, ref } from 'vue'
import { FilePenLine, Trash2, X } from '@lucide/vue'
import { command, dateText, query, ui } from '../api'
import { allowDraftCache, localDrafts, removeLocalDraft } from '../articleDraftCache'
import { draftFingerprint, type DraftRecord } from '../articleDrafts'
const emit=defineEmits<{close:[];open:[draft:{id:string;localKey?:string;document_id?:string;library_id:string}]}>()
type Row={id:string;key:string;title:string;updated_at:string;library_id:string;document_id?:string;version:number;local?:DraftRecord}
const rows=ref<Row[]>([]),pending=ref(false),error=ref(''),notice=ref(''),removing=ref<Row|null>(null)
let owner=''
async function load(){
  pending.value=true;error.value='';notice.value='';owner=ui.user?.user_id||'';allowDraftCache(owner)
  try{
    const [remote,local]=await Promise.allSettled([query('article_list_drafts',{limit:100}),localDrafts(owner)])
    if(ui.user?.user_id!==owner)return
    const cloud=remote.status==='fulfilled'?remote.value.items:[]
    const copies=local.status==='fulfilled'?local.value:[]
    if(remote.status==='rejected')notice.value=tr('服务器草稿暂时无法读取；下面仍可打开本机副本。')
    if(local.status==='rejected')notice.value+=tr(' 本机副本暂时无法读取。')
    rows.value=cloud.map((row:any)=>({...row,key:row.id}))
    for(const copy of copies){
      if(!copy.data.title&&!copy.data.body)continue
      const same=cloud.find((row:any)=>row.id===copy.id)
      const dirty=!!copy.pending||copy.synced!==draftFingerprint(copy.data)
      if(!same||dirty)rows.value.push({id:copy.id,key:copy.key,title:copy.data.title,updated_at:copy.updated_at,library_id:copy.data.library_id,document_id:copy.data.document_id||undefined,version:copy.version,local:copy})
    }
    rows.value.sort((a,b)=>b.updated_at.localeCompare(a.updated_at))
  }catch(e:any){error.value=e.message}finally{pending.value=false}
}
async function discard(){
  const row=removing.value;if(!row||pending.value)return;pending.value=true;error.value=''
  try{
    if(ui.user?.user_id!==owner)throw Error(tr('登录账户已变化，请重新打开草稿箱。'))
    if(row.local)await removeLocalDraft(row.key)
    else{
      await command('article_discard_draft',{draft_id:row.id,account_id:owner,library_id:row.library_id,expected_version:row.version})
      const copies=await localDrafts(owner).catch(()=>[])
      for(const copy of copies)if(copy.id===row.id&&!copy.pending&&copy.synced===draftFingerprint(copy.data))await removeLocalDraft(copy.key)
    }
    removing.value=null;await load()
  }catch(e:any){error.value=e.message}finally{pending.value=false}
}
onMounted(load)
</script>
<template><div class="modal-backdrop" @click.self="!pending&&emit('close')"><UiDialog as="section" class="document-drafts-dialog" :aria-label="tr('文档草稿箱')"><div class="modal-head"><h2><FilePenLine :size="19"/>{{ tr('草稿箱') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭草稿箱')" :disabled="pending" @click="emit('close')"><X :size="20"/></UiButton></div><div class="modal-body"><p class="muted">{{ tr('未发布的内容仅自己可见，不会进入检索。服务器草稿可跨设备继续编辑，本机副本只在此浏览器保留。') }}</p><p v-if="notice" class="notice warning">{{notice}}</p><p v-if="error" class="inline-error" role="alert">{{error}}</p><p v-if="pending" role="status">{{ tr('正在读取草稿…') }}</p><p v-if="!rows.length&&!pending&&!notice&&!error" class="empty">{{ tr('还没有未发布的草稿。') }}</p><div v-for="row in rows" :key="row.key" class="document-draft-row"><button class="document-draft-open" @click="emit('open',{id:row.id,localKey:row.local?row.key:undefined,document_id:row.document_id,library_id:row.library_id})"><strong>{{row.title||tr('未命名文档')}}</strong><small>{{row.local?tr('本机副本'):tr('服务器草稿')}} · {{dateText(row.updated_at)}}</small><small>{{row.document_id?tr('继续编辑已有文档'):tr('新文档草稿')}}</small></button><UiButton class="icon-button" :aria-label="(row.local?tr('移除本机副本：'):tr('丢弃草稿：'))+(row.title||tr('未命名文档'))" :disabled="pending" @click="removing=row"><Trash2 :size="17"/></UiButton></div></div><div class="modal-foot"><UiButton :disabled="pending" @click="load">{{ tr('刷新') }}</UiButton><UiButton @click="emit('close')">{{ tr('关闭') }}</UiButton></div></UiDialog><div v-if="removing" class="modal-backdrop" @click.self="!pending&&(removing=null)"><UiDialog as="section" :aria-label="tr('确认丢弃草稿')"><div class="modal-head"><h2>{{removing.local?tr('移除此本机副本？'):tr('丢弃此草稿？')}}</h2></div><div class="modal-body"><p>{{removing.title||tr('未命名文档')}}</p><p>{{removing.local?tr('此浏览器中的这份副本将被移除，尚未同步的修改无法恢复。服务器草稿保持原样。'):tr('此服务器草稿将被丢弃，不能撤销。已发布的文档和其他未同步的本机副本保持原样。')}}</p><p v-if="error" class="inline-error" role="alert">{{error}}</p></div><div class="modal-foot"><UiButton :disabled="pending" @click="removing=null">{{ tr('取消') }}</UiButton><UiButton class="danger" :disabled="pending" @click="discard">{{ tr('确认{0}', removing.local?tr('移除'):tr('丢弃')) }}</UiButton></div></UiDialog></div></div></template>
