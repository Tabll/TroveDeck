<script setup lang="ts">
import { ArrowUpRight, BookOpen, Check, Copy, FileText } from '@lucide/vue'
import { days, sources, type Source } from './scenarios'
import { useCopy } from './useCopy'
import cover from './kyoto.jpg'

defineProps<{ compact?: boolean }>()
defineEmits<{ open: []; source: [item: Source] }>()
const { copy, copied, failed } = useCopy()
</script>

<template>
  <button v-if="compact" class="cover" @click="$emit('open')" aria-label="查看京都冬日三日行的完整行程">
    <img :src="cover" alt="" />
    <span class="cover-type"><FileText :size="14"/>行程草稿</span>
    <strong>京都冬日三日行</strong>
    <span class="cover-date">2027 年 1 月 15 日至 17 日</span>
    <span class="open-cover"><ArrowUpRight :size="17"/></span>
  </button>
  <article v-else class="itinerary">
    <img :src="cover" alt="雪后的京都塔影和晨日，行程插画" />
    <div class="itinerary-body">
      <div class="itinerary-heading">
        <div><span class="subtle">行程草稿 · 3 天 2 晚</span><h2>京都冬日三日行</h2></div>
        <button class="icon-btn" :aria-label="copied ? '已复制行程' : '复制完整行程'" title="复制完整行程"
          @click="copy(days.map(item => [item.date, item.title, item.route, item.body].join(' ')).join('\n'))">
          <Check v-if="copied" :size="17"/><Copy v-else :size="17"/>
        </button>
      </div>
      <p v-if="failed" role="status">复制未完成，请选择文字复制。</p>
      <section v-for="(day, index) of days" :key="day.date" class="day">
        <div class="day-index">0{{ index + 1 }}</div>
        <div>
          <h3>{{ day.title }} <time>{{ day.date }}</time></h3>
          <p class="day-route">{{ day.route }}</p>
          <p>{{ day.body }}</p>
          <button class="reference-link" @click="$emit('source', sources[day.source]!)">
            <BookOpen :size="14"/>{{ sources[day.source]!.title }}
          </button>
        </div>
      </section>
    </div>
  </article>
</template>
