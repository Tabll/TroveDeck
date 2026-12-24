<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, ref } from 'vue'
import { SearchCheck, X } from '@lucide/vue'
import { command, query } from '../api'
import { lifecyclePayload } from '../documentSelection'
import { parseLabels, type DocumentItem } from '../documentWorkspace'
const props=defineProps<{document:DocumentItem}>()
const emit=defineEmits<{close:[];saved:[doc:DocumentItem]}>()
const title=ref(props.document.title), labels=ref(props.document.labels.join('，')), parent=ref(props.document.parent_id)
const searchable=ref(props.document.search_enabled), busy=ref(false), error=ref(''), locating=ref(false), term=ref('')
const options=ref<{value:string|null;label:string}[]>([]), currentParent=ref<{value:string;label:string}|null>(null)
const canSave=computed(()=>title.value.trim()&&parseLabels(labels.value).length<=12&&!busy.value)
async function locate() {
  locating.value=true;error.value=''
  try {
    const data=await query('kb_list_documents',{library_id:props.document.library_id,query:term.value,sort:'title',limit:100})
    options.value=[{value:null,label:tr('空间顶层')}, ...(currentParent.value?[currentParent.value]:[]), ...data.items.filter((d:DocumentItem)=>d.id!==props.document.id&&d.id!==currentParent.value?.value).map((d:DocumentItem)=>({value:d.id,label:d.title}))]
  } catch(e) {error.value=e instanceof Error?e.message:tr('读取失败')} finally{locating.value=false}
}
onMounted(async()=>{
  try { const data=await query('kb_document_navigation',{document_id:props.document.id});const p=data.ancestors.at(-1);if(p)currentParent.value={value:p.id,label:p.title} } catch { /* The list retry remains available. */ }
  await locate()
})
async function save() {
  if(!canSave.value)return;busy.value=true;error.value=''
  try {const doc=await command('kb_update_document',{...lifecyclePayload(props.document),title:title.value,labels:parseLabels(labels.value),parent_id:parent.value,search_enabled:searchable.value});emit('saved',doc);emit('close')}
  catch(e){error.value=e instanceof Error?e.message:tr('保存失败')}finally{busy.value=false}
}
</script>
<template>
  <div class="modal-backdrop" @click.self="!busy&&$emit('close')"><UiDialog as="form" class="document-settings-dialog" :aria-label="tr('文档设置')" @submit.prevent="save">
    <div class="modal-head"><h2>{{ tr('文档设置') }}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭文档设置')" :disabled="busy" @click="$emit('close')"><X :size="20"/></UiButton></div>
    <div class="modal-body"><UiField :label="tr('文档标题')"><template #label>{{ tr('文档标题') }}</template><UiInput v-model="title" required maxlength="300" :disabled="busy"/></UiField>
      <UiField><template #label>{{ tr('上级页面') }}</template><UiSelect v-model="parent" :options="options" :disabled="busy||locating" :aria-label="tr('上级页面')"/></UiField>
      <div class="document-parent-find"><UiInput v-model="term" :placeholder="tr('按标题定位其他上级页面')" :aria-label="tr('查找上级页面')" :disabled="busy" @keydown.enter.prevent="locate"/><UiButton type="button" :disabled="busy||locating" @click="locate">{{ tr('查找') }}</UiButton></div>
      <UiField><template #label>{{ tr('标签') }} <span class="muted">{{ tr('用逗号分隔') }}</span></template><UiInput v-model="labels" :placeholder="tr('如：项目、产品、会议')" maxlength="396" :disabled="busy"/></UiField>
      <section class="document-policy-card"><div><SearchCheck :size="19"/><strong>{{ tr('检索与 AI') }}</strong></div><UiCheckbox v-model="searchable" :disabled="busy">{{ tr('参与全文检索与 AI 读取') }}</UiCheckbox><p>{{ tr('关闭后可继续在空间中阅读、编辑和按标题定位；正文不参与全文搜索，也不会交给检索模型或 AI 工具。重新开启时会在后台重建索引。') }}</p><small>{{ tr('此设置独立应用于当前文档，不连带修改子页面。') }}</small></section>
      <p v-if="error" role="alert" class="inline-error">{{error}}</p>
    </div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="$emit('close')">{{ tr('取消') }}</UiButton><UiButton type="submit" class="primary" :disabled="!canSave">{{busy?tr('正在保存…'):tr('保存设置')}}</UiButton></div>
  </UiDialog></div>
</template>
