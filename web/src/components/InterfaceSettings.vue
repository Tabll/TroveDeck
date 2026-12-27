<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronRight, Sparkles, X } from '@lucide/vue'
import { marks, type Layout, type Mark } from '../assistantAppearance'
import { tr } from '../i18n.ts'
import AssistantMark from './AssistantMark.vue'
import AssistantMotionPicker from './AssistantMotionPicker.vue'
import LanguageSwitch from './LanguageSwitch.vue'

defineProps<{ layout: Layout }>()
const mark = defineModel<Mark>('mark', { required: true })
const reduced = defineModel<boolean>('reduced', { required: true })
const selected = computed(() => marks.find(item => item.id === mark.value)!.name)
const motionOpen = ref(false)
</script>

<template>
  <div class="panel interface-settings">
    <LanguageSwitch settings/>
    <section class="preference-row" aria-labelledby="motion-title">
      <div>
        <h2 id="motion-title"><Sparkles :size="18" aria-hidden="true"/>{{ tr('思考与工具动效') }}</h2>
        <p>{{ tr('可预览或减少动效。选择按账户保存在此浏览器。') }}</p>
      </div>
      <UiButton type="button" class="motion-choice" aria-haspopup="dialog" :title="tr('选择思考动效')"
        aria-labelledby="motion-title motion-selection" @click="motionOpen = true">
        <AssistantMark :kind="mark" :size="18"/>
        <span id="motion-selection">{{ selected }}<small v-if="reduced">{{ tr('已减少动态效果') }}</small></span>
        <ChevronRight :size="16" aria-hidden="true"/>
      </UiButton>
    </section>
  </div>
  <div v-if="motionOpen" class="modal-backdrop compact-backdrop" @click.self="motionOpen = false">
    <UiDialog class="compact-dialog motion-dialog" :aria-label="tr('思考与工具动效')">
      <div class="modal-head">
        <h2>{{ tr('思考与工具动效') }}<small class="motion-disclaimer" :title="tr('不会调用模型或工具')">{{ tr('本地预览') }}</small></h2>
        <UiButton type="button" class="icon-button" data-dialog-close :aria-label="tr('关闭动效预览')" @click="motionOpen = false">
          <X :size="18"/>
        </UiButton>
      </div>
      <div class="motion-scroll">
        <AssistantMotionPicker v-model:mark="mark" v-model:reduced="reduced" :layout="layout" @close="motionOpen = false"/>
      </div>
    </UiDialog>
  </div>
</template>
