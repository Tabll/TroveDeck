<script setup lang="ts">
// Leave type unset so existing forms retain their explicit submit/cancel semantics.
defineProps<{ type?: 'button' | 'submit' | 'reset' }>()
</script>
<template><button class="ui-button" :type="type"><slot/></button></template>
