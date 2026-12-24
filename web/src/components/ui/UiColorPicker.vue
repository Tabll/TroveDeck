<script setup lang="ts">
import { tr } from '../../i18n.ts'
import { computed, ref, watch } from 'vue'
import { defaultThemeColor, hexToHsl, hslToHex, normalizeThemeColor } from '../../theme'
const props = defineProps<{ disabled?: boolean }>()
const model = defineModel<string>({ required: true })
const hsl = ref(hexToHsl(model.value)), lastSliderColor = ref('')
const valid = computed(() => normalizeThemeColor(model.value))
const axes = computed(() => [ { key:'h' as const, label:tr('色相'), max:359, unit:'°' }, { key:'s' as const, label:tr('饱和度'), max:100, unit:'%' }, { key:'l' as const, label:tr('明度'), max:100, unit:'%' } ])
const tracks = computed(() => ({
  h: 'linear-gradient(to right, ' + [0,60,120,180,240,300,360].map(h => hslToHex(h, 85, 50)).join(', ') + ')',
  s: `linear-gradient(to right, ${hslToHex(hsl.value.h, 0, hsl.value.l)}, ${hslToHex(hsl.value.h, 100, hsl.value.l)})`,
  l: `linear-gradient(to right, ${hslToHex(hsl.value.h, hsl.value.s, 0)}, ${hslToHex(hsl.value.h, hsl.value.s, 50)}, ${hslToHex(hsl.value.h, hsl.value.s, 100)})`,
}))
watch(model, value => { if (value !== lastSliderColor.value && normalizeThemeColor(value)) hsl.value = hexToHsl(value) })
function slide(key: 'h'|'s'|'l', event: Event) {
  hsl.value[key] = Number((event.target as HTMLInputElement).value)
  lastSliderColor.value = hslToHex(hsl.value.h, hsl.value.s, hsl.value.l)
  model.value = lastSliderColor.value
}
</script>
<template>
  <div class="ui-color-picker">
    <div class="theme-custom-value"><span class="theme-custom-swatch" :style="{background:valid || defaultThemeColor}" aria-hidden="true"/><UiField><template #label>{{ tr('自定义颜色') }}</template><UiInput v-model="model" :disabled="props.disabled" maxlength="7" placeholder="#2d624c" spellcheck="false" autocapitalize="none" :aria-invalid="!valid"/><p class="footnote" :class="{'theme-invalid':!valid}">{{valid ? tr('输入六位 HEX 色值，或使用下方调色条。') : tr('请输入 # 开头的六位颜色，例如 #3b5ccc。')}}</p></UiField></div>
    <label v-for="axis in axes" :key="axis.key" class="theme-color-axis"><span>{{axis.label}}</span><input type="range" :aria-label="axis.label" :aria-valuetext="hsl[axis.key]+axis.unit" :disabled="props.disabled" min="0" :max="axis.max" step="1" :value="hsl[axis.key]" :style="{'--color-track':tracks[axis.key]}" @input="slide(axis.key,$event)"><output>{{hsl[axis.key]}}{{axis.unit}}</output></label>
  </div>
</template>
