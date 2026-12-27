<script setup lang="ts">
import { tr } from '../i18n.ts'
import { onMounted, ref } from 'vue'
import { Mail, TriangleAlert } from '@lucide/vue'
import { api, attempt, dateText } from '../api'
import { membershipMutation } from '../membershipApi'
import { useReadState } from '../readState'
const data=ref<any>(null),email=ref(''),password=ref(''),busy=ref(false),notice=ref(''),{state,run}=useReadState()
async function load(){await run(()=>api('auth/recovery-email'),value=>{data.value=value})}
async function send(){busy.value=true;notice.value='';await attempt(async()=>{const r=await membershipMutation('auth/recovery-email',{email:email.value,password:password.value,expected_version:data.value.version});notice.value=r.message;password.value=''});busy.value=false}
onMounted(load)
</script>
<template>
  <section class="panel" id="recovery-email">
    <div class="panel-head"><h2><Mail :size="18" aria-hidden="true"/>{{ tr('账户找回邮箱') }}</h2></div>
    <UiLoadState :state="state" @retry="load">
      <div v-if="data" class="panel-body form-stack">
        <p v-if="data.verified_at">{{ tr('已验证') }} <strong>{{data.email}}</strong> · {{dateText(data.verified_at)}}</p>
        <p v-else class="muted">{{ tr('绑定并验证邮箱后，可以在忘记登录密码时自行找回账户。') }}</p>
        <p v-if="!data.available" class="notice warning">
          <TriangleAlert :size="16" aria-hidden="true"/>{{ tr('管理员尚未启用找回邮件服务，请保管好当前登录信息。') }}
        </p>
        <form v-else class="form-grid" @submit.prevent="send">
          <UiField>
            <template #label>{{data.verified_at?tr('新邮箱'):tr('邮箱地址')}}</template>
            <UiInput v-model="email" type="email" autocomplete="email" required maxlength="254"/>
          </UiField>
          <UiField>
            <template #label>{{ tr('确认当前密码') }}</template>
            <UiInput v-model="password" type="password" autocomplete="current-password" required maxlength="512"/>
          </UiField>
          <div class="span-2 settings-actions">
            <UiButton type="submit" :disabled="busy">{{busy?tr('正在发送…'):tr('发送验证邮件')}}</UiButton>
          </div>
        </form>
        <p v-if="notice" class="notice success" role="status">{{notice}}</p>
        <p class="footnote">{{ tr('更换邮箱需在新邮箱中确认；确认前原邮箱继续有效。找回登录密码不会替代保险库恢复材料，请另行妥善保存。') }}</p>
      </div>
    </UiLoadState>
  </section>
</template>
