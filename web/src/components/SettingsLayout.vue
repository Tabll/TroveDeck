<script setup lang="ts">
import { computed, onUnmounted, ref, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import '../settings.css'

type Section = { id: string; label: string; icon: Component; divider?: boolean; description?: string }
const props = defineProps<{
  title: string
  navigationLabel: string
  sections: readonly Section[]
  section: string
}>()
const route = useRoute(), router = useRouter()
const active = computed(() => props.sections.find(item => item.id === props.section) ?? props.sections[0])
const options = computed(() => props.sections.map(({ id, label }) => ({ value: id, label })))
const target = (id: string) => ({ path: route.path, query: route.query, hash: '#' + id })
function selectSection(id: string | number | null) {
  if (typeof id === 'string' && id !== active.value.id) void router.push(target(id))
}

const compact = window.matchMedia('(max-width: 767px)')
const mobile = ref(compact.matches)
function resize() { mobile.value = compact.matches }
compact.addEventListener('change', resize)
onUnmounted(() => compact.removeEventListener('change', resize))
</script>

<template>
  <div class="settings-page">
    <template v-if="mobile">
      <h1 class="screen-reader">{{ title }}</h1>
      <div class="settings-switcher">
        <component :is="active.icon" :size="18" aria-hidden="true"/>
        <UiSelect list-class="settings-options" :aria-label="navigationLabel" :model-value="active.id"
          :options="options" @change="selectSection"/>
        <slot name="mobile-actions"/>
      </div>
    </template>
    <template v-else>
      <div class="page-heading">
        <h1>{{ title }}</h1>
        <slot name="actions"/>
      </div>
      <nav class="settings-nav" :aria-label="navigationLabel">
        <RouterLink v-for="item in sections" :key="item.id" :to="target(item.id)" custom v-slot="{ href, navigate }">
          <a :href="href" :class="{ divider: item.divider }" :title="item.description"
            :aria-current="active.id === item.id ? 'page' : undefined" @click="navigate">
            <component :is="item.icon" :size="18" aria-hidden="true"/>{{ item.label }}
          </a>
        </RouterLink>
      </nav>
    </template>
    <!-- Keep the actual panel mounted across screen-size changes. -->
    <section class="settings-content" :aria-label="active.label">
      <slot :current="active.id"/>
    </section>
  </div>
</template>
