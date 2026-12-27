<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { Check, Copy, KeyRound, Link2, Plus, X } from '@lucide/vue'
import { api, attempt, dateText, ui } from '../api'
import { tr } from '../i18n.ts'
import { useReadState } from '../readState'

const { state, run } = useReadState()
const location = window.location
const clients = ref<any[]>([])
let disposed = false
const dialog = ref(false), busy = ref(false), token = ref('')
const name = ref(''), days = ref(90)
const scope = reactive<Record<string, boolean>>({}), ids = reactive<Record<string, string>>({})
const permissions = computed(() => [['kb:read',tr('检索与阅读资料')],['kb:structure',tr('读取段落、链接与模板（需阅读权限）')],['kb:propose',tr('提交段落提案（需阅读和结构权限）')],['finance:read',tr('查询账本')],['todo:read',tr('查询待办')],['todo:write',tr('编辑与完成待办')],['todo:execute',tr('领取与执行待办')],['finance:write',tr('创建账本交易')],['secrets:metadata:read',tr('凭据目录（无明文）')]])
const connection=computed(()=>JSON.stringify({mcpServers:{TroveDeck:{url:location.origin+'/mcp',headers:{Authorization:'Bearer '+(token.value||tr('<独立客户端 Token>'))}}}},null,2))

async function load() {
  if (disposed) return
  await run(() => api('clients'), data => { clients.value = data.items })
}

async function create() {
  if (busy.value) return
  busy.value = true
  await attempt(async () => {
    const scopes = Object.fromEntries(permissions.value.filter(([key]) => scope[key]).map(([key]) =>
      [key, (ids[key] || '*').split(',').map(x => x.trim()).filter(Boolean)]))
    if (!Object.keys(scopes).length) throw new Error(tr('至少选择一个授权范围'))
    if (scopes['kb:structure'] || scopes['kb:propose']) {
      const grants = ['kb:read','kb:structure',...(scopes['kb:propose']?['kb:propose']:[])]
        .map(key=>scopes[key]||[]).filter(ids=>!ids.includes('*'))
      if(grants.length&&!grants[0].some((id:string)=>grants.every(ids=>ids.includes(id))))
        throw new Error(tr('段落授权需与阅读权限至少共用一个空间，提交提案还需勾选结构读取。'))
    }
    const data = await api('clients', { method: 'POST', body: JSON.stringify({ name: name.value, scopes, expires_days: days.value }) })
    if (dialog.value) token.value = data.token
    await load()
  })
  busy.value = false
}

async function revoke(id: string) {
  await attempt(async () => { await api('clients/' + id, { method: 'DELETE' }); await load() })
}

async function copy() {
  await attempt(async () => { await navigator.clipboard.writeText(connection.value); ui.message = tr('连接配置已复制。') })
}

function close() {
  dialog.value = false
  token.value = ''
  name.value = ''
  Object.keys(scope).forEach(key => delete scope[key])
  Object.keys(ids).forEach(key => delete ids[key])
}
onMounted(load)
onUnmounted(() => { disposed = true; close() })
</script>

<template>
  <UiLoadState :state="state" :loading-text="tr('正在读取个人客户端…')" @retry="load">
    <section class="panel">
      <div class="panel-head">
        <h2><Link2 :size="18" aria-hidden="true"/>{{ tr('我的 MCP 客户端') }}</h2>
        <UiButton class="primary" :disabled="busy" @click="dialog=true"><Plus :size="16"/>{{ tr('添加客户端') }}</UiButton>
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
  </UiLoadState>
  <div v-if="dialog" class="modal-backdrop" @click.self="close">
    <UiDialog as="form" class="modal" :aria-label="tr('添加客户端')" @submit.prevent="create">
      <div class="modal-head">
        <h2>{{ token ? tr('保存连接配置') : tr('添加 AI 客户端') }}</h2>
        <UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭')" @click="close"><X :size="20"/></UiButton>
      </div>
      <div class="modal-body">
        <template v-if="token">
          <p class="inline-error">{{ tr('Token 仅显示这一次。请保存到客户端的私有配置，关闭后无法再次查看。') }}</p>
          <pre class="code-box">{{ connection }}</pre>
          <UiButton type="button" @click="copy"><Copy :size="16"/>{{ tr('复制配置') }}</UiButton>
        </template>
        <div v-else class="form-stack">
          <UiField>
            <template #label>{{ tr('客户端名称') }}</template>
            <UiInput v-model="name" required maxlength="120" :placeholder="tr('例如：个人 AI 助手')"/>
          </UiField>
          <UiField>
            <template #label>{{ tr('有效天数') }}</template>
            <UiInput v-model.number="days" type="number" min="1" max="365" required/>
          </UiField>
          <div v-for="[key, label] in permissions" :key="key" class="scope-row">
            <UiCheckbox class="checkbox-label" v-model="scope[key]">{{ label }}</UiCheckbox>
            <UiField v-if="scope[key]" class="scope-detail">
              <template #label>{{ tr('资源 ID（逗号分隔，* 表示本账户全部）') }}</template>
              <UiInput v-model="ids[key]" placeholder="*"/>
            </UiField>
          </div>
        </div>
      </div>
      <div class="modal-foot">
        <UiButton v-if="token" type="button" class="primary" @click="close"><Check :size="16"/>{{ tr('已保存，关闭') }}</UiButton>
        <UiButton v-else class="primary" :disabled="busy">{{ tr('创建 Token') }}</UiButton>
      </div>
    </UiDialog>
  </div>
</template>
