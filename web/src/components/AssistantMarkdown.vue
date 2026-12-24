<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onBeforeUnmount, ref } from 'vue'
import { assistantMarkdown } from '../assistantMarkdown'
import { api } from '../api'
import UiPopover from './ui/UiPopover.vue'
const props = defineProps<{text:string;sources?:any[]}>()
const emit=defineEmits<{source:[id:string]}>()
const html = computed(()=>assistantMarkdown(props.text,props.sources))
const anchor=ref<HTMLElement>(),preview=ref<any>(null),error=ref(''),open=ref(false)
let timer:ReturnType<typeof setTimeout>|undefined,generation=0
function close(){clearTimeout(timer);open.value=false;generation++}
function link(event:Event){return (event.target as HTMLElement).closest<HTMLElement>('a[data-source-id]')}
function click(event:MouseEvent){const target=link(event);if(target){event.preventDefault();close();emit('source',target.dataset.sourceId!)}}
function hover(event:Event){const target=link(event);if(!target||anchor.value===target&&open.value)return;close();const current=generation;anchor.value=target;preview.value=null;error.value='';timer=setTimeout(async()=>{open.value=true;try{const data=await api('assistant/sources/'+target.dataset.sourceId);if(current===generation)preview.value=data}catch(e:any){if(current===generation)error.value=e.message}},350)}
function leave(event:MouseEvent){if(anchor.value?.contains(event.relatedTarget as Node|null))return;close()}
onBeforeUnmount(close)
</script>
<template><div class="assistant-markdown" @click="click" @mouseover="hover" @mouseout="leave" @focusin="hover" @focusout="close" v-html="html"/><UiPopover :open="open" :anchor="anchor" :width="340" @close="close"><div class="assistant-citation-preview"><template v-if="preview"><strong>{{preview.title}}</strong><p>{{preview.text.slice(0,320)}}{{preview.text.length>320?'…':''}}</p><small>{{ tr('{0}点击引用查看上下文', preview.historical?tr('历史版本 · '):'') }}</small></template><p v-else>{{error||tr('正在核对引用…')}}</p></div></UiPopover></template>
