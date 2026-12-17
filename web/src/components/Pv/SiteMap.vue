<template>
  <div v-if="site" class="pv-site-map">
    <svg viewBox="-48 0 696 375" role="img" aria-label="局部米制场地与模拟往返路线">
      <g v-for="a in site.arrays" :key="a.id">
        <rect
          :x="a.center[0] - a.sizeM[0] / 2"
          :y="330 - a.center[1] - a.sizeM[1] / 2"
          :width="a.sizeM[0]"
          :height="a.sizeM[1]"
          rx="7"
          :fill="activeIds.includes(a.id) ? 'rgba(74, 222, 128, 0.55)' : 'var(--bg-muted)'"
        />
        <text :x="a.center[0]" :y="330 - a.center[1] + 7">{{ a.id }}</text>
      </g>
      <polyline
        v-for="r in routes"
        :key="r.droneId + '-' + r.arrayId + '-' + r.jobId"
        :points="polyPoints(r)"
        fill="none"
        :stroke="r.droneId === 'U01' ? '#3b82f6' : '#c2632a'"
        stroke-width="3"
        stroke-dasharray="8 5"
      />
      <g v-for="d in site.fleet" :key="d.id">
        <circle :cx="d.dock[0]" :cy="330 - d.dock[1]" r="7" fill="var(--text-primary)" />
        <text :x="d.dock[0]" :y="360 - d.dock[1]">{{ d.id }}</text>
      </g>
    </svg>
  </div>
  <app-empty-state v-else text="暂无场地图" />
</template>

<script setup name="SiteMap">
/**
 * 二维场地示意图：米制 ENU → SVG（x = E，y = 330 − N，北向上）。
 * 决策页与三维页共用；三维不可用时由三维页作为回退视图。
 */
const props = defineProps({
  site: { type: Object, default: null },
  routes: { type: Array, default: () => [] },
  activeIds: { type: Array, default: () => [] }
})

function polyPoints(r) {
  return r.points.map(p => `${p.enu[0]},${330 - p.enu[1]}`).join(' ')
}
</script>
