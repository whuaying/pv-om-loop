<template>
  <div class="app-container pv-page pv-scene">
    <pv-page-header title="三维孪生" description="程序化示意模型（site.json 口径）· 航线为演示回放，非真实飞控">
      <template #actions>
        <el-select v-model="speed" size="small" style="width: 110px" aria-label="回放倍速">
          <el-option v-for="s in [1, 2, 4, 10]" :key="s" :label="`${s} 倍速`" :value="s" />
        </el-select>
        <el-button :loading="busy" @click="load">重新预演</el-button>
        <el-button type="primary" plain @click="router.push('/analysis/decision')">巡检决策 →</el-button>
      </template>
    </pv-page-header>

    <div class="pv-strip">
      <b>{{ planTitle }}</b>
      <span v-if="routes.length" class="pv-note">
        总时长 {{ Math.round(totalSec) }} 秒 · 播放 {{ Math.round(elapsed) }} / {{ Math.round(totalSec) }} 秒 ·
        在飞 {{ activeCount }} 架
      </span>
      <span v-if="forecastLine" class="pv-note">{{ forecastLine }}</span>
    </div>

    <el-alert
      v-if="fallbackReason"
      type="warning"
      :title="'三维不可用，已回退二维示意图：' + fallbackReason"
      show-icon
      :closable="false"
      class="pv-alert-bar"
      role="alert"
    />

    <pv-panel-card class="scene-card" title="三维场地（拖拽旋转 · 滚轮缩放）" flush>
      <div ref="host" class="scene-host" :class="{ 'is-fallback': fallbackReason }">
        <site-map v-if="fallbackReason" :site="ctx?.site" :routes="routes" :active-ids="activeIds" />
        <div v-else-if="loading" class="scene-loading" v-loading="true" element-loading-text="正在加载三维场景…" />
      </div>
      <div v-if="!fallbackReason && routes.length" class="scene-progress">
        <el-slider v-model="scrub" :min="0" :max="Math.round(totalSec)" :format-tooltip="v => v + ' 秒'" aria-label="回放进度" />
      </div>
      <p class="pv-note">模型为程序化示意（沙丘地面 / 倾斜方阵 / 机巢 / 道路），非实测三维；航线为预演回放，不代表真实空域与飞控。</p>
    </pv-panel-card>
  </div>
</template>

<script setup name="Scene">
import useStationStore from '@/store/modules/station'
import { getContext, previewPlan, getPlan } from '@/api/v1'
import { errorMessage } from '@/utils/request'
import { isWebGLSupported, mount as mountViewer } from '@/scene/viewer.mjs'
import { droneStates, makespan } from '@/scene/geometry.js'

const router = useRouter()
const station = useStationStore()

const ctx = ref(null)
const routes = ref([])
const plan = ref(null)
const loading = ref(true)
const busy = ref(false)
const fallbackReason = ref('')
const host = ref(null)
const speed = ref(2)
const elapsed = ref(0)
const scrub = computed({
  get: () => Math.round(elapsed.value),
  set: v => { elapsed.value = Number(v) || 0 }
})

const totalSec = computed(() => makespan(routes.value))
const activeCount = computed(() => droneStates(routes.value, elapsed.value).filter(s => s.active).length)
const activeIds = computed(() => droneStates(routes.value, elapsed.value).filter(s => s.active).map(s => s.arrayId))
const planTitle = computed(() => {
  const p = plan.value
  if (!p) return '暂无计划 · 正在生成预演'
  return p.previewOnly ? `预演回放 · ${p.previewId}` : `已派发计划 · ${p.planId}`
})
const forecastLine = computed(() => {
  const f = ctx.value?.forecast
  if (!f) return ''
  const src = f.source === 'forecast' ? `ECMWF ${f.model || 'IFS'}` : '模拟预报'
  const w = (f.windows || []).find(x => x.start <= (f.issuedAt || '') || true)
  return `${src} · ${w ? `首窗 ${w.start.slice(11, 16)}Z 风 ${w.wind10mMs ?? '—'} m/s` : ''}`
})

/* ---------- 三维查看器 ---------- */
let viewer = null
let raf = 0
let lastTick = 0

async function initViewer() {
  if (!isWebGLSupported()) {
    fallbackReason.value = '当前环境不支持 WebGL'
    return
  }
  const sceneInfo = ctx.value?.scene
  if (!sceneInfo?.modelUrl) {
    fallbackReason.value = '场景模型不可用'
    return
  }
  try {
    viewer = await mountViewer(host.value, {
      modelUrl: sceneInfo.modelUrl,
      droneUrl: sceneInfo.droneUrl || '/vendor/models/drone.glb',
      dark: document.documentElement.classList.contains('dark')
    })
    viewer.update(droneStates(routes.value, elapsed.value))
    startLoop()
  } catch (err) {
    fallbackReason.value = '三维库加载失败（' + (err?.message || '网络或路径错误') + '）'
  }
}

function startLoop() {
  lastTick = performance.now()
  const step = now => {
    if (!viewer) return
    const dt = Math.min(0.25, (now - lastTick) / 1000)
    lastTick = now
    elapsed.value = Math.min(totalSec.value, elapsed.value + dt * speed.value)
    if (elapsed.value >= totalSec.value) {
      // 循环回放
      setTimeout(() => { if (viewer) elapsed.value = 0 }, 1200)
    }
    viewer.update(droneStates(routes.value, elapsed.value))
    raf = requestAnimationFrame(step)
  }
  raf = requestAnimationFrame(step)
}

/* ---------- 计划数据 ---------- */
async function load() {
  busy.value = true
  try {
    const res = await getContext()
    ctx.value = res.data
    // 有进行中的协同计划时回放真实计划，否则本地预演一份
    const active = station.missions.find(m => m.planId && m.status !== 'completed')
    if (active) {
      const saved = await getPlan(active.planId)
      plan.value = saved.data
    } else {
      plan.value = await previewPlan({
        available: ['U01', 'U02'],
        siteRevision: ctx.value.siteRevision,
        assetRevision: ctx.value.assetRevision
      })
    }
    routes.value = plan.value?.routes || []
    elapsed.value = 0
    if (viewer) viewer.drawRoutes(routes.value)
    await initViewerOnce()
  } catch (err) {
    fallbackReason.value = errorMessage(err)
  } finally {
    loading.value = false
    busy.value = false
  }
}

let inited = false
async function initViewerOnce() {
  if (inited || fallbackReason.value) return
  inited = true
  await initViewer()
  if (viewer) viewer.drawRoutes(routes.value)
}

onMounted(load)
onActivated(() => {
  if (!ctx.value) load()
  else viewer?.resize()
})
onBeforeUnmount(() => {
  cancelAnimationFrame(raf)
  viewer?.dispose()
  viewer = null
})
onDeactivated(() => {
  cancelAnimationFrame(raf)
  viewer?.dispose()
  viewer = null
  inited = false
})
</script>

<style lang="scss" scoped>
.pv-strip {
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.pv-alert-bar {
  margin-bottom: var(--space-4);
}

.scene-card {
  :deep(.el-card__body) {
    padding: var(--space-3);
  }
}

.scene-host {
  position: relative;
  height: min(58vh, 520px);
  border-radius: var(--radius-md);
  overflow: hidden;
  background: var(--bg-surface-2);

  &.is-fallback {
    overflow: auto;
  }

  .scene-loading {
    position: absolute;
    inset: 0;
  }

  :deep(canvas) {
    display: block;
  }
}

.scene-progress {
  margin-top: var(--space-2);
  padding: 0 var(--space-2);
}
</style>
