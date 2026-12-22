<script setup lang="ts">
import { useReadState } from '../readState'
import { profileName } from '../profile'
const { state: readState, run: readPage } = useReadState()
import { onMounted, onUnmounted, ref } from 'vue'
import { ArrowUpRight, BookOpen, CheckCheck, Clock3, FileText, Wallet } from '@lucide/vue'
import { dateText, moneyText, query, today, ui } from '../api'
const tasks = ref<any>({}), finance = ref<any>({ totals: [] }), kb = ref<any>({ counts: {}, libraries: [] }), recent = ref<any[]>([]), todos = ref<any[]>([])
let timer: ReturnType<typeof setInterval>
const monthEnd = () => { const [year, month] = today().split('-').map(Number); return `${month===12?year+1:year}-${String(month===12?1:month+1).padStart(2,'0')}-01` }
async function load() {
 if (readState.pending || document.hidden) return
 const date = today()
 await readPage(() => Promise.all([
  query('todo_summary'), query('finance_summarize',{ start_date: date.slice(0,7)+'-01', end_date: monthEnd() }),
  query('kb_status'), query('kb_list_documents',{limit:4}), query('todo_list_items',{view:'today',limit:5}),
 ]), ([a,b,c,d,e]) => { tasks.value=a;finance.value=b;kb.value=c;recent.value=d.items;todos.value=e.items }, true)
}
onMounted(() => { load(); timer=setInterval(load,15000); window.addEventListener('focus',load); document.addEventListener('visibilitychange',load) })
onUnmounted(() => { clearInterval(timer); window.removeEventListener('focus',load); document.removeEventListener('visibilitychange',load) })
</script>
<template>
 <div class="page-heading"><div><span class="eyebrow">YOUR PERSONAL WORKSPACE</span><h1>今天，井然有序。</h1><p>{{ profileName(ui.user) }}，欢迎回来。这是你的工作台近况。</p></div><RouterLink class="button-link primary" to="/todos">查看待办 <ArrowUpRight :size="16"/></RouterLink></div>
 <UiLoadState :state="readState" loading-text="正在整理工作台…" @retry="load()">
 <div class="metrics"><RouterLink to="/todos?view=today" class="metric"><div class="metric-top">今日待办<CheckCheck :size="19"/></div><div class="metric-value">{{ tasks.today || 0 }}</div><small>把注意力放在今天</small></RouterLink><RouterLink to="/todos?view=overdue" class="metric"><div class="metric-top">逾期待办<Clock3 :size="19"/></div><div class="metric-value">{{ tasks.overdue || 0 }}</div><small>等待你重新安排</small></RouterLink><RouterLink :to="{path:'/finance',query:{book:'all',from:today().slice(0,7)+'-01',until:monthEnd()}}" class="metric"><div class="metric-top">本月支出<Wallet :size="19"/></div><div class="metric-value money-metric">{{ finance.totals.length === 1 ? moneyText(finance.totals[0].expense,finance.totals[0].currency) : finance.totals.length ? finance.totals.length + ' 个币种' : '¥ 0.00' }}</div><small>完整账本统计 · 退款已抵扣</small></RouterLink><RouterLink to="/knowledge" class="metric"><div class="metric-top">可检索资料<BookOpen :size="19"/></div><div class="metric-value">{{ kb.counts.ready || 0 }}</div><small>{{ (kb.counts.queued || 0) + (kb.counts.processing || 0) }} 份资料正在整理</small></RouterLink></div>
 <div class="grid-two"><section class="panel"><div class="panel-head"><h2>今天的安排<span class="count">{{ tasks.today || 0 }} 项</span></h2><RouterLink to="/todos" class="muted">全部待办 →</RouterLink></div><div v-if="!todos.length" class="empty"><CheckCheck :size="35"/><h3>今天，留一点从容</h3><p>没有待处理的今日事项。<br>可以先记下一个想法，再安排合适的时间。</p><RouterLink to="/todos" class="button-link">新建待办</RouterLink></div><RouterLink v-for="item in todos" :key="item.id" :to="'/todos?id='+item.id" class="row row-click"><span class="task-dot"/><div class="row-main"><div class="row-title">{{ item.title }}</div><div class="row-meta">{{ item.due_date || dateText(item.due_at) }}<span>{{ item.assignee_type === 'ai' ? 'AI 协作' : '由我处理' }}</span></div></div><span class="badge">{{ item.priority === 3 ? '紧急' : '待处理' }}</span></RouterLink></section>
 <section class="panel"><div class="panel-head"><h2>我的资料库</h2><BookOpen :size="18" class="muted"/></div><div class="panel-body"><p class="muted">让散落的文档变成随时可查的知识。</p><div v-for="library in kb.libraries" :key="library.id" class="library-summary"><span class="folder-icon"><BookOpen :size="21"/></span><div class="row-main"><h3>{{ library.name }}</h3><small class="muted">{{ library.online ? '来源在线' : '等待来源扫描' }}</small></div><span class="badge" :class="{green:library.online}">{{ library.online ? '已连接' : '待连接' }}</span></div><RouterLink to="/knowledge" class="button-link full">打开知识库 <ArrowUpRight :size="16"/></RouterLink><p v-if="kb.storage_mode === 'local-pilot'" class="footnote storage-note">原件当前保存在服务器本地目录。NAS 接入后可迁移。</p></div></section></div>
 <div class="section-label"><h2>最近加入的资料</h2><RouterLink to="/knowledge" class="muted">浏览全部 →</RouterLink></div><div class="panel"><div v-if="!recent.length" class="empty"><FileText :size="30"/><h3>从第一份资料开始</h3><p>上传文档、表格或图片，检索时直接找到原文位置。</p></div><RouterLink v-for="doc in recent" :key="doc.id" :to="'/knowledge?id='+doc.id" class="row row-click"><span class="file-icon"><FileText :size="20"/></span><div class="row-main"><div class="row-title">{{ doc.title }}</div><div class="row-meta">{{ dateText(doc.updated_at) }}</div></div><span class="badge">{{ ({ready:'可检索',queued:'排队中',processing:'解析中',failed:'需处理',quarantined:'已隔离'} as any)[doc.status] || doc.status }}</span></RouterLink></div>
 </UiLoadState>
</template>
