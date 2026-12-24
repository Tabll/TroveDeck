<script setup lang="ts">
import { tr } from '../i18n.ts'
import { ChevronRight, FileText, Plus, SearchX } from '@lucide/vue'
import type { DocumentItem } from '../documentWorkspace'
defineProps<{nodes:DocumentItem[]; expanded:Set<string>; cache:Record<string,{items:DocumentItem[];total:number;pending?:boolean;error?:string}>; selected?:string}>()
defineEmits<{toggle:[id:string];open:[doc:DocumentItem];create:[doc:DocumentItem];more:[id:string]}>()
</script>
<template>
  <ul class="document-tree-branch">
    <li v-for="node in nodes" :key="node.id">
      <div class="document-tree-row" :class="{'is-current':selected===node.id}">
        <UiButton v-if="node.children_count" class="tree-expander icon-button" :aria-label="(expanded.has(node.id)?tr('收起 '):tr('展开 '))+node.title" :aria-expanded="expanded.has(node.id)" @click="$emit('toggle',node.id)"><ChevronRight :size="14" :class="{'is-expanded':expanded.has(node.id)}"/></UiButton><span v-else class="tree-spacer"/>
        <UiButton class="tree-page" :aria-current="selected===node.id?'page':undefined" @click="$emit('open',node)"><FileText :size="15"/><span>{{node.title}}</span><SearchX v-if="!node.search_enabled" class="tree-private" :size="12" :aria-label="tr('仅阅读')"/></UiButton>
        <UiButton class="tree-add icon-button" :aria-label="tr('在 {0} 下新建页面', node.title)" @click="$emit('create',node)"><Plus :size="14"/></UiButton>
      </div>
      <template v-if="expanded.has(node.id)">
        <p v-if="cache[node.id]?.pending&&!cache[node.id]?.items.length" class="tree-feedback" role="status">{{ tr('正在读取…') }}</p>
        <UiButton v-if="cache[node.id]?.error" class="tree-feedback text-button" @click="$emit('more',node.id)">{{ tr('读取失败，点击重试') }}</UiButton>
        <DocumentTreeBranch v-if="cache[node.id]?.items.length" :nodes="cache[node.id]!.items" :expanded="expanded" :cache="cache" :selected="selected" @toggle="$emit('toggle',$event)" @open="$emit('open',$event)" @create="$emit('create',$event)" @more="$emit('more',$event)"/>
        <UiButton v-if="cache[node.id]&&cache[node.id]!.items.length<cache[node.id]!.total" class="tree-feedback text-button" :disabled="cache[node.id]!.pending" @click="$emit('more',node.id)">{{ tr('显示更多页面') }}</UiButton>
      </template>
    </li>
  </ul>
</template>
