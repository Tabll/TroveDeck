<script setup lang="ts">
import { tr } from '../i18n.ts'
import { onMounted, ref } from 'vue'
import { Paperclip, RefreshCw } from '@lucide/vue'
import { api, attempt } from '../api'
import { bytes } from '../membership'
const data=ref<any>(null),error=ref(''),busy=ref(false)
async function load(){try{data.value=await api('assistant/attachments');error.value=''}catch(e:any){error.value=e.message}}
async function remove(id:string){busy.value=true;await attempt(async()=>{await api('assistant/images/'+id,{method:'DELETE'});await load()},tr('草稿已移除，额度已释放。'));busy.value=false}
onMounted(load)
</script>
<template><section id="assistant-attachments" class="panel"><div class="panel-head"><h2><Paperclip :size="18" aria-hidden="true"/>{{ tr('助手附件空间') }}</h2><UiButton @click="load"><RefreshCw :size="16" aria-hidden="true"/>{{ tr('刷新') }}</UiButton></div><div class="panel-body form-stack"><p v-if="error" class="inline-error">{{error}}</p><template v-if="data"><h3>{{bytes(data.bytes)}} <span class="muted">/ {{bytes(data.limit)}}</span></h3><p class="footnote">{{ tr('{0} 张图片，含 {1} 张未发送草稿。归档对话仍占空间；在助手对话记录中彻底删除已归档对话后释放。草稿保留 24 小时，过期后不占额度，可在此移除或下次上传时自动清理。', data.count, data.drafts) }}</p><div v-for="item in data.draft_items" :key="item.id" class="row"><div class="row-main"><strong>{{item.name}}</strong><p class="footnote">{{bytes(item.size)}} · {{item.expired?tr('已过期'):tr('未发送')}}</p></div><UiButton :disabled="busy" @click="remove(item.id)">{{ tr('移除草稿') }}</UiButton></div><p v-if="!data.draft_items.length" class="muted">{{ tr('没有待清理的草稿。') }}</p></template><p v-else-if="!error">{{ tr('正在读取附件空间…') }}</p></div></section></template>
