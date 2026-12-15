<template>
  <div v-if="order" class="pv-order-detail">
    <el-descriptions :column="1" border size="small" class="pv-order-desc">
      <el-descriptions-item label="位置">{{ order.location }}</el-descriptions-item>
      <el-descriptions-item v-if="order.deviceCode" label="设备编码">
        <span class="pv-mono">{{ order.deviceCode }}</span>
      </el-descriptions-item>
      <el-descriptions-item label="责任人">{{ order.assignee || '待派发' }}</el-descriptions-item>
      <el-descriptions-item label="优先级">
        <el-tag size="small" :type="order.priority === '紧急' ? 'danger' : 'warning'" effect="plain">{{ order.priority }}</el-tag>
      </el-descriptions-item>
      <el-descriptions-item label="损失估算">{{ order.lossKwhPerDay ? order.lossKwhPerDay + ' kWh/日' : '—' }}</el-descriptions-item>
      <el-descriptions-item label="处理建议">{{ order.recommendation || '—' }}</el-descriptions-item>
      <el-descriptions-item label="备件/工器具">{{ spareParts }}</el-descriptions-item>
      <el-descriptions-item label="处理结果">{{ order.result ? order.result.note : '尚未提交' }}</el-descriptions-item>
      <el-descriptions-item v-if="order.recoveryMetrics" label="处理后指标">{{ metricsText(order.recoveryMetrics) }}</el-descriptions-item>
      <el-descriptions-item v-if="order.cleaningEffect && !order.recoveryMetrics" label="清洁效果">{{ metricsText(order.cleaningEffect) }}</el-descriptions-item>
      <el-descriptions-item label="复飞验证">
        <el-tag size="small" :type="verify.type" effect="light">{{ verify.text }}</el-tag>
      </el-descriptions-item>
      <el-descriptions-item v-if="order.externalIds?.eam" label="外部单号">
        <span class="pv-mono">EAM {{ order.externalIds.eam }}<template v-if="order.externalIds.pms"> · PMS {{ order.externalIds.pms }}</template></span>
      </el-descriptions-item>
    </el-descriptions>
  </div>
</template>

<script setup name="PvOrderDetail">
import { metricsText, verifyState } from '@/utils/status'

const props = defineProps({
  order: { type: Object, default: null }
})

const spareParts = computed(() => {
  const parts = props.order?.spareParts || []
  return parts.length ? parts.join('、') : '派发后自动带出'
})
const verify = computed(() => verifyState(props.order || {}))
</script>

<style scoped>
.pv-order-desc :deep(.el-descriptions__label) {
  width: 7em;
  flex-shrink: 0;
  color: var(--text-secondary);
  font-weight: 400;
}

.pv-order-desc :deep(.el-descriptions__content) {
  overflow-wrap: anywhere;
}
</style>
