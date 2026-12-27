<script setup lang="ts">
import { ref } from 'vue'
import { KeyRound } from '@lucide/vue'
import { api, attempt, ui } from '../api'
import { tr } from '../i18n.ts'
import AccountRecovery from './AccountRecovery.vue'

const current = ref(''), password = ref('')
async function changePassword() {
  await attempt(async () => {
    await api('auth/password', { method: 'POST', body: JSON.stringify({ current_password: current.value, new_password: password.value }) })
    current.value = ''
    password.value = ''
    ui.user = null
  })
}
</script>

<template>
  <AccountRecovery/>
  <section class="panel">
    <div class="panel-head"><h2><KeyRound :size="18" aria-hidden="true"/>{{ tr('登录安全') }}</h2></div>
    <form class="panel-body form-grid" @submit.prevent="changePassword">
      <UiField><template #label>{{ tr('当前密码') }}</template><UiInput v-model="current" type="password" autocomplete="current-password" required/></UiField>
      <UiField><template #label>{{ tr('新密码（至少 12 个字符）') }}</template><UiInput v-model="password" type="password" autocomplete="new-password" minlength="12" required/></UiField>
      <div class="span-2 settings-actions"><UiButton type="submit">{{ tr('修改密码并退出所有会话') }}</UiButton></div>
    </form>
  </section>
</template>
