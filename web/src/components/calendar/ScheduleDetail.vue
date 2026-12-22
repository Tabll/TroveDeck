<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ArrowUpRight, CalendarDays, Clock3, Edit3, Pause, Play, Repeat2, X } from '@lucide/vue'
import { attempt, command, dateText, query, ui } from '../../api'
import { formatTimestamp } from '../../datetime'
import { useReadState } from '../../readState'
import { stateLabels } from '../../schedule'
import ScheduleEditor from './ScheduleEditor.vue'
const props = defineProps<{ id: string }>(), emit = defineEmits<{ close: []; changed: [] }>()
const {state, run} = useReadState()
const detail=ref<any>(null), editing=ref(false), busy=ref(false), archive=ref(false)
const recurrence:Record<string,string>={none:'仅一次',daily:'天',weekly:'周',monthly:'个月'}
async function load(){await run(()=>query('calendar_get_schedule',{schedule_id:props.id}),value=>{detail.value=value})}
async function changeState(next:string){busy.value=true;await attempt(async()=>{await command('calendar_set_state',{schedule_id:props.id,expected_version:detail.value.version,state:next});archive.value=false;await load();emit('changed')});busy.value=false}
async function changeRun(record:any,operation:string){busy.value=true;await attempt(async()=>{
 const result=await command('calendar_change_run',{run_id:record.id,expected_version:record.version,operation})
 await load();emit('changed');ui.message=result.state==='failed'?'本次重试仍失败，计划保持暂停，请查看原因。':operation==='retry'?'本期已处理。工资仍需另外确认；后续计划保持暂停。':'已处理该期次。'
});busy.value=false}
async function saved(){editing.value=false;await load();emit('changed')}
onMounted(load)
</script>
<template>
<ScheduleEditor v-if="editing" :schedule="detail" @close="editing=false" @saved="saved"/>
<div v-else class="modal-backdrop" @click.self="!busy&&emit('close')"><UiDialog as="section" class="modal schedule-modal" aria-label="日程详情"><div class="modal-head"><h2>日程详情</h2><UiButton class="icon-button" aria-label="关闭" @click="emit('close')"><X :size="20"/></UiButton></div>
<div class="modal-body"><UiLoadState :state="state" @retry="load"><template v-if="detail"><div class="schedule-detail-title"><span class="schedule-emblem"><CalendarDays :size="26"/></span><div><span class="eyebrow">{{detail.action_kind==='salary'?'工资预填计划':detail.action_kind==='event'?'日程安排':'自动计划'}}</span><h2>{{detail.definition.title}}</h2></div></div>
<div class="schedule-facts"><div><Clock3 :size="16"/><span>{{detail.definition.start_at.replace('T',' ')}}<small>{{detail.definition.timezone}}</small></span></div><div><Repeat2 :size="16"/><span>{{detail.definition.repeat==='none'?'仅一次':'每 '+detail.definition.interval+' '+recurrence[detail.definition.repeat]}}<small>{{detail.definition.until_date?'截至 '+detail.definition.until_date:'没有结束日期'}}</small></span></div></div>
<p v-if="detail.definition.location" class="muted">地点：{{detail.definition.location}}</p><p class="details-text">{{detail.definition.description||'为这一天留出时间。'}}</p>
<div v-if="detail.action_kind!=='event'" class="contribution-note"><strong>{{detail.archived_at?'已归档':detail.paused?'计划已暂停':detail.next_run_at?(detail.action_kind==='salary'?'下次预填':'下次执行'):'本计划已结束'}}</strong><p v-if="!detail.paused&&detail.next_run_at&&!detail.archived_at">{{formatTimestamp(detail.next_prefill_at||detail.next_run_at,detail.definition.timezone)}}</p><p v-if="detail.pause_reason">{{detail.pause_reason}}</p><p>错过期次：{{detail.definition.missed_policy==='catch_up'?'逐期补记':'仅执行最近一期'}}。每次执行均保留记录。</p></div>
<p v-if="detail.action_kind==='salary'" class="salary-callout">预计发薪前 {{detail.definition.salary_advance_days}} 天生成待确认工资，所属月份为发薪{{detail.definition.salary_period_offset===-1?'上月':'当月'}}。系统不会自动确认；已生成工资可独立核对、取消或整单冲销。</p>
<template v-if="detail.action_kind!=='event'"><div class="section-divider"/><div class="panel-head plain"><h3>执行记录</h3><small class="muted">最近 100 次 · {{ui.user?.timezone}}</small></div><p v-if="!detail.runs.length" class="muted">还没有执行记录。到达设定时间后会自动处理。</p>
<details v-for="record in detail.runs" :key="record.id" class="run-record"><summary><span class="run-dot" :class="record.state"/><span>{{dateText(record.scheduled_at)}}</span><span class="badge" :class="{orange:record.state==='failed'}">{{record.result.salary_id?'工资已预填':stateLabels[record.state]||record.state}}</span></summary><div class="run-body"><p v-if="record.error" :class="record.state==='failed'?'inline-error':'footnote'">{{record.error}}</p><p class="footnote">尝试 {{record.attempts}} 次 · {{record.completed_at?dateText(record.completed_at):'尚未完成'}}</p><div class="toolbar"><RouterLink v-if="record.result.salary_id" class="button-link" :to="'/finance?salary='+record.result.salary_id">核对 / 查看本期工资<ArrowUpRight :size="14"/></RouterLink><RouterLink v-for="(id,index) in record.result.transaction_ids" :key="id" class="button-link" :to="'/finance?id='+id">查看分录 {{Number(index)+1}}<ArrowUpRight :size="14"/></RouterLink><RouterLink v-if="record.result.todo_id" class="button-link" :to="'/todos?id='+record.result.todo_id">查看待办<ArrowUpRight :size="14"/></RouterLink>
<template v-if="record.state==='failed'&&!detail.archived_at"><UiButton :disabled="busy" @click="changeRun(record,'retry')">按本期快照重试</UiButton><UiButton :disabled="busy" @click="changeRun(record,'skip')">跳过本期</UiButton></template></div>
</div></details></template>
<div v-if="archive" class="contribution-note"><p>归档后停止后续执行并移出计划列表，已经生成的工资、待办、流水与执行记录仍然保留。</p><div class="toolbar"><UiButton :disabled="busy" @click="archive=false">取消</UiButton><UiButton class="danger" :disabled="busy" @click="changeState('archived')">确认归档</UiButton></div></div>
</template></UiLoadState></div>
<div v-if="detail&&!detail.archived_at" class="modal-foot"><UiButton :disabled="busy" class="danger" @click="archive=true">归档</UiButton><UiButton v-if="detail.action_kind!=='event'" :disabled="busy||(!detail.paused&&!detail.next_run_at)" @click="changeState(detail.paused?'active':'paused')"><component :is="detail.paused?Play:Pause" :size="15"/>{{detail.paused?'恢复计划':'暂停'}}</UiButton><UiButton class="primary" :disabled="busy" @click="editing=true"><Edit3 :size="15"/>编辑</UiButton></div>
</UiDialog></div>
</template>
