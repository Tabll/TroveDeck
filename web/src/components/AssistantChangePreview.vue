<script setup lang="ts">
import { tr } from '../i18n.ts'
defineProps<{diff:any}>()
</script>
<template>
 <div class="assistant-change-preview" :aria-label="tr('文档改动预览')">
  <p v-if="diff.title.before!==diff.title.after" class="footnote">{{ tr('标题：') }}<del>{{diff.title.before}}</del> → <ins>{{diff.title.after}}</ins></p>
  <p v-if="diff.images_changed" class="footnote">{{ tr('图片有变化，请在保存后的编辑器中核对图片。') }}</p>
  <p v-if="diff.truncated" role="alert" class="inline-error">{{ tr('原文过长，预览未展示全部内容。请在文档编辑器核对。') }}</p>
  <div class="assistant-diff-legend"><span>{{ tr('− 原文') }}</span><span>{{ tr('＋ 建议') }}</span></div>
  <template v-for="(block,index) in diff.blocks" :key="index"><details v-if="block.kind==='equal'&&block.before.length>6"><summary>{{ tr('{0} 行未改动内容', block.before.length) }}</summary><pre>{{block.before.join('\n')}}</pre></details><pre v-else-if="block.kind==='equal'">{{block.before.join('\n')}}</pre><template v-else><pre v-if="block.before.length" class="assistant-diff-before">{{block.before.map((line:string)=>'− '+line).join('\n')}}</pre><pre v-if="block.after.length" class="assistant-diff-after">{{block.after.map((line:string)=>'＋ '+line).join('\n')}}</pre></template></template>
 </div>
</template>
