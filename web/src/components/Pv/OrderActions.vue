<template>
  <div v-if="userStore.can('order:transition')" class="pv-order-actions">
    <template v-if="actions.length">
      <el-button
        v-for="(item, index) in primary"
        :key="item.action + index"
        :type="item.type"
        :size="size"
        :loading="busy"
        @click="run(item)"
      >
        {{ item.label }}
      </el-button>

      <el-dropdown v-if="more.length" trigger="click" @command="run">
        <el-button :size="size" :loading="busy">更多<el-icon class="el-icon--right"><arrow-down /></el-icon></el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item v-for="(item, index) in more" :key="item.action + index" :command="item">{{ item.label }}</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </template>

    <el-tag v-else-if="order && order.status === '待复核'" type="info">等待复飞结果</el-tag>
    <el-tag v-else-if="order && order.status === '已关闭'" type="success">工单已关闭</el-tag>
  </div>
</template>

<script setup name="PvOrderActions">
import { ArrowDown } from '@element-plus/icons-vue'
import useUserStore from '@/store/modules/user'
import useStationStore from '@/store/modules/station'
import { orderActions } from '@/utils/status'

const props = defineProps({
  order: { type: Object, default: null },
  size: { type: String, default: 'default' }
})

const userStore = useUserStore()
const station = useStationStore()
const busy = ref(false)

const actions = computed(() => orderActions(props.order))
const primary = computed(() => actions.value.filter(a => !a.more))
const more = computed(() => actions.value.filter(a => a.more))

async function run(item) {
  if (busy.value || !props.order) return
  busy.value = true
  try {
    await station.transition(props.order.id, item.action, item.extra || {})
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.pv-order-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.pv-order-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}
</style>
