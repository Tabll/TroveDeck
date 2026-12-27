<script setup lang="ts">
import { tr } from '../i18n.ts'
import { computed, onMounted, ref } from 'vue'
import { Check, RefreshCw, UserRound } from '@lucide/vue'
import { api, command, ui } from '../api'
import { avatarColors, avatarIcons, profileDraft, profileName } from '../profile'
import { useReadState } from '../readState'
import UserAvatar from './UserAvatar.vue'
import UiChoiceGrid from './ui/UiChoiceGrid.vue'

const { state, run } = useReadState()
const owner = ui.user.user_id
const baseline = ref({ ...ui.user }), draft = ref(profileDraft(ui.user)), busy = ref(false), error = ref(''), conflict = ref(false)
const dirty = computed(() => JSON.stringify(draft.value) !== JSON.stringify(profileDraft(baseline.value)))
function reset() { draft.value = profileDraft(baseline.value); error.value = ''; conflict.value = false }
async function load() {
  await run(() => api('auth/me'), user => {
    if (user.user_id !== owner || ui.user?.user_id !== owner) return
    ui.user = user
    baseline.value = { ...user }
    reset()
  })
}
async function save() {
  if (busy.value || !dirty.value) return
  busy.value = true; error.value = ''; conflict.value = false; ui.message = ''
  try {
    const result = await command('profile_update', { ...draft.value, expected_version: baseline.value.profile_version })
    if (ui.user?.user_id !== result.user_id) return
    const renamed = baseline.value.username !== result.username
    Object.assign(ui.user, result); baseline.value = { ...ui.user }; reset()
    ui.message = renamed ? tr('个人资料已保存。下次登录请使用新用户名。') : tr('个人资料已保存。')
  } catch (cause: any) {
    error.value = cause.message === 'Failed to fetch' ? tr('网络未连接，保存结果尚未确认。恢复连接后可重试。') : cause.message
    conflict.value = cause.code === 'version_conflict'
  } finally { busy.value = false }
}
onMounted(load)
</script>

<template>
  <section id="profile" class="panel profile-panel" aria-labelledby="profile-title">
    <div class="panel-head"><div><h2 id="profile-title"><UserRound :size="18" aria-hidden="true"/>{{ tr('个人资料') }}</h2><p class="footnote">{{ tr('让工作台更像你。') }}</p></div></div>
    <UiLoadState :state="state" :loading-text="tr('正在读取个人资料…')" @retry="load()">
      <form class="profile-layout" @submit.prevent="save">
        <div class="profile-preview"><span class="eyebrow">{{ tr('你的工作台名片') }}</span><UserAvatar :icon="draft.avatar_icon" :color="draft.avatar_color" size="large"/><strong>{{ profileName(draft) }}</strong><span class="profile-handle">@{{ draft.username || tr('用户名') }}</span><p>{{ tr('一个图标，一点个性。') }}<br>{{ tr('在工作台中，随处认出你。') }}</p><span class="profile-preview-label">{{ dirty ? tr('未保存的预览') : tr('当前个人资料') }}</span></div>
        <div class="profile-fields">
          <fieldset class="profile-fieldset" :disabled="busy || state.pending">
            <div class="form-grid">
              <UiField><template #label>{{ tr('显示名称') }}</template><UiInput v-model="draft.display_name" maxlength="80" autocomplete="nickname" :placeholder="tr('希望怎么称呼你？')" aria-describedby="display-name-help"/><p id="display-name-help" class="footnote">{{ tr('用于工作台展示，留空时使用用户名。') }}</p></UiField>
              <UiField><template #label>{{ tr('登录用户名') }}</template><UiInput v-model="draft.username" required maxlength="80" autocomplete="username" autocapitalize="none" spellcheck="false" aria-describedby="username-help"/><p id="username-help" class="footnote">{{ tr('1–80 位字母、数字、中文或 . _ -，区分大小写。修改后请用新用户名登录。') }}</p></UiField>
            </div>
            <div class="profile-choice"><span class="ui-label">{{ tr('选择头像图标') }}</span><UiChoiceGrid v-model="draft.avatar_icon" :label="tr('头像图标')" :options="avatarIcons" :disabled="busy"><template #default="{ option }"><component :is="avatarIcons.find(item => item.value === option.value)!.icon" :size="23" :stroke-width="1.7"/></template></UiChoiceGrid></div>
            <div class="profile-choice"><span class="ui-label">{{ tr('选择头像配色') }}</span><UiChoiceGrid v-model="draft.avatar_color" class="profile-colors" :label="tr('头像配色')" :options="avatarColors" :disabled="busy"><template #default="{ option, selected }"><span class="profile-color-dot" :class="`avatar-tone-${option.value}`"><Check v-if="selected" :size="15"/></span><span>{{ option.label }}</span></template></UiChoiceGrid></div>
          </fieldset>
          <div v-if="error" class="inline-error" role="alert">{{ error }}<template v-if="conflict"><p>{{ tr('重新载入会替换当前未保存的编辑。') }}</p><UiButton type="button" :disabled="busy || state.pending" @click="load"><RefreshCw :size="15"/>{{ tr('载入最新资料') }}</UiButton></template></div>
          <div class="profile-actions"><span class="footnote" aria-live="polite">{{ dirty ? tr('有未保存的更改') : tr('所有更改已保存') }}</span><div><UiButton type="button" :disabled="!dirty || busy || state.pending" @click="reset">{{ tr('还原更改') }}</UiButton><UiButton type="submit" class="primary" :disabled="!dirty || busy || state.pending"><Check :size="16"/>{{ busy ? tr('正在保存…') : tr('保存个人资料') }}</UiButton></div></div>
        </div>
      </form>
    </UiLoadState>
  </section>
</template>
