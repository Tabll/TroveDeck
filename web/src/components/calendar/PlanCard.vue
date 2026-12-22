<script setup lang="ts">
import { CalendarDays, ChevronRight, Repeat2 } from '@lucide/vue'
import { formatTimestamp } from '../../datetime'
defineProps<{ item: any }>()
defineEmits<{ open: [] }>()
</script>
<template><UiButton class="plan-card" :class="'tone-'+item.definition.color" @click="$emit('open')"><span class="plan-icon"><component :is="item.action_kind==='event'?CalendarDays:Repeat2" :size="21"/></span><span class="plan-card-main"><span class="plan-title">{{item.definition.title}}</span><span class="plan-meta">{{item.action_kind==='salary'?'每月预填工资':item.action_kind==='entry'?'自动记账':item.action_kind==='todo'?'自动待办':'手动日程'}} · {{item.paused?'已暂停':item.action_kind==='event'?'日程安排':item.next_run_at?'运行中':'已结束'}}</span><span class="plan-next">{{item.paused?(item.pause_reason||'恢复后按错过期次规则处理'):item.next_run_at?(item.action_kind==='salary'?'下次预填 ':'')+formatTimestamp(item.next_prefill_at||item.next_run_at,item.definition.timezone):'没有后续期次'}}</span></span><ChevronRight :size="17"/></UiButton></template>
