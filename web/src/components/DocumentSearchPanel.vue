<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowUpRight, ChevronDown, FileText, Search, X } from '@lucide/vue'
import { query } from '../api'
import { tr } from '../i18n.ts'
import { sourceLocation } from '../assistantResults'
import {
  coverageNotices, freshnessLabel, groupEvidence, matchLabel, searchOptions, searchRequest, searchRoute,
  type SearchResult, type NavigationMatch,
} from '../documentSearch'

const props = defineProps<{ library: string; labels: string[]; spaces: { id: string; name: string }[] }>()
const emit = defineEmits<{ open: [id: string, revision?: string, chunk?: string] }>()
const route = useRoute(), router = useRouter()
const options = ref(searchOptions(route.query))
const result = ref<SearchResult>(), error = ref(''), pending = ref(false)
const groups = computed(() => groupEvidence(result.value?.items || []))
const titles = computed(() => result.value?.title_matches || [])
const messages = computed(() => result.value ? coverageNotices(result.value) : [])
const mode = computed(() => {
  if (options.value.intent === 'title') return tr('仅标题')
  if (result.value?.mode === 'hybrid') return tr('混合检索')
  if (result.value?.mode === 'semantic') return tr('语义检索')
  return tr('原词匹配')
})
const expanded = ref<string[]>([])
const category = computed(() => [
  { value: '', label: tr('全部格式') }, { value: 'html', label: tr('页面') }, { value: 'md', label: 'Markdown' },
  { value: 'txt', label: tr('文本') }, { value: 'pdf', label: 'PDF' }, { value: 'docx', label: 'Word' },
  { value: 'pptx', label: 'PowerPoint' }, { value: 'sheet', label: 'Excel / CSV' },
  { value: 'image', label: tr('图片') }, { value: 'code', label: tr('代码与配置') },
])
const labelOptions = computed(() => [
  { value: '', label: tr('全部标签') }, ...props.labels.map(label => ({ value: label, label })),
])
const spaceName = (hit: NavigationMatch) => props.spaces.find(item => item.id === hit.library_id)?.name
let generation = 0
function reset() {
  generation++
  pending.value = false
  error.value = ''
  result.value = undefined
  expanded.value = []
}

function toggle(id: string) {
  expanded.value = expanded.value.includes(id) ? expanded.value.filter(key => key !== id) : [...expanded.value, id]
}

async function run() {
  reset()
  if (!options.value.term.trim()) return
  const epoch = generation
  pending.value = true
  const { action, params } = searchRequest(props.library, options.value)
  try {
    const data = await query(action, params)
    if (epoch !== generation) return
    result.value = action === 'kb_list_documents'
      ? { items: [], total: data.total, title_matches: data.items.map((d: any) => ({ document_id: d.id, title: d.title, library_id: d.library_id })) }
      : data
  } catch (e) {
    if (epoch === generation) error.value = e instanceof Error ? e.message : tr('搜索失败，请重试')
  } finally {
    if (epoch === generation) pending.value = false
  }
}

function submit(page = 1) {
  const to = { path: '/knowledge', query: searchRoute(props.library, { ...options.value, page }) }
  if (router.resolve(to).fullPath === route.fullPath) void run()
  else void router.push(to)
}

watch(options, reset, { deep: true, flush: 'sync' })
onMounted(run)
onUnmounted(reset)
defineExpose({ refresh: () => submit(options.value.page) })
</script>

<template>
  <form class="evidence-search" @submit.prevent="submit()">
    <div class="document-filter-bar">
      <div class="document-title-search">
        <Search :size="17"/>
        <UiInput v-model="options.term" :maxlength="options.intent==='title'?300:1000" :aria-label="tr('搜索文档正文')"
          :placeholder="options.intent==='title'?tr('按标题查找文档…'):tr('输入想了解的问题或正文关键词…')"/>
      </div>
      <UiButton class="primary" type="submit" :disabled="pending || !options.term.trim()">{{tr('搜索')}}</UiButton>
    </div>
    <div class="evidence-filters">
      <UiSelect v-model="options.intent" :aria-label="tr('查找方式')" :options="[
        {value:'search',label:tr('综合搜索')},{value:'exact',label:tr('按原词找')},{value:'title',label:tr('仅标题')}]"/>
      <UiSelect v-model="options.format" :aria-label="tr('文件格式')" :options="category"/>
      <UiSelect v-model="options.label" :aria-label="tr('按标签筛选')" :options="labelOptions" editable :maxlength="32" :placeholder="tr('全部标签')"/>
      <UiSelect v-model="options.days" :aria-label="tr('更新时间')" :options="[
        {value:'',label:tr('全部时间')},{value:'7',label:tr('近 7 天')},{value:'30',label:tr('近 30 天')},{value:'90',label:tr('近 90 天')}]"/>
    </div>
    <div v-if="options.ancestor" class="document-tags">
      <UiButton type="button" :aria-label="tr('移除本页范围')" @click="options.ancestor=''">{{tr('本页及子页')}}<X :size="14"/></UiButton>
    </div>
  </form>

  <p v-if="error" class="inline-error" role="alert">{{error}} <UiButton class="text-button" @click="submit(options.page)">{{tr('重试')}}</UiButton></p>
  <div v-else-if="pending" class="empty" role="status">{{tr('正在检索文档…')}}</div>
  <template v-else>
    <div v-if="result" role="status" class="evidence-status">
      <span>{{mode}} · {{tr('显示 {0} 份文档',groups.length + titles.length)}}</span>
      <span v-for="message in messages" :key="message">{{message}}</span>
    </div>
    <div v-if="!groups.length && !titles.length" class="document-list-empty">
      <Search :size="30"/>
      <h3>{{result?tr('没有找到匹配内容'):tr('从一个问题开始')}}</h3>
      <p>{{result?tr('试试其他关键词，或确认文档已开启检索并完成处理。'):tr('输入关键词，在可检索文档中找到相关内容与来源。')}}</p>
    </div>
    <article v-for="group in groups" :key="group[0].chunk_id" class="document-search-hit">
      <UiButton class="text-button evidence-title" @click="emit('open',group[0].document_id,group[0].revision,group[0].chunk_id)">
        <FileText :size="16"/><span>{{group[0].title}}</span><ArrowUpRight :size="15"/>
      </UiButton>
      <small v-if="library==='*'">{{spaceName(group[0])}}</small>
      <span v-if="freshnessLabel(group[0])" class="evidence-warning">{{freshnessLabel(group[0])}}</span>
      <section v-for="hit in expanded.includes(group[0].document_id) ? group : group.slice(0,1)" :key="hit.chunk_id">
        <div class="evidence-location">{{sourceLocation(hit.location)}} <span>{{matchLabel(hit)}}</span></div>
        <p>{{hit.text}}</p>
        <UiButton class="text-button" @click="emit('open',hit.document_id,hit.revision,hit.chunk_id)">{{tr('查看原文与上下文')}}<ArrowUpRight :size="14"/></UiButton>
      </section>
      <UiButton v-if="group.length>1" class="text-button" :aria-expanded="expanded.includes(group[0].document_id)" @click="toggle(group[0].document_id)">
        <ChevronDown :size="14"/>{{expanded.includes(group[0].document_id)?tr('收起其他片段'):tr('另有 {0} 个匹配片段',group.length-1)}}
      </UiButton>
    </article>
    <section v-if="titles.length" class="evidence-navigation">
      <h2>{{options.intent==='title'?tr('标题匹配'):tr('仅标题匹配，未显示正文证据')}}</h2>
      <UiButton v-for="item in titles" :key="item.document_id" class="text-button" @click="emit('open',item.document_id)">
        <FileText :size="16"/><span>{{item.title}}</span><small v-if="library==='*'">{{spaceName(item)}}</small><ArrowUpRight :size="14"/>
      </UiButton>
    </section>
    <nav v-if="result && options.intent === 'title' && (options.page > 1 || (result.total || 0) > 20)" class="inline-actions">
      <UiButton :disabled="options.page === 1" @click="submit(options.page - 1)">{{tr('上一页')}}</UiButton>
      <span>{{options.page}} / {{Math.max(1,Math.ceil((result.total || 0) / 20))}}</span>
      <UiButton :disabled="options.page * 20 >= (result.total || 0) || options.page >= 5001" @click="submit(options.page + 1)">{{tr('下一页')}}</UiButton>
    </nav>
  </template>
</template>
