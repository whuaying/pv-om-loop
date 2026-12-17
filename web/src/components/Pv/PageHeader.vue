<template>
  <div class="pv-head">
    <div class="pv-head-text">
      <slot name="title">
        <h2>{{ title }}<slot name="badge" /></h2>
      </slot>
      <p v-if="description">{{ description }}</p>
    </div>
    <div v-if="$slots.actions || ($slots.more && canShowMore)" class="pv-actions">
      <slot name="actions" />
      <el-popover
        v-if="$slots.more && canShowMore"
        ref="popover"
        placement="bottom-end"
        trigger="click"
        role="dialog"
        :title="moreLabel"
        :trigger-keys="[]"
        :width="212"
        :popper-style="{ padding: '5px', maxWidth: 'calc(100vw - 24px)' }"
        :show-arrow="false"
        :hide-after="0"
        persistent
        popper-class="pv-actions-popover pv-no-print"
        @after-enter="focusAction(0)"
      >
        <template #reference>
          <el-button ref="trigger" class="pv-more-trigger pv-no-print" :type="morePrimary ? 'primary' : 'default'">
            {{ moreLabel }}<PvGlyph name="down" />
          </el-button>
        </template>
        <div
          ref="panel"
          class="pv-more-panel"
          @click="onAction"
          @keydown.esc.prevent.stop="dismiss"
          @keydown.tab="dismiss"
          @keydown.down.prevent="focusAction(1)"
          @keydown.up.prevent="focusAction(-1)"
        >
          <slot name="more" />
        </div>
      </el-popover>
    </div>
  </div>
</template>

<script setup name="PvPageHeader">
import useUserStore from '@/store/modules/user'

const props = defineProps({
  title: { type: String, default: '' },
  description: { type: String, default: '' },
  moreLabel: { type: String, default: '更多' },
  morePermission: { type: String, default: '' },
  morePrimary: Boolean
})

const user = useUserStore()
const canShowMore = computed(() => user.can(props.morePermission))
const popover = ref(null)
const trigger = ref(null)
const panel = ref(null)

function focusAction(step) {
  const actions = Array.from(panel.value?.querySelectorAll('button:not(:disabled), a[href]') || [])
  if (!actions.length) return
  const current = actions.indexOf(document.activeElement)
  const next = step && current >= 0 ? (current + step + actions.length) % actions.length : 0
  actions[next].focus({ preventScroll: true })
}

function dismiss() {
  popover.value?.hide()
  trigger.value?.$el.focus({ preventScroll: true })
}

function onAction(event) {
  if (event.target.closest('.el-button, .el-upload')) popover.value?.hide()
}

onDeactivated(() => popover.value?.hide())
</script>

<style scoped>
.pv-head-text {
  min-width: 0;
}

.pv-more-trigger .pv-glyph {
  width: 14px;
  margin-left: 5px;
}

/* ElPopover also uses its title to label the dialog for assistive technology. */
:global(.pv-actions-popover .el-popover__title) {
  display: none;
}

.pv-more-panel {
  display: grid;
  gap: 2px;
}

.pv-more-panel :deep(.el-upload) {
  display: flex;
  width: 100%;
}

.pv-more-panel :deep(.el-button) {
  justify-content: flex-start;
  width: 100%;
  min-height: 38px;
  height: auto;
  margin: 0;
  padding: 9px 12px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  box-shadow: none;
  color: var(--el-text-color-regular);
  white-space: normal;
  text-align: left;
  line-height: 1.45;
}

.pv-more-panel :deep(.el-button:hover),
.pv-more-panel :deep(.el-button:focus-visible) {
  background: var(--el-fill-color-light);
  color: var(--el-color-primary);
}
</style>
