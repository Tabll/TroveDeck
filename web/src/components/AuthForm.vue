<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowUpRight, ShieldCheck } from '@lucide/vue'
import { api, attempt, ui } from '../api'
import { membershipMutation } from '../membershipApi'
import { bytes, quantity } from '../membership'
const props = withDefaults(defineProps<{initialMode?: 'login' | 'register'}>(), {initialMode: 'login'})
const emit = defineEmits<{busy: [value: boolean]}>()
const username=ref(''),password=ref(''),confirm=ref(''),displayName=ref(''),registering=ref(false),busy=ref(false),options=ref<any>(null)
const checking = ref(props.initialMode === 'register'), registrationNotice = ref('')
const router=useRouter()
async function submit() {
  if (busy.value || checking.value) return
  busy.value = true; emit('busy', true)
  try {
    await attempt(async () => {
      if (registering.value) {
        if (!options.value?.enabled) throw new Error('当前暂未开放自主注册。')
        if (password.value !== confirm.value) throw new Error('两次输入的密码不一致')
        const result = await membershipMutation('auth/register', {username: username.value, password: password.value, display_name: displayName.value})
        username.value = result.username; registering.value = false
        ui.message = '账户已创建，正在登录。'
      }
      const login = await api('auth/login', {method: 'POST', body: JSON.stringify({username: username.value, password: password.value})})
      password.value = ''; confirm.value = ''; ui.user = await api('auth/me'); ui.message = ''
      if (login.vault_recovery_pending) await router.push('/secrets')
    })
  } finally { busy.value = false; emit('busy', false) }
}
function toggle() {
  registering.value = options.value?.enabled && !registering.value
  ui.error = ''; password.value = ''; confirm.value = ''; registrationNotice.value = ''
}
onMounted(async () => {
  try {
    options.value = await api('auth/registration')
    if (props.initialMode === 'register') {
      registering.value = options.value.enabled
      if (!options.value.enabled) registrationNotice.value = '暂未开放自主注册，可使用已有账户登录。'
    }
  } catch {
    if (props.initialMode === 'register') registrationNotice.value = '暂时无法获取注册状态。已有账户仍可登录，稍后可重新尝试注册。'
  } finally { checking.value = false }
})
</script>
<template>
 <section class="login-card"><span class="eyebrow">{{registering?'从这里开始':'欢迎回来'}}</span><h2>{{registering?'创建你的工作台':'登录个人工作台'}}</h2><p class="muted">{{registering?'免费开始，整理属于你的知识与日常。':'从这里继续你的计划。'}}</p><p v-if="checking" class="public-auth-status" role="status">正在确认注册状态…</p><p v-else-if="registrationNotice" class="public-auth-status" role="status">{{registrationNotice}}</p><form v-if="!checking" @submit.prevent="submit"><UiField><template #label>用户名</template><UiInput v-model="username" autocomplete="username" required :minlength="registering?3:undefined" :maxlength="registering?40:80" :pattern="registering?'[a-zA-Z0-9][a-zA-Z0-9_.-]+':undefined" :placeholder="registering?'3–40 位字母、数字、点、横线或下划线':'输入用户名'"/></UiField><UiField v-if="registering"><template #label>显示名称（可选）</template><UiInput v-model="displayName" autocomplete="nickname" maxlength="80" placeholder="你希望如何被称呼"/></UiField><UiField><template #label>密码{{registering?'（至少 12 位）':''}}</template><UiInput v-model="password" type="password" :autocomplete="registering?'new-password':'current-password'" required :minlength="registering?12:undefined" maxlength="512" placeholder="输入密码"/></UiField><UiField v-if="registering"><template #label>确认密码</template><UiInput v-model="confirm" type="password" autocomplete="new-password" required minlength="12" maxlength="512" placeholder="再次输入密码"/></UiField><p v-if="registering&&options" class="registration-plan">免费套餐：{{quantity(options.free_plan.limits.token_limit)}} Token / {{options.free_plan.limits.cycle_days}} 天 · {{bytes(options.free_plan.limits.storage_bytes)}} 文档空间</p><p v-if="ui.error" role="alert" class="inline-error">{{ui.error}}</p><UiButton class="primary full" :disabled="busy">{{busy?'正在处理…':registering?'创建账户':'进入工作台'}}<ArrowUpRight :size="18"/></UiButton></form><UiButton v-if="!checking && (options?.enabled||registering)" type="button" class="text-button full auth-toggle" :disabled="busy" @click="toggle">{{registering?'已有账户？返回登录':'没有账户？免费注册'}}</UiButton><RouterLink v-if="!registering" to="/recover" class="auth-recovery-link">忘记密码？</RouterLink><p class="login-foot"><ShieldCheck :size="15"/>{{registering?'账户由你掌控，用量清晰可查':'会话受保护，按账户隔离数据'}}</p></section>
</template>
