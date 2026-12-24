<script setup lang="ts">
import { tr } from '../i18n.ts'
import { metricLabels, tokenText } from '../assistant'
import { dateText } from '../api'
defineProps<{items:any[]}>()
</script>
<template><details class="assistant-usage"><summary>{{ tr('Token 用量 · {0} 次模型调用', items.length) }}</summary><p class="footnote">{{ tr('按供应商实际报告记录；未提供的指标留空，不推算为零。缓存读写属于输入，思考属于输出，请勿重复相加。') }}</p><div v-for="item in items" :key="item.id" class="assistant-usage-row"><strong>{{item.model}} · {{item.purpose==='capability'?tr('能力测试'):item.purpose==='context'?tr('上下文整理'):item.purpose==='memory'?tr('记忆建议'):tr('回答 · 第 {0} 轮', item.round)}}</strong><small>{{dateText(item.created_at)}} · {{item.complete?tr('报告完整'):tr('报告不完整或执行中断')}}</small><dl><div v-for="(label,key) in metricLabels" :key="key"><dt>{{label}}</dt><dd>{{tokenText(item[key])}}</dd></div></dl><details v-if="item.reservation?.estimated"><summary>{{ tr('本次预占估算 {0}', tokenText(item.reservation.total_tokens)) }}</summary><p class="footnote">{{ tr('文字和工具 {0} · {1} 张图片 {2} · 输出预留 {3}。{4}', tokenText(item.reservation.text_tool_tokens), item.reservation.image_count, tokenText(item.reservation.image_tokens), tokenText(item.reservation.output_tokens), item.reservation.notice) }}</p></details><details><summary>{{ tr('供应商原始用量字段') }}</summary><pre>{{JSON.stringify(item.raw_usage,null,2)}}</pre></details></div></details></template>
