<script setup lang="ts">
import { ref } from 'vue'
import { ChevronDown } from '@lucide/vue'
import { subscriptions, total } from './scenarios'
const selected = ref('')
</script>

<template>
  <div class="ledger-result">
    <span class="subtle">2026 年 12 月 · 订阅支出</span>
    <h2>¥{{ total }}</h2>
    <div class="proportions" aria-hidden="true">
      <div v-for="item in subscriptions" :key="item.title" :style="{ flexGrow: item.share }"/>
    </div>
    <div v-for="item in subscriptions" :key="item.title" class="charge">
      <button :aria-expanded="selected === item.title" @click="selected = selected === item.title ? '' : item.title">
        <span class="swatch"/>{{ item.title }} <span class="subtle">{{ item.share }}%</span>
        <strong>¥{{ item.amount }}</strong><ChevronDown :size="15" class="twist"/>
      </button>
      <p v-if="selected === item.title">{{ item.date }} · {{ item.category }} · 个人账本 · 已入账</p>
    </div>
  </div>
</template>
