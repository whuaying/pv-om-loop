<template>
  <div class="pv-head">
    <div class="pv-head-text">
      <slot name="title">
        <h2>{{ title }}<slot name="badge" /></h2>
      </slot>
      <p v-if="description">{{ description }}</p>
    </div>
    <div v-if="$slots.actions" class="pv-actions">
      <slot name="actions" />
    </div>
  </div>
</template>

<script setup name="PvPageHeader">
defineProps({
  title: { type: String, default: '' },
  description: { type: String, default: '' }
})
</script>

<style scoped>
.pv-head-text {
  min-width: 0;
}
</style>
