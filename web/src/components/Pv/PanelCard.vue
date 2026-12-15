<template>
  <section class="pv-card" :class="{ 'pv-card-flush': flush }">
    <header v-if="title || $slots.extra" class="pv-card-head">
      <h3>
        {{ title }}
        <el-tag v-if="tag" size="small" type="info" effect="plain">{{ tag }}</el-tag>
        <slot name="tags" />
      </h3>
      <div class="pv-card-extra">
        <slot name="extra" />
      </div>
    </header>
    <slot />
  </section>
</template>

<script setup name="PvPanelCard">
defineProps({
  title: { type: String, default: '' },
  /** 标题右侧的小标签（如版本号、口径说明） */
  tag: { type: String, default: '' },
  /** 去掉内边距，内容由调用方控制（表格、列表贴边） */
  flush: { type: Boolean, default: false }
})
</script>

<style scoped>
.pv-card-extra {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.pv-card-flush {
  padding: 0;
}

.pv-card-flush .pv-card-head {
  padding: var(--space-4) var(--space-5) 0;
}

.pv-card-flush > :not(.pv-card-head) {
  padding: 0 var(--space-5);
}

.pv-card-flush > :last-child:not(.pv-card-head) {
  padding-bottom: var(--space-4);
}
</style>
