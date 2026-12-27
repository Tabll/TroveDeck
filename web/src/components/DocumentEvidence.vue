<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Link2 } from '@lucide/vue'
import { tr } from '../i18n.ts'
import { freshnessLabel, type EvidencePage } from '../documentSearch'
import { sourceLocation } from '../assistantResults'

const props = defineProps<{ evidence: EvidencePage }>()
defineEmits<{ copy: []; current: [] }>()
const context = ref(false), heading = ref<HTMLElement>()
const parts = computed(() => context.value ? props.evidence.items : [props.evidence.selected])
onMounted(() => heading.value?.focus({ preventScroll: true }))
</script>
<template>
  <section class="evidence-preview" :aria-label="tr('固定证据')">
    <h2 ref="heading" tabindex="-1">{{tr('固定证据')}} <small>{{freshnessLabel(evidence.selected)}}</small></h2>
    <section v-for="part in parts" :key="part.chunk_id" :class="{ 'is-selected': part.chunk_id===evidence.selected.chunk_id }">
      <div class="evidence-location">
        <strong>{{part.chunk_id===evidence.selected.chunk_id?tr('命中片段'):tr('相邻片段')}}</strong>
        {{sourceLocation(part.location)}}
      </div>
      <p>{{part.text}}</p>
    </section>
    <div class="inline-actions">
      <UiButton v-if="evidence.items.length>1" class="text-button" :aria-expanded="context" @click="context=!context">{{context?tr('收起上下文'):tr('查看上下文')}}</UiButton>
      <UiButton class="text-button" @click="$emit('copy')"><Link2 :size="14"/>{{tr('复制证据链接')}}</UiButton>
      <UiButton class="text-button" @click="$emit('current')">{{tr('打开当前文档')}}</UiButton>
    </div>
  </section>
</template>
