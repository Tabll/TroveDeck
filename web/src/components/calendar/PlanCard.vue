<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { CalendarDays, ChevronRight, Repeat2 } from '@lucide/vue'
import { formatTimestamp } from '../../datetime'
defineProps<{ item: any }>()
defineEmits<{ open: [] }>()
</script>
<template><UiButton class="plan-card" :class="'tone-'+item.definition.color" @click="$emit('open')"><span class="plan-icon"><component :is="item.action_kind==='event'?CalendarDays:Repeat2" :size="21"/></span><span class="plan-card-main"><span class="plan-title">{{item.definition.title}}</span><span class="plan-meta">{{item.action_kind==='salary'?tr('每月预填工资'):item.action_kind==='entry'?tr('自动记账'):item.action_kind==='todo'?tr('自动待办'):tr('手动日程')}} · {{item.paused?tr('已暂停'):item.action_kind==='event'?tr('日程安排'):item.next_run_at?tr('运行中'):tr('已结束')}}</span><span class="plan-next">{{item.paused?(item.pause_reason||tr('恢复后按错过期次规则处理')):item.next_run_at?(item.action_kind==='salary'?tr('下次预填 '):'')+formatTimestamp(item.next_prefill_at||item.next_run_at,item.definition.timezone):tr('没有后续期次')}}</span></span><ChevronRight :size="17"/></UiButton></template>
