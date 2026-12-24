<script setup lang="ts">
import { tr } from '../i18n.ts'
import { onUnmounted, ref } from 'vue'
import { CheckCheck, Download, KeyRound, X } from '@lucide/vue'
import { api, dateText } from '../api'
import { saveRecoveryFile, type RecoveryStatus } from '../vaultRecovery'
const props=defineProps<{recovery:RecoveryStatus; available:boolean}>()
const emit=defineEmits<{saved:[]}>()
const open=ref(false),password=ref(''),busy=ref(false),downloaded=ref(false),saved=ref(false),error=ref('')
let timer:number|undefined
let generation=0
function close(){generation++;open.value=false;password.value='';error.value='';saved.value=false;downloaded.value=false;window.clearTimeout(timer)}
function show(){close();open.value=true;timer=window.setTimeout(close,60000)}
function hidden(){if(document.hidden)close()}
document.addEventListener('visibilitychange',hidden)
onUnmounted(()=>{close();document.removeEventListener('visibilitychange',hidden)})
async function download(){
  busy.value=true;error.value='';const current=generation
  try{
    const material=await api('vault/recovery/download',{method:'POST',body:JSON.stringify({delivery_id:props.recovery.delivery_id,current_password:password.value})})
    if(current!==generation)return
    saveRecoveryFile(material);downloaded.value=true;window.clearTimeout(timer)
  }catch(e:any){if(current===generation)error.value=e.message}
  finally{password.value='';busy.value=false}
}
async function confirm(){
  if(!saved.value||!downloaded.value)return
  busy.value=true;error.value=''
  try{await api('vault/recovery/confirm',{method:'POST',body:JSON.stringify({delivery_id:props.recovery.delivery_id,saved:true})});close();emit('saved')}
  catch(e:any){error.value=e.message}
  finally{busy.value=false}
}
</script>
<template>
 <section class="panel recovery-card" :class="{'recovery-pending':recovery.state==='pending'}" :aria-label="tr('保险库恢复材料')">
  <span class="file-icon"><CheckCheck v-if="recovery.state==='saved'" :size="22"/><KeyRound v-else :size="22"/></span>
  <div class="row-main"><h3>{{recovery.state==='pending'?tr('为保险库留一份恢复文件'):recovery.state==='saved'?tr('恢复材料已离线保存'):tr('请保管好现有恢复材料')}}</h3>
   <p class="muted">{{recovery.state==='pending'?tr('保险库已准备好，可以直接使用。请下载恢复文件，保存到独立的安全位置。'):recovery.state==='saved'?tr('确认保存后，服务器已清除本次交付的临时密文。恢复时请使用你保存的文件。'):tr('这个保险库沿用原有恢复文件，本次升级不会重新生成或替换。')}}</p>
   <small v-if="recovery.confirmed_at" class="footnote">{{ tr('确认于 {0}', dateText(recovery.confirmed_at)) }}</small>
  </div>
  <UiButton v-if="recovery.state==='pending'" :disabled="!available" @click="show"><Download :size="17"/>{{ tr('下载恢复文件') }}</UiButton>
 </section>
 <div v-if="open" class="modal-backdrop" @click.self="close">
  <UiDialog as="section" class="modal" :aria-label="tr('保存保险库恢复文件')">
   <div class="modal-head"><h2>{{ tr('保存恢复文件') }}</h2><UiButton class="icon-button" data-dialog-close :aria-label="tr('关闭恢复文件窗口')" @click="close"><X :size="20"/></UiButton></div>
   <div class="modal-body form-stack">
    <p>{{ tr('此文件可配合备份恢复你的保险库。请存放在只有你能访问的安全位置，与服务器备份分开保管；不要发送给他人。') }}</p>
    <form v-if="!downloaded" class="form-stack" @submit.prevent="download">
     <UiField><template #label>{{ tr('验证当前登录密码') }}</template><UiInput v-model="password" type="password" autocomplete="current-password" required maxlength="512" autofocus/></UiField>
     <UiButton class="primary" :disabled="busy">{{busy?tr('正在准备…'):tr('验证并下载')}}<Download :size="17"/></UiButton>
    </form>
    <template v-else><div class="notice success" role="status">{{ tr('已发起下载。请在浏览器下载记录中确认文件已保存。') }}</div><p class="footnote">{{ tr('确认后网页将不再提供此文件的下载。文件未保存成功时，可重新验证并下载。') }}</p><UiCheckbox v-model="saved">{{ tr('我已检查下载的文件，并保存到安全位置') }}</UiCheckbox><UiButton class="text-button" :disabled="busy" @click="show">{{ tr('重新下载') }}</UiButton></template>
    <p v-if="error" class="inline-error" role="alert">{{error}}</p>
   </div>
   <div class="modal-foot"><UiButton :disabled="busy" @click="close">{{ tr('稍后处理') }}</UiButton><UiButton v-if="downloaded" class="primary" :disabled="busy||!saved" @click="confirm">{{busy?tr('正在确认…'):tr('确认已安全保存')}}</UiButton></div>
  </UiDialog>
 </div>
</template>
<style scoped>
.modal-body{align-content:start}
.modal-body p{margin:0;line-height:1.75}
.modal-body .notice{margin:0}
.recovery-card{display:flex;align-items:center;gap:16px;padding:22px;margin-bottom:24px}
.recovery-pending{background:var(--surface-soft)}
.recovery-card h3{margin:0 0 6px}
.recovery-card p{margin:0;line-height:1.65}
.recovery-card .footnote{display:block;margin-top:8px}
@media(max-width:640px){.recovery-card{align-items:flex-start;flex-wrap:wrap;padding:18px}.recovery-card>.row-main{min-width:0;flex:1 1 calc(100% - 64px)}.recovery-card>button{width:100%}}
</style>
