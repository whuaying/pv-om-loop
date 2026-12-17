<template>
  <div ref="el" class="pv-echart" :style="{ height: typeof height === 'number' ? height + 'px' : height }" />
</template>

<script setup name="PvEChart">
import echarts from '@/utils/echarts'
import { useResizeObserver } from '@vueuse/core'
import useSettingsStore from '@/store/modules/settings'

const props = defineProps({
  /** ECharts option，随数据与主题变化自动更新 */
  option: { type: Object, default: () => ({}) },
  height: { type: [String, Number], default: 280 },
  /** 主题切换时是否整体重建（默认开启，保证配色与底色一致） */
  rebuildOnTheme: { type: Boolean, default: true }
})

const el = ref(null)
let chart = null

function render() {
  if (!el.value) return
  if (!chart) chart = echarts.init(el.value)
  chart.setOption({ ...props.option, animation: !window.matchMedia('(prefers-reduced-motion: reduce)').matches && (props.option.animation ?? true), animationDuration: 320, animationDurationUpdate: 220 }, { notMerge: true })
}

function resize() {
  chart?.resize()
}

function rebuild() {
  chart?.dispose()
  chart = null
  render()
}

watch(() => props.option, render, { deep: true })
// 主题切换后配色由调用方的 computed 重新给出，这里整体重建以保证底色一致
if (props.rebuildOnTheme) {
  watch(() => useSettingsStore().isDark, () => nextTick(rebuild))
}
onMounted(render)
onBeforeUnmount(() => {
  chart?.dispose()
  chart = null
})

// 容器尺寸变化（侧边栏折叠、窗口缩放、移动端旋转）时重绘
useResizeObserver(el, resize)
onActivated(() => nextTick(resize))
</script>

<style scoped>
.pv-echart {
  width: 100%;
  min-width: 0;
}
</style>
