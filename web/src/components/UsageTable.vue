<script setup lang="ts">
import { tr } from '../i18n.ts'
import { dateText } from '../api'
import { quantity, usageLabels } from '../membership'
defineProps<{items:any[];admin?:boolean}>()
defineEmits<{reconcile:[row:any]}>()
</script>
<template>
 <div v-if="!items.length" class="empty"><h3>{{ tr('还没有模型用量记录') }}</h3><p>{{ tr('智能助手和云端检索的调用会显示在这里。') }}</p></div>
 <div v-for="row in items" :key="row.id" class="usage-entry"><div><strong>{{row.model}}</strong><p class="row-meta">{{row.source==='assistant'?tr('智能助手'):tr('云端检索')}} · {{dateText(row.created_at)}}</p><details v-if="Object.keys(row.usage||{}).length"><summary>{{ tr('用量明细') }}</summary><div class="usage-details"><span v-for="field in [{key:'input_tokens',name:tr('输入')},{key:'output_tokens',name:tr('输出')},{key:'cache_read_tokens',name:tr('缓存读')},{key:'cache_write_tokens',name:tr('缓存写')},{key:'reasoning_tokens',name:tr('推理')}]" :key="field.key">{{field.name}} {{row.usage[field.key]==null?tr('未报告'):quantity(row.usage[field.key])}}</span></div><small class="muted">{{ tr('缓存和推理为输入 / 输出的组成部分，不重复计入总额。') }}</small></details></div><div class="usage-entry-total"><strong>{{quantity(row.charged_tokens)}} <small>Token</small></strong><span :class="['badge',{'warning':row.state==='unknown'}]">{{usageLabels[row.state]}}</span><UiButton v-if="admin&&(row.state==='unknown'||row.state==='reserved')" @click="$emit('reconcile',row)">{{ tr('核对') }}</UiButton></div></div>
</template>
