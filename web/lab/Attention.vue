<script setup lang="ts">
import { computed } from 'vue'
import { ArrowRight, CalendarPlus, Check, ChevronDown, CircleAlert, CircleCheck,
  Clock3, ListPlus, ShieldCheck, X } from '@lucide/vue'
import { formatTimestamp } from '../src/datetime'
import type { Decision, Frame } from './replay'
import type { Story } from './scenarios'

const props = defineProps<{ frame: Frame; story: Story; expiresAt: number }>()
const emit = defineEmits<{ decide: [choice: Decision]; todos: []; retry: [] }>()
const expires = computed(() => props.expiresAt && formatTimestamp(new Date(props.expiresAt).toISOString()))
const executing = computed(() => props.frame.phase === 'executing')
const proposal = computed(() => executing.value
  ? props.frame.tools.find(item => item.preview.approval && item.state === 'executing')
  : props.frame.attention?.state === 'pending' ? props.frame.attention : undefined)
const messages = {
  failed: '读取超时，本轮没有写入。可以重新读取示例资料。',
  denied: '已拒绝。没有执行这次写入。',
  expired: '确认已过期，未执行。如需写入，请重新发起。',
  canceled: '已停止。已收到的内容保留在上方，没有执行写入。',
}
</script>

<template>
  <section v-if="proposal && story.proposal" class="approval" :aria-busy="executing"
    :class="{ external: story.id === 'share' }" aria-label="单次操作确认">
    <div class="proposal">
      <div class="proposal-icon">
        <CalendarPlus v-if="story.id === 'share'" :size="21"/>
        <ListPlus v-else :size="21"/>
      </div>
      <div class="proposal-main">
        <div class="proposal-heading">
          <strong>{{ story.proposal.label }}</strong>
          <span class="approval-status"><ShieldCheck :size="14"/>{{ executing ? '已允许一次' : '等待确认' }}</span>
        </div>
        <div class="proposal-text">{{ story.proposal.title }}</div>
        <div class="proposal-detail">{{ story.proposal.target }} · {{ story.proposal.detail }}</div>
      </div>
    </div>
    <p class="risk">{{ story.proposal.risk }}</p>
    <div class="decision">
      <details class="parameters">
        <summary>调用详情<ChevronDown :size="14"/></summary>
        <div><code>{{ proposal.name }}</code>
          <pre>{{ JSON.stringify(proposal.arguments, null, 2) }}</pre>
          <p v-if="!executing">仅本次有效，确认截止于 {{ expires }}（北京时间）。</p>
        </div>
      </details>
      <div class="choices">
        <button class="secondary" :disabled="executing" @click="emit('decide', 'deny')">拒绝</button>
        <button class="primary" :disabled="executing" @click="emit('decide', 'allow')">
          <Check :size="15" :stroke-width="2.2"/>{{ executing ? '执行中…' : '允许一次' }}
        </button>
      </div>
    </div>
  </section>
  <section v-else-if="frame.attention?.state === 'unknown'" class="attention-warning" role="alert">
    <CircleAlert :size="20"/>
    <div>
      <strong>结果待核对</strong>
      <p>外部日历没有返回确认，日程可能已创建。请在「同行日历」核对 2027-01-16 的「岚山一日」，避免重复添加。</p>
      <details class="parameters">
        <summary>查看本次调用<ChevronDown :size="14"/></summary>
        <code>{{ frame.attention.name }}</code>
        <pre>{{ JSON.stringify(frame.attention.arguments, null, 2) }}</pre>
      </details>
    </div>
  </section>
  <div v-else-if="frame.phase === 'completed' && story.id === 'kyoto'" class="receipt">
    <CircleCheck :size="18"/>已添加到「旅行准备」
    <button @click="emit('todos')">查看待办<ArrowRight :size="14"/></button>
  </div>
  <div v-else-if="frame.phase === 'denied' || frame.phase === 'expired' || frame.phase === 'failed'
    || frame.phase === 'canceled'" class="receipt subdued" :class="{ problem: frame.phase === 'failed' }">
    <CircleAlert v-if="frame.phase === 'failed'" :size="18"/>
    <Clock3 v-else-if="frame.phase === 'expired'" :size="18"/>
    <X v-else :size="16"/>
    <span>{{ messages[frame.phase] }}</span>
    <button v-if="frame.phase === 'failed'" @click="emit('retry')">重试读取</button>
  </div>
</template>
