<template>
  <div class="pv-kpi" :class="[tone ? 'is-' + tone : '', to ? 'is-clickable' : '']" :role="to ? 'link' : undefined" @click="go">
    <div class="pv-kpi-label">{{ label }}</div>
    <div class="pv-kpi-value">
      {{ display }}<span v-if="unit && display !== '—'" class="pv-kpi-unit">{{ unit }}</span>
    </div>
    <div v-if="sub" class="pv-kpi-sub">{{ sub }}</div>
  </div>
</template>

<script setup name="PvKpiCard">
import { useRouter } from 'vue-router'

const props = defineProps({
  label: { type: String, required: true },
  value: { type: [String, Number], default: null },
  unit: { type: String, default: '' },
  sub: { type: String, default: '' },
  /** danger / warning / success / info，为空时使用主文字色 */
  tone: { type: String, default: '' },
  /** 点击跳转的路由 */
  to: { type: String, default: '' }
})

const router = useRouter()
// null / undefined / NaN 统一显示为 “—”
const display = computed(() => {
  if (props.value === null || props.value === undefined || props.value === '') return '—'
  if (typeof props.value === 'number' && Number.isNaN(props.value)) return '—'
  return props.value
})

function go() {
  if (props.to) router.push(props.to)
}
</script>
