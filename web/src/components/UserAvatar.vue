<script setup lang="ts">
import { computed } from 'vue'
import { avatarColors, avatarIcons } from '../profile'
const props = withDefaults(defineProps<{ icon?: string; color?: string; size?: 'small' | 'medium' | 'large' }>(), { icon: 'user', color: 'sage', size: 'medium' })
const selected = computed(() => avatarIcons.find(item => item.value === props.icon) || avatarIcons[0])
const tone = computed(() => avatarColors.some(item => item.value === props.color) ? props.color : 'sage')
</script>
<template><span class="user-avatar" :class="[`avatar-tone-${tone}`, `user-avatar-${size}`]" aria-hidden="true"><component :is="selected.icon" :size="size === 'large' ? 38 : size === 'small' ? 18 : 21" :stroke-width="1.65"/></span></template>
