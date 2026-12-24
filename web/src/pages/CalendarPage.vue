<script setup lang="ts">
import { tr, language } from '../i18n.ts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowUpRight, CalendarDays, ChevronLeft, ChevronRight, CircleCheck, Clock3, Layers3, Plus, RefreshCw, Repeat2, SlidersHorizontal, X } from '@lucide/vue'
import { useRoute } from 'vue-router'
import { dateText, moneyText, query, today, ui } from '../api'
import { monthTitle as formatMonthTitle, yearLabel } from '../calendarText'
import { parseDate } from '../calendar'
import { useReadState } from '../readState'
import { addDays, eventsOnDay, shiftSelection, sourceLabels, eventStateLabel, viewDays, type CalendarEvent, type CalendarView, type EventSource } from '../schedule'
import PlanCard from '../components/calendar/PlanCard.vue'
import ScheduleDetail from '../components/calendar/ScheduleDetail.vue'
import ScheduleEditor from '../components/calendar/ScheduleEditor.vue'
import SalaryDialog from '../components/payroll/SalaryDialog.vue'
const route=useRoute(),{state,run}=useReadState()
const filtersOpen = ref(false)
const selected=ref(today()),view=ref<CalendarView>('month'),tab=ref('calendar'),sources=ref<EventSource[]>(['event','todo','finance','salary']),completed=ref(true)
const events=ref<CalendarEvent[]>([]),plans=ref<any[]>([]),enabled=ref(false),editor=ref(false),editorKind=ref('event'),detailId=ref(String(route.query.schedule||'')),chosen=ref<CalendarEvent|null>(null)
const timezone=computed(()=>ui.user?.timezone||'Asia/Shanghai'),days=computed(()=>viewDays(selected.value,view.value)),range=computed(()=>({start_date:days.value[0].value,end_date:addDays(days.value.at(-1)!.value,1)}))
const byDay=computed(()=>Object.fromEntries(days.value.map(d=>[d.value,eventsOnDay(events.value,d.value,timezone.value)])))
const dayEvents=computed(()=>byDay.value[selected.value]||[]),date=computed(()=>parseDate(selected.value)!),monthTitle=computed(()=>formatMonthTitle(date.value))
const nearby = computed(() => [-1, 0, 1].map(offset => {
  const value = addDays(selected.value, offset)
  const day = parseDate(value)!
  return { value, weekday: new Intl.DateTimeFormat(language.value, {weekday: 'short'}).format(day) }
}))
const upcoming=computed(()=>plans.value.filter(x=>x.action_kind!=='event'&&!x.paused&&x.next_run_at).sort((a,b)=>(a.next_prefill_at||a.next_run_at).localeCompare(b.next_prefill_at||b.next_run_at)))
const stats=computed(()=>({todos:events.value.filter(e=>e.source==='todo'&&!['done','canceled'].includes(e.state)).length,planned:events.value.filter(e=>['event','planned'].includes(e.state)).length,financial:events.value.filter(e=>['finance','salary'].includes(e.source)&&!['planned','skipped','failed','pending','canceled'].includes(e.state)).length}))
async function load(quiet=false){const params={...range.value,timezone:timezone.value,sources:[...sources.value],include_completed:completed.value};await run(async()=>{const [a,b]=await Promise.all([query('calendar_events',params),query('calendar_list_schedules')]);return {a,b}},({a,b})=>{events.value=a.items;plans.value=b.items;enabled.value=b.scheduler_enabled},quiet)}
function navigate(delta:number){selected.value=shiftSelection(selected.value,delta,view.value)}
function toggle(source:EventSource){sources.value=sources.value.includes(source)?sources.value.filter(x=>x!==source):[...sources.value,source]}
function create(kind='event'){editorKind.value=kind;editor.value=true}
const salaryId=ref('')
function open(item:CalendarEvent){if(item.salary_id)salaryId.value=item.salary_id;else if(item.schedule_id)detailId.value=item.schedule_id;else chosen.value=item}
function pick(day:string){selected.value=day}
async function keyboard(event:KeyboardEvent,day:string){let target='';const offsets:Record<string,number>={ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7,Home:-((parseDate(day)!.getDay()+6)%7),End:6-((parseDate(day)!.getDay()+6)%7)}
 if(event.key in offsets)target=addDays(day,offsets[event.key]);else if(event.key==='PageUp'||event.key==='PageDown')target=shiftSelection(day,event.key==='PageUp'?-1:1,view.value);else if(event.key==='Enter'||event.key===' '){event.preventDefault();pick(day);return}else return
 event.preventDefault();selected.value=target;await nextTick();document.querySelector<HTMLElement>(`[data-calendar-day="${target}"]`)?.focus()
}
watch([()=>range.value.start_date,()=>range.value.end_date,sources,completed],()=>load())
onMounted(()=>load())
const interval=window.setInterval(()=>{if(document.visibilityState==='visible'&&!editor.value&&!detailId.value&&!salaryId.value)load(true)},30000)
onUnmounted(()=>window.clearInterval(interval))
</script>
<template>
<div class="page-heading calendar-heading"><div><h1>{{ tr('日历') }}</h1></div><div class="toolbar"><UiButton :disabled="!state.ready" @click="create('entry')"><Repeat2 :size="16"/>{{ tr('自动计划') }}</UiButton><UiButton class="primary" :disabled="!state.ready" @click="create()"><Plus :size="17"/>{{ tr('新建日程') }}</UiButton></div></div>
<div class="calendar-overview"><div class="calendar-month-mark"><span>{{String(date.getMonth()+1).padStart(2,'0')}}</span><div>{{ yearLabel(date.getFullYear()) }}<small>{{ timezone }}</small></div></div><div class="calendar-summary"><span><i class="source-dot source-event"/>{{ tr('日程与预计执行') }}</span><strong>{{stats.planned}}<small v-if="language === 'zh-CN'"> {{ tr('项') }}</small></strong></div><div class="calendar-summary"><span><i class="source-dot source-todo"/>{{ tr('未完成待办') }}</span><strong>{{stats.todos}}<small v-if="language === 'zh-CN'"> {{ tr('项') }}</small></strong></div><div class="calendar-summary"><span><i class="source-dot source-finance"/>{{ tr('已发生财务记录') }}</span><strong>{{stats.financial}}<small v-if="language === 'zh-CN'"> {{ tr('项') }}</small></strong></div></div>
<div class="calendar-switchline"><div class="segmented" :aria-label="tr('日历内容')"><UiButton :class="{selected:tab==='calendar'}" :aria-pressed="tab==='calendar'" @click="tab='calendar'"><CalendarDays :size="16"/>{{ tr('日历') }}</UiButton><UiButton :class="{selected:tab==='plans'}" :aria-pressed="tab==='plans'" @click="tab='plans'"><Layers3 :size="16"/>{{ tr('全部计划') }} <small>{{plans.length}}</small></UiButton></div><span class="calendar-status"><span class="run-dot" :class="enabled?'success':'skipped'"/>{{enabled?tr('自动计划每 30 秒检查一次'):tr('当前环境未启用自动执行')}}</span></div>
<UiLoadState :state="state" :loading-text="tr('正在汇集你的日程、待办与账本…')" @retry="load()">
<template v-if="tab==='calendar'">
<div class="calendar-workspace"><section class="calendar-board panel"><div class="calendar-toolbar"><div class="calendar-period"><h2>{{monthTitle}}</h2><div class="calendar-navigation"><UiButton class="icon-button" :aria-label="tr('上一个周期')" @click="navigate(-1)"><ChevronLeft :size="18"/></UiButton><UiButton @click="selected=today()">{{ tr('今天') }}</UiButton><UiButton class="icon-button" :aria-label="tr('下一个周期')" @click="navigate(1)"><ChevronRight :size="18"/></UiButton></div></div><div class="segmented" :aria-label="tr('日历视图')"><UiButton v-for="v in (['month','week','agenda'] as const)" :key="v" :class="{selected:view===v}" :aria-pressed="view===v" @click="view=v">{{v==='month'?tr('月'):v==='week'?tr('周'):tr('日程')}}</UiButton></div>
  <UiButton class="calendar-filter-button" aria-controls="calendar-sources" :aria-expanded="filtersOpen" @click="filtersOpen = !filtersOpen">
    <SlidersHorizontal :size="15"/>{{ tr('筛选') }}<span v-if="sources.length < 4 || !completed" class="side-dot" :aria-label="tr('已筛选')"/>
  </UiButton>
</div>
<div id="calendar-sources" class="calendar-filters" :class="{ expanded: filtersOpen }"><div class="source-filters"><UiButton v-for="(label,key) in sourceLabels" :key="key" class="source-chip" :class="{enabled:sources.includes(key)}" :aria-pressed="sources.includes(key)" @click="toggle(key)"><i class="source-dot" :class="'source-'+key"/>{{label}}</UiButton></div><UiCheckbox v-model="completed">{{ tr('显示已完成待办') }}</UiCheckbox></div>
<template v-if="view!=='agenda'"><div class="full-calendar-weekdays"><span v-for="day in [tr('一'),tr('二'),tr('三'),tr('四'),tr('五'),tr('六'),tr('日')]" :key="day">{{ tr('周{0}', day) }}</span></div><div class="full-calendar-grid" :class="{'week-view':view==='week'}" role="grid" :aria-label="monthTitle"><div v-for="day in days" :key="day.value" class="full-calendar-day" :class="{'outside-month':day.outside,'selected-day':selected===day.value,'today-cell':day.value===today()}" role="gridcell" :aria-selected="selected===day.value" :aria-label="tr('{0}，{1}', day.value, tr('{0} 项', byDay[day.value].length))" :tabindex="selected===day.value?0:-1" :data-calendar-day="day.value" @click="pick(day.value)" @keydown.self="keyboard($event,day.value)"><div class="day-number-line"><span class="day-number" :class="{'is-today':day.value===today()}">{{String(day.day).padStart(2,'0')}}</span><span v-if="day.value===today()" class="today-label">{{ tr('今天') }}</span></div><div class="cell-events"><UiButton v-for="event in byDay[day.value].slice(0,view==='week'?12:3)" :key="event.id" class="calendar-event" :class="['tone-'+event.color,{'is-planned':event.state==='planned','is-failed':event.state==='failed','is-complete':['done','canceled','reversed','skipped'].includes(event.state)}]" :title="event.title+' · '+(eventStateLabel(event))" @click.stop="open(event)"><Repeat2 v-if="event.state==='planned'" :size="10"/><span>{{event.title}}</span></UiButton><span v-if="byDay[day.value].length>(view==='week'?12:3)" class="more-events">{{ tr('+ {0} 项', byDay[day.value].length-(view==='week'?12:3)) }}</span></div><div class="mobile-event-dots"><i v-for="event in byDay[day.value].slice(0,4)" :key="event.id" class="source-dot" :class="'source-'+event.source"/><span v-if="byDay[day.value].length>4">+</span></div></div></div></template>
<div v-else class="calendar-agenda"><template v-for="day in days.filter(d=>!d.outside)" :key="day.value"><section v-if="byDay[day.value].length" class="agenda-day"><div class="agenda-date"><strong>{{day.day}}</strong><span>{{day.value}}</span></div><div class="agenda-rows"><UiButton v-for="event in byDay[day.value]" :key="event.id" class="agenda-event" @click="open(event)"><i class="source-dot" :class="'source-'+event.source"/><span><strong>{{event.title}}</strong><small>{{event.start_at&&!event.all_day?dateText(event.original_start||event.start_at):event.day+tr(' · 全天 / 业务日期')}} · {{sourceLabels[event.source]}}</small></span><b v-if="event.amount">{{moneyText(event.amount,event.currency)}}</b><span class="badge">{{eventStateLabel(event)}}</span></UiButton></div></section></template><div v-if="!days.some(d=>!d.outside&&byDay[d.value].length)" class="empty"><CalendarDays :size="30"/><h3>{{ tr('这个月，留白也是一种安排。') }}</h3><p>{{ tr('选择日期，添加一件值得期待的事。') }}</p><UiButton @click="create()">{{ tr('新建日程') }}</UiButton></div></div>
<div class="calendar-board-foot"><span><Repeat2 :size="13"/>{{ tr('虚线标记为预计执行，尚未计入余额。') }}</span><UiButton class="text-button" :aria-label="tr('刷新日历')" @click="load()"><RefreshCw :size="13"/>{{ tr('刷新') }}</UiButton></div></section>
<aside class="day-rail"><section class="day-agenda panel"><div class="agenda-days" role="group" :aria-label="tr('切换相邻日期')">
  <UiButton v-for="day in nearby" :key="day.value" type="button" :aria-label="day.value + ' ' + day.weekday"
    :aria-pressed="day.value === selected" @click="pick(day.value)"><span>{{ day.weekday }}</span><strong>{{ day.value.slice(-2) }}</strong>
  </UiButton>
</div>
<div class="day-agenda-body"><div class="day-agenda-label"><h3><CalendarDays :size="16"/>{{ selected }}{{ selected === today() ? tr(' · 今天') : '' }}</h3><span>{{ tr('{0} 项', dayEvents.length) }}</span></div><div v-if="!dayEvents.length" class="day-free"><CircleCheck :size="28"/><strong>{{ tr('当天暂无安排') }}</strong><p>{{ tr('还可以切换日期或调整来源筛选。') }}</p></div><UiButton v-for="event in dayEvents" :key="event.id" class="day-event" :class="'tone-'+event.color" @click="open(event)"><span class="day-event-top"><i class="source-dot" :class="'source-'+event.source"/>{{sourceLabels[event.source]}}<span>{{eventStateLabel(event)}}</span></span><strong>{{event.title}}</strong><small>{{event.start_at&&!event.all_day?dateText(event.original_start||event.start_at):event.day+tr(' · 全天 / 业务日期')}}</small><b v-if="event.amount">{{event.state==='planned'?tr('预计 '):''}}{{moneyText(event.amount,event.currency)}}</b></UiButton><UiButton class="day-add" @click="create()"><Plus :size="15"/>{{ tr('为这一天添加日程') }}</UiButton></div></section>
<section class="next-schedule"><h3><Repeat2 :size="16"/>{{ tr('接下来的自动计划') }}</h3><UiButton v-for="p in upcoming.slice(0,2)" :key="p.id" class="next-plan" @click="detailId=p.id"><strong>{{p.definition.title}}</strong><small>{{p.action_kind==='salary'?tr('预填 '):''}}{{dateText(p.next_prefill_at||p.next_run_at)}}</small><ArrowUpRight :size="15"/></UiButton><p v-if="!upcoming.length" class="footnote">{{ tr('设置周期记账或预填工资，让每个月的重复事项有序进行。') }}</p><RouterLink class="calendar-finance-link" to="/finance?tab=salary">{{ tr('管理工资与社保') }}<ArrowUpRight :size="14"/></RouterLink></section>
</aside></div>
</template>
<template v-else><div class="plan-library"><div class="plan-library-heading"><div><h2>{{ tr('日程与自动计划') }}</h2><p class="muted">{{ tr('查看手动日程、重复规则和下一次执行时间。') }}</p></div><UiButton @click="create()"><Plus :size="15"/>{{ tr('新建计划') }}</UiButton></div><div class="plan-grid"><PlanCard v-for="p in plans" :key="p.id" :item="p" @open="detailId=p.id"/></div><div v-if="!plans.length" class="panel empty"><Repeat2 :size="32"/><h3>{{ tr('让重要的事，按时发生。') }}</h3><p>{{ tr('可以是日程、待办，也可以是每月的记账与工资预填。') }}</p><UiButton class="primary" @click="create()">{{ tr('创建第一个计划') }}</UiButton></div></div></template>
</UiLoadState>
<ScheduleEditor v-if="editor" :date="selected" :kind="editorKind" @close="editor=false" @saved="editor=false;load()"/>
<SalaryDialog v-if="salaryId" :id="salaryId" @close="salaryId=''" @changed="load()"/>
<ScheduleDetail v-if="detailId" :id="detailId" @close="detailId=''" @changed="load()"/>
<div v-if="chosen" class="modal-backdrop" @click.self="chosen=null"><UiDialog as="section" class="modal compact-modal" :aria-label="tr('日历事项')"><div class="modal-head"><h2>{{sourceLabels[chosen.source]}}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭')" @click="chosen=null"><X :size="20"/></UiButton></div><div class="modal-body"><span class="badge">{{eventStateLabel(chosen)}}</span><h2 class="event-title">{{chosen.title}}</h2><p><Clock3 :size="16"/> {{chosen.start_at?dateText(chosen.start_at):chosen.day}}</p><strong v-if="chosen.amount" class="metric-value">{{moneyText(chosen.amount,chosen.currency)}}</strong><p class="footnote">{{ tr('该事项来自{0}，在原模块中查看和管理完整内容。', sourceLabels[chosen.source]) }}</p></div><div class="modal-foot"><RouterLink class="button-link primary" :to="'/' +(chosen.source==='todo'?'todos':'finance')+'?id='+chosen.source_id">{{ tr('打开{0}详情', sourceLabels[chosen.source]) }}<ArrowUpRight :size="16"/></RouterLink></div></UiDialog></div>
</template>
