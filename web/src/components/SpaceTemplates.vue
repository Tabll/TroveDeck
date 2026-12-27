<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Archive, ArrowLeft, ArrowUpRight, FilePenLine, History, LayoutTemplate, List, RotateCcw, X } from '@lucide/vue'
import { command, dateText, previewQuery } from '../api'
import { tr } from '../i18n.ts'
import { lifecyclePayload } from '../documentSelection'
import type { DocumentItem } from '../documentWorkspace'
import type { DraftTarget } from '../documentBlocks'
type Template = {id:string;name:string;version:number;variables:string[];format:string;archived:boolean;created_at:string}
const props=defineProps<{libraryId:string;doc?:DocumentItem}>()
const emit=defineEmits<{close:[];draft:[target:DraftTarget];open:[id:string]}>()
const hint=computed(()=>tr('保存当前已发布正文和图片的独立副本。可在正文中使用双花括号标记必填变量，例如 {{负责人}}。'))
const step=ref<'list'|'save'|'use'|'pages'|'history'>(props.doc?'save':'list')
const name=ref(props.doc?.title.slice(0,100)||''), title=ref(''), values=ref<Record<string,string>>({})
const archived=ref(false), target=ref(''), search=ref(false), field=ref(''), value=ref('')
const templates=ref<Template[]>([]), more=ref(false), current=ref<Template>(), rows=ref<any[]>([])
const busy=ref(false), error=ref(''), preview=ref(''), notice=ref(''), total=ref(0), hasNext=ref(false)
const canUse=computed(()=>!!current.value && current.value.variables.every(k=>values.value[k]?.trim()))
const options=computed(()=>templates.value.map(row=>({label:row.name+' · v'+row.version,value:row.id})))
async function work(task:()=>Promise<void>) {
  if(busy.value)return
  error.value='';busy.value=true
  try{await task()}catch(e:any){error.value=e.message}
  finally{busy.value=false}
}
async function list(append=false) {
  if(!append){templates.value=[];more.value=false;current.value=undefined}
  const data=await previewQuery('kb_list_templates',{library_id:props.libraryId,archived:archived.value,offset:templates.value.length,limit:50})
  templates.value.push(...data.items);more.value=data.has_more
}
function back() {step.value='list';archived.value=false;error.value='';notice.value='';void work(()=>list())}
function reset(row:Template){current.value=row;title.value='';preview.value='';error.value='';notice.value='';search.value=false
  values.value=Object.fromEntries(row.variables.map(k=>[k,'']));rows.value=[];field.value='';value.value=''}
function key(row:Template){return {template_id:row.id,template_version:row.version}}
function save() {
  if(!props.doc)return
  const source=props.doc
  void work(async()=>{
    const previous=templates.value.find(r=>r.id===target.value)
    if(target.value&&!previous)throw Error(tr('请重新选择模板。'))
    const result=await command('kb_save_template',{...lifecyclePayload(source),name:name.value,...(previous?key(previous):{})})
    notice.value=tr('已保存模板 {0} · v{1}',result.name,result.version)
    step.value='list';archived.value=false
    await list()
  })
}
function archive(row:Template){
  void work(async()=>{
    await command('kb_archive_template',{...key(row),expected_archived:row.archived,archived:!row.archived})
    await list()
  })
}
function use(saveDraft=false){
  const row=current.value
  if(!row)return
  void work(async()=>{
    const params={...key(row),values:values.value}
    if(saveDraft){
      const draft=await command('kb_use_template',{...params,title:title.value,search_enabled:search.value})
      emit('draft',draft)
    }else {
      const result=await previewQuery('kb_preview_template',params)
      preview.value=result.text+(result.truncated?'…':'')
    }
  })
}
function related(append=false) {
  const row=current.value
  if(!row)return
  void work(async()=>{
    if(!append){rows.value=[];hasNext.value=false;total.value=0}
    const params={template_id:row.id,offset:rows.value.length,limit:30}
    if(step.value==='pages') {
      const data=await previewQuery('kb_template_pages',{...params,field:field.value,value:value.value})
      rows.value.push(...data.items);total.value=data.total;hasNext.value=rows.value.length<data.total
    }else {
      const data=await previewQuery('kb_list_templates',{...params,library_id:props.libraryId})
      rows.value.push(...data.items);hasNext.value=data.has_more
    }
  })
}
onMounted(()=>void work(()=>list()))
</script>

<template>
  <Teleport to="body"><div class="modal-backdrop" @click.self="!busy&&emit('close')">
    <UiDialog class="block-dialog" :show-error="false" :aria-label="tr('空间模板')">
      <div class="modal-head">
        <UiButton v-if="step!=='list'" :disabled="busy" class="icon-button" :aria-label="tr('返回模板列表')" @click="back"><ArrowLeft :size="18"/></UiButton>
        <h2>{{step==='save'?tr('保存为模板'):current?.name||tr('空间模板')}}</h2>
        <UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭')" :disabled="busy" @click="emit('close')"><X :size="18"/></UiButton>
      </div>
      <div class="modal-body">
        <p v-if="notice" role="status" class="muted">{{notice}}</p>
        <p v-if="error" role="alert" class="inline-error">{{error}}</p>
        <template v-if="step==='save'">
          <p class="footnote">{{hint}}</p>
          <UiField><template #label>{{tr('保存方式')}}</template>
            <UiSelect v-model="target" :disabled="busy" :options="[{label:tr('新建模板'),value:''},...options]" @change="name=templates.find(t=>t.id===target)?.name||doc?.title.slice(0,100)||''"/>
          </UiField>
          <UiButton v-if="more" :disabled="busy" @click="work(()=>list(true))">{{tr('加载更多')}}</UiButton>
          <UiField><template #label>{{tr('模板名称')}}</template><UiInput v-model="name" maxlength="100" autofocus :disabled="busy"/></UiField>
          <small v-if="target" class="muted">{{tr('会增加一个版本。已有页面和草稿不会变更。')}}</small>
        </template>
        <template v-else-if="step==='list'">
          <div class="block-tabs">
            <UiButton :disabled="busy" :aria-pressed="!archived" @click="archived=false;work(()=>list())">{{tr('可用模板')}}</UiButton>
            <UiButton :disabled="busy" :aria-pressed="archived" @click="archived=true;work(()=>list())">{{tr('已归档')}}</UiButton>
          </div>
          <div class="block-list">
            <article v-for="row in templates" :key="row.id" class="template-list-row">
              <div class="block-row">
                <LayoutTemplate :size="18"/><div class="block-fill"><strong>{{row.name}}</strong>
                  <small>v{{row.version}} · {{row.variables.join(' / ')||tr('无变量')}}</small></div>
                <UiButton v-if="!archived" :disabled="busy" @click="reset(row);step='use'">{{tr('使用模板')}}</UiButton>
              </div>
              <div class="inline-actions">
                <UiButton class="text-button" :disabled="busy" @click="reset(row);step='pages';related()"><List :size="15"/>{{tr('页面汇总')}}</UiButton>
                <UiButton class="text-button" :disabled="busy" @click="reset(row);step='history';related()"><History :size="15"/>{{tr('版本')}}</UiButton>
                <UiButton class="text-button" :disabled="busy" @click="archive(row)"><RotateCcw v-if="archived" :size="15"/><Archive v-else :size="15"/>{{archived?tr('恢复'):tr('归档')}}</UiButton>
              </div>
            </article>
          </div>
          <p v-if="!templates.length&&!busy&&!error" class="empty">{{archived?tr('暂无归档模板。'):tr('打开一篇已发布的文章，选择“保存为模板”，即可在这里复用。')}}</p>
          <UiButton v-if="more" :disabled="busy" @click="work(()=>list(true))">{{tr('加载更多')}}</UiButton>
        </template>
        <template v-else-if="step==='use'&&current">
          <small class="muted">{{tr('使用模板')}} · v{{current.version}} · {{current.format}}</small>
          <UiField><template #label>{{tr('新文档标题')}}</template><UiInput v-model="title" autofocus maxlength="300" :disabled="busy"/></UiField>
          <UiField v-for="k in current.variables" :key="k"><template #label>{{k}}</template>
            <UiInput v-model="values[k]" required maxlength="300" :disabled="busy" @input="preview=''"/>
          </UiField>
          <UiCheckbox v-model="search" :disabled="busy">{{tr('发布后参与检索与 AI 读取')}}</UiCheckbox>
          <p v-if="preview" class="template-preview">{{preview}}</p>
        </template>
        <template v-else-if="current">
          <template v-if="step==='pages'">
            <strong>{{tr('页面汇总')}} · {{total}}</strong>
            <p class="footnote">{{tr('按创建草稿时填写的变量汇总，仅列已发布的页面。')}}</p>
            <form v-if="current.variables.length" class="block-query" @submit.prevent="related()">
              <UiSelect v-model="field" :aria-label="tr('模板变量')" :options="[{value:'',label:tr('全部')},...current.variables.map(k=>({label:k,value:k}))]"/>
              <UiInput v-model="value" :disabled="!field" :placeholder="tr('精确值')" :aria-label="tr('精确值')"/>
              <UiButton type="submit" :disabled="busy">{{tr('筛选')}}</UiButton>
            </form>
            <UiButton v-for="row in rows" :key="row.document_id" class="block-row block-select" @click="emit('open',row.document_id)">
              <div class="block-fill"><strong>{{row.title}}</strong><small>v{{row.version}} · {{Object.entries(row.properties).map(([k,v])=>k+' · '+v).join(' / ')}}</small></div><ArrowUpRight :size="16"/>
            </UiButton>
          </template>
          <template v-else>
            <strong>{{tr('版本记录')}}</strong>
            <div v-for="row in rows" :key="row.version" class="block-row">
              <strong>v{{row.version}}</strong><div class="block-fill">{{row.name}}<small>{{dateText(row.created_at)}} · {{row.variables.join(' / ')||tr('无变量')}}</small></div>
            </div>
          </template>
          <UiButton v-if="hasNext" :disabled="busy" @click="related(true)">{{tr('加载更多')}}</UiButton>
        </template>
        <p v-if="busy" role="status" class="muted">{{tr('正在读取…')}}</p>
      </div>
      <div v-if="step==='save'" class="modal-foot">
        <UiButton :disabled="busy" @click="back">{{tr('空间模板')}}</UiButton>
        <UiButton class="primary" :disabled="busy||!name.trim()" @click="save">{{target?tr('保存新版本'):tr('保存为模板')}}</UiButton>
      </div>
      <div v-if="step==='use'" class="modal-foot">
        <UiButton :disabled="busy||!canUse" @click="use()">{{tr('预览文字')}}</UiButton>
        <UiButton class="primary" :disabled="busy||!title.trim()||!canUse" @click="use(true)"><FilePenLine :size="16"/>{{tr('创建私人草稿')}}</UiButton>
      </div>
    </UiDialog>
  </div></Teleport>
</template>
