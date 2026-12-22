<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, ArrowUpRight, Layers2, X } from '@lucide/vue'
import AuthForm from '../components/AuthForm.vue'
import ParticleVault from '../components/ParticleVault.vue'
import { ui } from '../api'
import type { VaultModule } from '../publicHome/motion'
import '../publicHome/publicHome.css'

const route = useRoute(), router = useRouter()
const modal = ref<'login' | 'register' | 'security' | null>(null), busy = ref(false)
const selected = ref<VaultModule | null>(null), vault = ref<InstanceType<typeof ParticleVault>>()
const modules: {id: VaultModule; name: string; description: string}[] = [
  {id: 'knowledge', name: '知识', description: '让想法相遇，让知识生长。'},
  {id: 'data', name: '数据', description: '分散的资料，形成清晰的连接。'},
  {id: 'finance', name: '财务', description: '每一笔记录，都有清晰的去向。'},
]
const description = computed(() => modules.find(item => item.id === selected.value)?.description || '彼此连接，各有边界。')
function open(kind: 'login' | 'register' | 'security') { ui.error = ''; modal.value = kind }
async function close() {
  if (busy.value) return
  modal.value = null; ui.error = ''
  if (route.params.page) await router.replace('/')
}
function explore() { selected.value = null; vault.value?.explore() }
function home() { selected.value = null; vault.value?.resetView(); window.scrollTo({top: 0}) }
// Saved business links require authentication, then continue at the exact URL.
watch(() => route.fullPath, () => { modal.value = route.params.page ? 'login' : null }, {immediate: true})
const previousTitle = document.title
document.title = 'KnowledgeCenter · 你的私密空间'
onUnmounted(() => { document.title = previousTitle })
</script>

<template>
  <div class="public-home">
    <header class="public-header">
      <UiButton type="button" class="public-brand" aria-label="KnowledgeCenter 首页" @click="home"><Layers2 :size="21" :stroke-width="1.5" aria-hidden="true"/>KnowledgeCenter</UiButton>
      <nav aria-label="首页导航"><UiButton type="button" class="public-quiet" @click="explore">探索空间</UiButton><UiButton type="button" class="public-quiet" @click="open('security')">安全与隐私</UiButton></nav>
      <UiButton type="button" class="public-login" @click="open('login')">登录<ArrowUpRight :size="16" aria-hidden="true"/></UiButton>
    </header>
    <main class="public-hero">
      <section class="public-copy" aria-labelledby="public-title">
        <span class="public-eyebrow">YOUR KNOWLEDGE. YOUR SPACE.</span>
        <h1 id="public-title">让重要的内容，<br><span>始终属于你。</span></h1>
        <p>知识、数据与财务，安放于一个私密空间。<br>由 AI 串联，由你掌控。</p>
        <div class="public-actions"><UiButton type="button" class="public-primary" @click="open('register')">开始使用<ArrowRight :size="16" aria-hidden="true"/></UiButton><UiButton type="button" class="public-quiet" @click="explore">探索你的空间</UiButton></div>
        <div class="public-explore">
          <div class="public-modules" role="group" aria-label="探索内部内容"><template v-for="(item, index) in modules" :key="item.id"><span v-if="index" aria-hidden="true">/</span><UiButton type="button" :aria-pressed="selected === item.id" @click="selected = selected === item.id ? null : item.id">{{ item.name }}</UiButton></template></div>
          <p class="public-description" aria-live="polite">{{ description }}</p>
        </div>
      </section>
      <ParticleVault ref="vault" :selected="selected" :suspended="modal !== null"/>
    </main>
    <footer class="public-footer"><span>一个空间，有序安放。</span><UiButton type="button" class="public-trust" aria-label="了解独立权限、操作审批和凭据加密" @click="open('security')"><span>独立权限</span><span>操作审批</span><span>凭据加密</span></UiButton></footer>

    <div v-if="modal" class="modal-backdrop public-backdrop" @click.self="close">
      <UiDialog class="public-dialog" :show-error="false" :aria-label="modal === 'security' ? '安全与隐私' : '账户登录与注册'">
        <div class="public-dialog-top"><span>KnowledgeCenter</span><UiButton type="button" class="icon-button" aria-label="关闭对话框" :disabled="busy" @click="close"><X :size="19" aria-hidden="true"/></UiButton></div>
        <div class="modal-body">
          <section v-if="modal === 'security'" class="public-security"><span class="public-eyebrow">SECURE BY DESIGN</span><h2>边界清晰，安心使用。</h2><dl><dt>属于你的空间</dt><dd>文档、账本、凭据和待办按账户权限访问。资料可分别设置是否参与检索。</dd><dt>操作由你决定</dt><dd>智能助手受已选工具范围与账户权限约束，敏感操作需要你允许后才能继续。</dd><dt>凭据独立加密</dt><dd>凭据保存在加密保险库中，恢复材料由你下载保管。原件和备份的存储位置由管理员配置。</dd><dt>清楚数据的去向</dt><dd>使用管理员接入的云端 AI 或外部工具时，必要的请求内容会发送至对应服务。请按资料的敏感程度选择模型与工具。</dd></dl><UiButton type="button" class="public-primary full" @click="close">知道了</UiButton></section>
          <AuthForm v-else :key="modal" :initial-mode="modal" @busy="busy = $event"/>
        </div>
      </UiDialog>
    </div>
  </div>
</template>
