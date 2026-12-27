<script setup lang="ts">
import { tr } from '../i18n.ts'
import type { Layout, Mark } from '../assistantAppearance'
import InterfaceSettings from '../components/InterfaceSettings.vue'
import '../settings.css'
import { useReadState } from '../readState'
import AssistantSettings from '../components/AssistantSettings.vue'
import AssistantAttachments from '../components/AssistantAttachments.vue'
import AssistantMemoryPanel from '../components/AssistantMemoryPanel.vue'
import AccountRecovery from '../components/AccountRecovery.vue'
import ProfileSettings from '../components/ProfileSettings.vue'
import AppearanceSettings from '../components/AppearanceSettings.vue'
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { Check, Copy, Globe, History, KeyRound, LayoutGrid, Link2, LogOut, Plus, ShieldCheck, X } from '@lucide/vue'
import { api, attempt, dateText, ui } from '../api'
defineProps<{ layout: Layout }>()
const mark = defineModel<Mark>('mark', { required: true })
const reduced = defineModel<boolean>('reduced', { required: true })
const { state: readState, run: readPage } = useReadState()
const location = window.location
const clients=ref<any[]>([]), audit=ref<any[]>([]), dialog=ref(false), token=ref(''), name=ref(''), days=ref(90), busy=ref(false), scope=reactive<Record<string,boolean>>({}), ids=reactive<Record<string,string>>({}), current=ref(''), password=ref(''), zone=ref(ui.user.timezone)
const permissions = computed(() => [['kb:read',tr('检索与阅读资料')],['finance:read',tr('查询账本')],['todo:read',tr('查询待办')],['todo:write',tr('编辑与完成待办')],['todo:execute',tr('领取与执行待办')],['finance:write',tr('创建账本交易')],['secrets:metadata:read',tr('凭据目录（无明文）')]])
const connection=computed(()=>JSON.stringify({mcpServers:{TroveDeck:{url:location.origin+'/mcp',headers:{Authorization:'Bearer '+(token.value||tr('<独立客户端 Token>'))}}}},null,2))
async function load(){await readPage(()=>Promise.all([api('clients'),api('audit')]),values=>{clients.value=values[0].items;audit.value=values[1].items})}
async function create(){busy.value=true;await attempt(async()=>{const scopes=Object.fromEntries(permissions.value.filter(([key])=>scope[key]).map(([key])=>[key,(ids[key]||'*').split(',').map(x=>x.trim()).filter(Boolean)]));if(!Object.keys(scopes).length)throw new Error(tr('至少选择一个授权范围'));const data=await api('clients',{method:'POST',body:JSON.stringify({name:name.value,scopes,expires_days:days.value})});token.value=data.token;await load()});busy.value=false}
async function revoke(id:string){await attempt(async()=>{await api('clients/'+id,{method:'DELETE'});await load()})}
async function copy(){await attempt(async()=>{await navigator.clipboard.writeText(connection.value);ui.message=tr('连接配置已复制。')})}
function close(){dialog.value=false;token.value='';name.value='';Object.keys(scope).forEach(x=>delete scope[x]);Object.keys(ids).forEach(x=>delete ids[x])}
async function changePassword(){await attempt(async()=>{await api('auth/password',{method:'POST',body:JSON.stringify({current_password:current.value,new_password:password.value})});current.value='';password.value='';ui.user=null})}
async function preference(){await attempt(async()=>{await api('auth/preferences',{method:'PATCH',body:JSON.stringify({timezone:zone.value})});ui.user=await api('auth/me');ui.message=tr('时区已保存。')})}
async function logout(){await attempt(async()=>{await api('auth/logout',{method:'POST'});ui.user=null})}
onMounted(load);onUnmounted(close)
</script>
<template>
 <div class="settings-page">
   <div class="page-heading">
     <h1>{{ tr('个人设置') }}</h1>
     <div class="settings-links">
       <RouterLink class="button-link" to="/membership"><ShieldCheck :size="16"/>{{ tr('会员与用量') }}</RouterLink>
       <RouterLink v-if="ui.user.admin" class="button-link" to="/admin"><LayoutGrid :size="16"/>{{ tr('管理后台') }}</RouterLink>
     </div>
     <UiButton type="button" @click="logout"><LogOut :size="16"/>{{ tr('退出登录') }}</UiButton>
   </div>
   <InterfaceSettings :layout="layout" v-model:mark="mark" v-model:reduced="reduced"/>
   <ProfileSettings @saved="load"/>
   <AppearanceSettings/>
   <AccountRecovery/>
   <AssistantMemoryPanel/>
   <AssistantSettings personal/>
   <AssistantAttachments/>
   <UiLoadState :state="readState" :loading-text="tr('正在读取个人客户端与操作记录…')" @retry="load()">
     <section class="panel">
       <div class="panel-head">
         <h2><Link2 :size="18" aria-hidden="true"/>{{ tr('我的 MCP 客户端') }}</h2>
         <UiButton class="primary" @click="dialog=true"><Plus :size="16"/>{{ tr('添加客户端') }}</UiButton>
       </div>
       <div class="panel-body form-stack">
         <p class="muted">{{ tr('向外部 AI 客户端授权访问你的资料。每个客户端使用独立 Token。可按资料库、账本或清单授权，并随时撤销。') }}</p>
         <div class="code-box">{{location.origin}}/mcp</div>
         <p class="footnote">{{ tr('分配给 AI 只记录负责人。需由你正在运行的 MCP 客户端领取和处理，不会自动启动后台执行器。') }}</p>
       </div>
       <div v-if="!clients.length" class="empty">
         <Link2 :size="30"/>
         <h3>{{ tr('还没有连接的客户端') }}</h3>
         <p>{{ tr('添加后即可将获准内容提供给支持 MCP 的客户端。') }}</p>
       </div>
       <div v-for="client in clients" :key="client.id" class="row">
         <KeyRound :size="19"/>
         <div class="row-main">
           <div class="row-title">{{client.name}} <span v-if="client.revoked_at" class="badge">{{ tr('已撤销') }}</span></div>
           <div class="row-meta">{{ tr('有效期至 {0}', dateText(client.expires_at)) }}</div>
           <p class="footnote">{{Object.keys(client.scopes).join(' · ')}}</p>
         </div>
         <UiButton v-if="!client.revoked_at" class="danger" @click="revoke(client.id)">{{ tr('撤销') }}</UiButton>
       </div>
     </section>
     <section class="panel">
       <div class="panel-head"><h2><Globe :size="18" aria-hidden="true"/>{{ tr('个人偏好') }}</h2></div>
       <form class="panel-body form-stack" @submit.prevent="preference">
         <UiField>
           <template #label>{{ tr('日期与时间使用的时区') }}</template>
           <UiSelect v-model="zone" :options="['Asia/Shanghai','Asia/Hong_Kong','Asia/Tokyo','Europe/London','America/New_York','America/Los_Angeles','UTC'].map(value => ({ value, label: value }))"/>
         </UiField>
         <p class="footnote">{{ tr('“今天”和“逾期”按照事项时区计算。仅填写日期的待办在当地当天结束后才会逾期。') }}</p>
         <div class="settings-actions"><UiButton type="submit">{{ tr('保存偏好') }}</UiButton></div>
       </form>
     </section>
     <section class="panel">
       <div class="panel-head"><h2><KeyRound :size="18" aria-hidden="true"/>{{ tr('登录安全') }}</h2></div>
       <form class="panel-body form-grid" @submit.prevent="changePassword">
         <UiField><template #label>{{ tr('当前密码') }}</template><UiInput v-model="current" type="password" autocomplete="current-password" required/></UiField>
         <UiField><template #label>{{ tr('新密码（至少 12 个字符）') }}</template><UiInput v-model="password" type="password" autocomplete="new-password" minlength="12" required/></UiField>
         <div class="span-2 settings-actions"><UiButton type="submit">{{ tr('修改密码并退出所有会话') }}</UiButton></div>
       </form>
     </section>
     <section class="panel">
       <div class="panel-head"><h2><History :size="18" aria-hidden="true"/>{{ tr('最近操作') }}</h2></div>
       <div v-for="event in audit.slice(0,20)" :key="event.id" class="row">
         <div class="row-main">
           <div class="row-title">{{event.action}}</div>
           <div class="row-meta">{{ tr('操作者 {0} · {1}', event.actor_id.slice(0,12), event.object_id?.slice(0,12)) }}</div>
         </div>
         <small class="muted">{{dateText(event.created_at)}}</small>
       </div>
     </section>
   </UiLoadState>
 </div>
 <div v-if="dialog" class="modal-backdrop" @click.self="close"><UiDialog as="form" class="modal" :aria-label="tr('添加客户端')" @submit.prevent="create"><div class="modal-head"><h2>{{token?tr('保存连接配置'):tr('添加 AI 客户端')}}</h2><UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭')" @click="close"><X :size="20"/></UiButton></div><div class="modal-body"><template v-if="token"><p class="inline-error">{{ tr('Token 仅显示这一次。请保存到客户端的私有配置，关闭后无法再次查看。') }}</p><pre class="code-box">{{connection}}</pre><UiButton type="button" @click="copy"><Copy :size="16"/>{{ tr('复制配置') }}</UiButton></template><div v-else class="form-stack"><UiField><template #label>{{ tr('客户端名称') }}</template><UiInput v-model="name" required maxlength="120" :placeholder="tr('例如：个人 AI 助手')"/></UiField><UiField><template #label>{{ tr('有效天数') }}</template><UiInput v-model.number="days" type="number" min="1" max="365" required/></UiField><div v-for="[key,label] in permissions" :key="key" class="scope-row"><UiCheckbox class="checkbox-label" v-model="scope[key]">{{label}}</UiCheckbox><UiField v-if="scope[key]" class="scope-detail"><template #label>{{ tr('资源 ID（逗号分隔，* 表示本账户全部）') }}</template><UiInput v-model="ids[key]" placeholder="*"/></UiField></div></div></div><div class="modal-foot"><UiButton v-if="token" type="button" class="primary" @click="close"><Check :size="16"/>{{ tr('已保存，关闭') }}</UiButton><UiButton v-else class="primary" :disabled="busy">{{ tr('创建 Token') }}</UiButton></div></UiDialog></div>
</template>
