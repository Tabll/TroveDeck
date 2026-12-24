<script setup lang="ts">
import { tr, serviceText, toolLabel } from '../i18n.ts'
import { computed } from 'vue'
import { Check, ChevronDown, CircleAlert, CodeXml, ShieldCheck, X } from '@lucide/vue'
import { dateText } from '../api'
import { stateLabel } from '../assistant'
import { progressLabel } from '../assistantActivity'
import AssistantChangePreview from './AssistantChangePreview.vue'

const props = defineProps<{ block: any; disabled?: boolean }>()
defineEmits<{ decide: [block: any, allow: boolean] }>()
const pending = computed(() => props.block.state === 'pending')
const uncertain = computed(() => props.block.state === 'unknown')
const destructive = computed(() => props.block.name?.includes('purge'))
const explanation = computed(() => {
  const result = props.block.result
  return [result?.error, result?.reason, result?.notice, result?.message].find(value => typeof value === 'string')
})
</script>

<template>
  <section class="assistant-tool" :class="{ 'needs-approval': pending, 'needs-review': uncertain }"
    :aria-label="toolLabel(block.preview.label, block.name)" :role="uncertain ? 'alert' : undefined">
    <div v-if="pending || uncertain" class="assistant-tool-head">
      <CircleAlert v-if="uncertain" :size="19"/><ShieldCheck v-else :size="19"/>
      <strong>{{ toolLabel(block.preview.label, block.name) }}</strong>
      <span class="badge">{{ stateLabel[block.state] }}</span>
    </div>
    <p v-if="uncertain" class="inline-error">{{ tr('操作可能已经生效。请到对应服务核对结果，不要直接重复执行。') }}</p>
    <p v-if="block.preview.risk && (pending || uncertain || block.preview.approval)">{{ serviceText(block.preview.risk) }}</p>
    <ul v-if="block.preview.targets?.length" class="assistant-targets">
      <li v-for="target in block.preview.targets" :key="target.id">{{ target.title }} <small>{{ target.id }}</small></li>
    </ul>
    <p v-if="explanation" :class="{ 'inline-error': block.state === 'failed' }">{{ explanation }}</p>
    <p v-if="block.progress && block.state === 'executing'" role="status">{{ progressLabel(block.progress) }}</p>
    <AssistantChangePreview v-if="block.preview.diff" :diff="block.preview.diff"/>
    <div class="tool-identity"><CodeXml :size="14"/><code>{{ block.name }}</code></div>
    <details :open="pending && !block.preview.diff">
      <summary>{{ tr('调用参数') }}<ChevronDown :size="14"/></summary>
      <pre>{{ JSON.stringify(block.arguments, null, 2) }}</pre>
    </details>
    <details v-if="block.result != null">
      <summary>{{ tr('执行结果') }}<ChevronDown :size="14"/></summary>
      <pre>{{ JSON.stringify(block.result, null, 2) }}</pre>
    </details>
    <div v-if="pending" class="assistant-approval-actions">
      <small>{{ tr('仅本次有效') }}<template v-if="block.approval_expires_at"> {{ tr('· 截至 {0}', dateText(block.approval_expires_at)) }}</template></small>
      <UiButton type="button" :disabled="disabled" @click="$emit('decide', block, false)"><X :size="16"/>{{ tr('拒绝') }}</UiButton>
      <UiButton type="button" :class="destructive ? 'danger' : 'primary'" :disabled="disabled"
        @click="$emit('decide', block, true)"><Check :size="16"/>{{ destructive ? tr('允许彻底删除') : tr('允许一次') }}</UiButton>
    </div>
  </section>
</template>
