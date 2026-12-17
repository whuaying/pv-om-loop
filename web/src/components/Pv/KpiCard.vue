<template>
  <div class="pv-kpi" :class="[tone ? 'is-' + tone : '', to ? 'is-clickable' : '']" :role="to ? 'link' : undefined" :tabindex="to ? 0 : undefined" @keydown.enter="go" @click="go">
    <div class="pv-kpi-label"><slot name="icon" />{{ label }}<PvGlyph v-if="to" name="jump" /></div>
    <div class="pv-kpi-value">
      {{ display }}<span v-if="unit && display !== '—'" class="pv-kpi-unit">{{ unit }}</span>
    </div>
    <svg v-if="showTrail" class="pv-kpi-trail" viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true">
      <polyline :points="trailPoints" />
    </svg>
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
  to: { type: String, default: '' },
  /** 近期真实采样序列（同会话内轮询值），用于卡片内迷你走势线；少于 2 个点或全部相同时不画 */
  trail: { type: Array, default: () => [] }
})

const router = useRouter()
// null / undefined / NaN 统一显示为 “—”
const display = computed(() => {
  if (props.value === null || props.value === undefined || props.value === '') return '—'
  if (typeof props.value === 'number' && Number.isNaN(props.value)) return '—'
  return props.value
})

const showTrail = computed(() => {
  const xs = props.trail.filter(v => typeof v === 'number' && !Number.isNaN(v))
  return xs.length >= 5 && Math.max(...xs) > Math.min(...xs)
})
const trailPoints = computed(() => {
  const xs = props.trail.filter(v => typeof v === 'number' && !Number.isNaN(v))
  if (xs.length < 2) return ''
  const min = Math.min(...xs), max = Math.max(...xs)
  const span = max - min || 1
  const stepX = 100 / (xs.length - 1)
  return xs.map((v, i) => `${(i * stepX).toFixed(1)},${(26 - ((v - min) / span) * 24).toFixed(1)}`).join(' ')
})

function go() {
  if (props.to) router.push(props.to)
}
</script>
