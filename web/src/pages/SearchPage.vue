<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowUpRight, Search } from '@lucide/vue'
import { moneyText, query } from '../api'
const props = defineProps<{ compact?: boolean }>()
defineEmits<{ select: [] }>()
const route = useRoute(), text = ref(props.compact ? '' : String(route.query.q || '')), busy = ref(false), searched = ref(false)
const groups = ref<any[]>([])
let generation = 0
async function search() {
  if (!text.value.trim()) { groups.value = []; searched.value = false; return }
  busy.value = true
  const current = ++generation, term = text.value.trim()
  const definitions = [
    { title: '文档资料', page: 'knowledge', action: 'kb_search', params: { query: term, top_k: 5 } },
    { title: '待办事项', page: 'todos', action: 'todo_list_items', params: { query: term, limit: 5 } },
    { title: '账本交易', page: 'finance', action: 'finance_list_transactions', params: { query: term, limit: 5 } },
    { title: '凭据目录', page: 'secrets', action: 'secrets_find_entries', params: { query: term, limit: 5 } },
  ]
  const results = await Promise.allSettled(definitions.map(x => query(x.action, x.params)))
  if (current !== generation) return
  groups.value = definitions.map((definition, i) => {
    const result = results[i]
    return { ...definition, q: term, ...(result.status === 'fulfilled' ? result.value : { items: [], error: result.reason.message }) }
  })
  searched.value = true; busy.value = false
}
function destination(group: any, item: any) {
  return { path: '/' + group.page, query: { id: item.document_id || item.id, ...(item.revision ? { revision: item.revision } : {}) } }
}
onMounted(() => { if (text.value) search() })
</script>
<template>
  <div v-if="!compact" class="page-heading"><div><h1>全局搜索</h1></div></div>
  <form class="toolbar" @submit.prevent="search"><div class="search-field"><Search :size="18"/><UiInput v-model="text" aria-label="全局搜索关键词" placeholder="输入关键词或资料中的问题" maxlength="500" autofocus/></div><UiButton class="primary" :disabled="busy||!text.trim()">{{busy?'正在查找…':'搜索全部模块'}}</UiButton></form>
  <p class="footnote">每组最多显示 5 项。账本和待办按文字精确查找；凭据只搜索目录，不读取密码。金额汇总请进入账本查看。</p>
  <div v-if="!searched&&!busy" class="empty"><Search :size="32"/><h3>从一个关键词开始</h3><p>例如资料主题、待办标题、商家或凭据名称。</p></div>
  <div v-if="searched" class="grid-two">
    <section v-for="group in groups" :key="group.page" class="panel">
      <div class="panel-head"><h2>{{group.title}}<span v-if="group.total!==undefined" class="count">{{group.total}} 项</span></h2><RouterLink :to="{path:'/'+group.page,query:{q:group.q,...(group.page==='finance'?{book:'all'}:{})}}" class="muted" @click="$emit('select')">进入模块 →</RouterLink></div>
      <p v-if="group.error" class="inline-error panel-body" role="alert">{{group.error}}</p>
      <p v-else-if="!group.items.length" class="empty">{{group.page==='knowledge'?'暂无匹配证据，请检查关键词和索引状态。':'没有匹配记录。'}}</p>
      <p v-if="group.notice" class="footnote panel-body">{{group.notice}}</p>
      <RouterLink v-for="item in group.items" :key="item.chunk_id||item.id" :to="destination(group,item)" class="row row-click" @click="$emit('select')">
        <div class="row-main"><div class="row-title">{{item.title||item.name||item.merchant||item.category||'待补全记录'}}</div><div class="row-meta">{{group.page==='finance'?(item.business_date||'日期待补充')+' · '+(item.amount?moneyText(item.amount,item.currency):'金额待补充'):group.page==='secrets'?(item.category||'未分类'):group.page==='todos'?item.description:item.text?.slice(0,150)}}</div></div><ArrowUpRight :size="16"/>
      </RouterLink>
    </section>
  </div>
</template>
