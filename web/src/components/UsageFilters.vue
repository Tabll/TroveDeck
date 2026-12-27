<script setup lang="ts">
import { ref, useId } from 'vue'
import { ChevronDown, ListFilter } from '@lucide/vue'
import { tr } from '../i18n'

const props = defineProps<{
  admin?: boolean
  speech?: boolean
  applied: number
  pending: boolean
  apply: () => Promise<boolean>
}>()
const emit = defineEmits<{ clear: [] }>()
const id = useId()
const expanded = ref(false)
const toggle = ref<{ $el: HTMLButtonElement } | null>(null)
const form = ref<HTMLFormElement | null>(null)

async function submit(clear = false) {
  const submittedHere = form.value?.contains(document.activeElement)
  if (clear) emit('clear')
  // Keep the fields accessible for correction on failure. A wider panel always shows them.
  if (!await props.apply() || !expanded.value) return
  const button = toggle.value?.$el
  if (!button?.offsetWidth) return
  expanded.value = false
  if (submittedHere && (document.activeElement === document.body || form.value?.contains(document.activeElement))) {
    button.focus({ preventScroll: true })
    button.scrollIntoView({ block: 'nearest' })
  }
}
</script>

<template>
  <UiButton v-if="!admin" ref="toggle" type="button" class="usage-filter-toggle" :aria-controls="id"
    :aria-expanded="expanded" @click="expanded = !expanded">
    <ListFilter :size="17" aria-hidden="true"/>{{ tr('筛选条件') }}
    <span v-if="applied" class="badge">{{ tr('已应用 {0} 项', applied) }}</span>
    <ChevronDown :size="16" aria-hidden="true"/>
  </UiButton>
  <form :id="id" ref="form" class="panel-body web-usage-filters" :class="{ 'speech-usage-filters': speech }"
    @submit.prevent="submit()">
    <slot/>
    <div class="usage-filter-actions">
      <UiButton type="submit" :disabled="pending" :class="{ primary: !admin }">{{ tr('筛选') }}</UiButton>
      <UiButton type="button" :disabled="pending" @click="submit(true)">{{ tr('清除') }}</UiButton>
    </div>
  </form>
</template>

<style scoped>
.usage-filter-actions { display: contents }
.usage-filter-toggle { display: none }
</style>
