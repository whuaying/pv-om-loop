import useSettingsStore from '@/store/modules/settings'

/** 图表配色跟随亮暗主题；与 tokens.scss 的中性色保持一致 */
const PALETTES = {
  light: {
    text: '#64748b',
    axis: '#cbd5e1',
    line: '#e8eef5',
    tooltipBg: '#ffffff',
    series: ['#2563eb', '#0e7490', '#f59e0b', '#16a34a', '#dc2626', '#7c3aed', '#64748b']
  },
  dark: {
    text: '#94a3b8',
    axis: '#3e5071',
    line: '#31405e',
    tooltipBg: '#1f2c44',
    series: ['#60a5fa', '#22d3ee', '#fbbf24', '#4ade80', '#f87171', '#a78bfa', '#94a3b8']
  }
}

const STATUS_COLORS = {
  danger: ['#ef4444', '#f97316'],
  warning: ['#f59e0b', '#fbbf24'],
  success: ['#16a34a', '#22c55e'],
  info: ['#2563eb', '#38bdf8']
}

/** 在组件的 computed 中使用，主题切换时图表配色自动更新 */
export function useChartTheme() {
  const settings = useSettingsStore()
  return computed(() => (settings.isDark ? PALETTES.dark : PALETTES.light))
}

export { PALETTES, STATUS_COLORS }
