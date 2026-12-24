<script setup lang="ts">
import { tr } from '../i18n.ts'
import { ref, watch } from 'vue'
import { query } from '../api'
const props = defineProps<{kind:string,id:string}>(), items=ref<any[]>([]), error=ref('')
let sequence=0
watch(() => [props.kind,props.id],async()=>{
  const current=++sequence;items.value=[];error.value=''
  try { const data=await query('link_references',{target_type:props.kind,target_id:props.id});if(current===sequence)items.value=data.items }
  catch(e:any){if(current===sequence)error.value=e.message}
},{immediate:true})
</script>
<template><div class="section-divider"/><h3>{{ tr('相关事项') }}</h3><p v-if="error" class="inline-error">{{error}}</p><p v-else-if="!items.length" class="footnote">{{ tr('暂无关联事项。') }}</p><div class="form-stack"><RouterLink v-for="item in items" :key="item.page+item.id" :to="'/'+item.page+'?id='+item.id" class="button-link">{{item.kind}} · {{item.title}} →</RouterLink></div></template>
