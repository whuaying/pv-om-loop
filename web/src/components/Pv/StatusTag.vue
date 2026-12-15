<template>
  <el-tag :type="type" size="small" effect="light" class="pv-status-tag">{{ status }}</el-tag>
</template>

<script setup name="PvStatusTag">
import { statusType } from '@/utils/status'

const props = defineProps({
  status: { type: [String, Number], default: '' }
})

const type = computed(() => statusType(String(props.status ?? '')))
</script>

<style scoped>
.pv-status-tag {
  font-weight: 500;
}
</style>
