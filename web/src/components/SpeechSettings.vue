<script setup lang="ts">
import { tr } from '../i18n.ts'
import { onMounted, reactive, ref } from 'vue'
import { Mic, RefreshCw, X } from '@lucide/vue'
import { api, assistantMutation, attempt, dateText } from '../api'
import { useReadState } from '../readState'
import SpeechUsageList from './SpeechUsageList.vue'
const { state, run } = useReadState(), item = ref<any>(null), busy = ref(false), replaceKey = ref(false), refresh = ref(0)
const testing = ref(false), testId = ref(''), testResult = ref<any>(null)
const form = reactive({ name: tr('DeepSeek 语音识别'), endpoint: 'https://api.deepseek.com', api_key: '', enabled: false,
  allow_private: false, asr_max_seconds: 120, asr_daily_seconds: 3600, asr_max_concurrent: 2 })
async function load() {
  await run(() => api('assistant/connections?admin=true'), value => {
    item.value = value.items.find((row: any) => row.kind === 'speech') || null
    if (item.value) for (const key of Object.keys(form)) { if (key !== 'api_key') (form as any)[key] = item.value[key] ?? item.value.config[key] ?? (form as any)[key] }
    form.api_key = ''; replaceKey.value = !item.value
  })
}
async function save() {
  busy.value = true
  await attempt(async () => {
    const payload: any = { ...form, kind: 'speech', protocol: 'deepseek_asr', expected_version: item.value?.version }
    if (!replaceKey.value) delete payload.api_key
    await assistantMutation('connections' + (item.value ? '/' + item.value.id : ''), payload, item.value ? 'PUT' : 'POST')
    form.api_key = ''; await load(); refresh.value++
  }, tr('语音识别配置已保存，请同时确认套餐已分配识别时长。'))
  busy.value = false
}
function prepareTest() { testId.value = crypto.randomUUID(); testing.value = true }
async function test() {
  busy.value = true
  await attempt(async () => {
    testResult.value = await api('admin/speech/test', { method: 'POST', body: JSON.stringify({ request_id: testId.value, connection_id: item.value.id, expected_version: item.value.version }) })
    testing.value = false; refresh.value++
  })
  busy.value = false
}
onMounted(load)
defineExpose({ reload: load, busy, state })
</script>
<template>
 <div class="admin-section-heading web-tools-heading"><div><h2>{{ tr('语音识别') }}</h2><p>{{ tr('录音或音频文件转为文字，适用于所有聊天模型。') }}</p></div><UiButton :disabled="busy || state.pending" :aria-label="tr('刷新语音配置')" @click="load"><RefreshCw :size="17"/>{{ tr('刷新') }}</UiButton></div>
 <UiLoadState :state="state" @retry="load"><section class="panel">
  <div class="panel-head"><h2><Mic :size="19"/> DeepSeek ASR</h2><span class="badge">{{item?.enabled?tr('已启用'):tr('未启用')}}</span></div>
  <form @submit.prevent="save"><div class="panel-body form-grid">
   <UiField><template #label>{{ tr('显示名称') }}</template><UiInput v-model="form.name" maxlength="100" required/></UiField>
   <UiField><template #label>{{ tr('API 基础地址') }}</template><UiInput v-model="form.endpoint" type="url" maxlength="2000" required/></UiField>
   <div class="span-2"><UiCheckbox v-if="item" v-model="replaceKey">{{ tr('更换 API Key') }}</UiCheckbox><UiField v-if="replaceKey"><template #label>API Key</template><UiInput v-model="form.api_key" type="password" maxlength="8192" autocomplete="new-password" :placeholder="tr('由管理员统一配置')"/></UiField><p v-else class="footnote">{{item?.key_configured?tr('密钥已加密保存，不会回显。'):tr('尚未保存密钥。')}}</p></div>
   <UiField><template #label>{{ tr('单段音频上限（秒）') }}</template><UiInput v-model.number="form.asr_max_seconds" type="number" min="1" max="120" required/></UiField>
   <UiField><template #label>{{ tr('全站每日识别时长（秒）') }}</template><UiInput v-model.number="form.asr_daily_seconds" type="number" min="0" max="100000000" required/></UiField>
   <UiField><template #label>{{ tr('同时处理的识别请求') }}</template><UiInput v-model.number="form.asr_max_concurrent" type="number" min="1" max="4" required/></UiField>
   <div class="span-2 form-stack"><UiCheckbox v-model="form.allow_private">{{ tr('允许内网 API 服务（含内网 HTTP）') }}</UiCheckbox><UiCheckbox v-model="form.enabled">{{ tr('向用户开放语音识别') }}</UiCheckbox>
    <p class="footnote">{{ tr('识别前按实际音频时长向上取整预占秒数；成功后结算，未知结果继续预占。全站日上限按 UTC 重置，包含管理测试；用户额度按套餐周期单独计算。0 表示不允许使用。') }}</p>
    <RouterLink to="/admin#members">{{ tr('配置各套餐的语音识别时长 →') }}</RouterLink>
   </div>
  </div><div class="panel-body toolbar"><UiButton class="primary" :disabled="busy">{{ tr('保存配置') }}</UiButton><UiButton type="button" :disabled="busy||!item" @click="prepareTest">{{ tr('测试连接') }}</UiButton><small v-if="item" class="muted">{{ tr('更新 {0}', dateText(item.updated_at)) }}</small></div></form>
 </section></UiLoadState>
 <p v-if="testResult" class="notice" role="status">{{ tr('{0} · {1} 秒', testResult.state==='unknown'?tr('测试结果未知，请在记录中核对'):testResult.http_status===200?tr('连接测试成功（合成静音，不验证识别准确率）'):tr('测试未成功，请检查地址、密钥与供应商余额'), ['reserved','unknown'].includes(testResult.state)?tr('预占 ')+testResult.reserved_seconds:tr('计入 ')+testResult.charged_seconds) }}</p>
 <SpeechUsageList admin :refresh="refresh"/>
 <div v-if="testing" class="modal-backdrop"><UiDialog :aria-label="tr('确认语音测试')"><div class="modal-head"><h2>{{ tr('测试语音识别连接') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭测试确认')" :disabled="busy" @click="testing=false"><X :size="20"/></UiButton></div><div class="modal-body"><p>{{ tr('将向已保存的服务发送 1 秒合成静音，不使用麦克风或用户音频。') }}</p><p class="footnote">{{ tr('供应商可能计费；占用全站日额度，单独标为管理测试，不扣个人套餐。此测试验证接口连通性，不能验证实际语音识别准确率。') }}</p></div><div class="modal-foot"><UiButton :disabled="busy" @click="testing=false">{{ tr('取消') }}</UiButton><UiButton class="primary" :disabled="busy" @click="test">{{busy?tr('测试中…'):tr('确认测试')}}</UiButton></div></UiDialog></div>
</template>
