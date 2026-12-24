<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, ref } from 'vue'
import { Check, FileText, Upload, X } from '@lucide/vue'
import { api } from '../api'
const props=defineProps<{files:File[];library:string;libraryName:string;parent?:string|null}>()
const emit=defineEmits<{close:[];saved:[]}>()
const searchable=ref(true), busy=ref(false), error=ref(''), started=ref(false)
const rows=ref(props.files.map(file=>({file,key:crypto.randomUUID(),done:false})))
const complete=computed(()=>rows.value.every(row=>row.done))
async function upload() {
  if(busy.value||complete.value)return;busy.value=true;started.value=true;error.value=''
  try {for(const row of rows.value){if(row.done)continue;const form=new FormData();form.append('file',row.file);form.append('search_enabled',String(searchable.value));if(props.parent)form.append('parent_id',props.parent);await api('libraries/'+props.library+'/upload',{method:'POST',body:form,headers:{'Idempotency-Key':row.key}});row.done=true}emit('saved')}
  catch(e){error.value=e instanceof Error?e.message:tr('上传失败')}finally{busy.value=false}
}
function close(){if(busy.value)return;if(rows.value.some(row=>row.done))emit('saved');emit('close')}
</script>
<template><div class="modal-backdrop" @click.self="close"><UiDialog as="form" class="document-upload-dialog" :aria-label="tr('上传文档')" @submit.prevent="upload"><div class="modal-head"><h2><Upload :size="19"/>{{ tr('上传文档') }}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭上传')" :disabled="busy" @click="close"><X :size="20"/></UiButton></div><div class="modal-body"><p class="muted">{{ tr('保存到 {0}{1}。单个文件最大 50 MiB。', libraryName, parent?tr(' · 当前页面下'):'') }}</p><ul class="document-upload-files"><li v-for="row in rows" :key="row.key"><FileText :size="17"/><span>{{row.file.name}}<small>{{(row.file.size/1024).toFixed(1)}} KB</small></span><Check v-if="row.done" :size="18" :aria-label="tr('已保存')"/></li></ul><UiCheckbox v-model="searchable" :disabled="started">{{ tr('参与全文检索与 AI 读取') }}</UiCheckbox><p class="muted">{{ tr('关闭后仅在本地解析供阅读，不向检索模型发送正文或图片。之后可随时在文档设置中调整。') }}</p><p v-if="error" class="inline-error" role="alert">{{ tr('{0} 已成功保存的文档会保留，重试仅处理未完成项。', error) }}</p></div><div class="modal-foot"><UiButton type="button" :disabled="busy" @click="close">{{complete?tr('完成'):tr('取消')}}</UiButton><UiButton v-if="!complete" type="submit" class="primary" :disabled="busy">{{busy?tr('正在上传…'):error?tr('重试未完成项'):tr('上传并保存')}}</UiButton></div></UiDialog></div></template>
