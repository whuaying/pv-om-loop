<template>
  <div class="app-container pv-page pv-scene">
    <FlightStrip />
    <pv-page-header title="六方阵 · 三维跟踪" :description="tracking ? '与任务中心同步 · 模拟飞行' : '独立预演 · 不生成任务'">
      <template #actions>
        <el-select v-if="!tracking" v-model="speed" size="small" style="width: 110px" aria-label="回放倍速">
          <el-option v-for="s in [1, 2, 4, 10]" :key="s" :label="`${s} 倍速`" :value="s" />
        </el-select>
        <el-button v-if="!tracking" :loading="busy" @click="load">重新预演</el-button>
        <el-button type="primary" plain @click="router.push('/analysis/decision')">巡检决策 →</el-button>
      </template>
    </pv-page-header>

    <div class="pv-strip">
      <b>{{ planTitle }}</b>
      <span v-if="!tracking && routes.length" class="pv-note">
        总时长 {{ Math.round(totalSec) }} 秒 · 播放 {{ Math.round(elapsed) }} / {{ Math.round(totalSec) }} 秒 ·
        在飞 {{ activeCount }} 架
      </span>
      <span v-if="tracking || finished" class="pv-note">当前{{station.station.weather?.source==='sim'?'模拟':''}}风速 {{ station.station.weather?.windSpeed ?? '—' }} m/s · 辐照 {{ station.station.weather?.irradiance ?? '—' }} W/m²</span>
      <span v-else-if="forecastLine" class="pv-note">{{ forecastLine }}</span>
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
      <div v-if="!tracking && !fallbackReason && routes.length" class="scene-progress">
        <el-slider v-model="scrub" :min="0" :max="Math.round(totalSec)" :format-tooltip="v => v + ' 秒'" aria-label="回放进度" />
      </div>
      <p class="pv-note">六方阵示意 · 机体放大显示 · 航线按模拟坐标绘制，未接飞控。</p>
    </pv-panel-card>
  </div>
</template>

<script setup name="Scene">
import FlightStrip from '@/components/FlightStrip.vue'
import useStationStore from '@/store/modules/station'
import { getContext, previewPlan, getPlan } from '@/api/v1'
import { errorMessage } from '@/utils/request'
import { isWebGLSupported, mount as mountViewer } from '@/scene/viewer.mjs'
import { missionFlights } from '@/scene/mission'
import { droneStates, makespan } from '@/scene/geometry.js'

const router = useRouter()
const station = useStationStore()

const ctx = ref(null)
const flights=computed(()=>missionFlights(station.displayMissions,ctx.value?.site))
const tracking=computed(()=>flights.value.length>0 || station.missions.some(m=>['inspect','verify'].includes(m.type)&&m.status!=='completed'))
const previewRoutes = ref([])
const finished=ref(false)
const routes = computed(()=>tracking.value ? flights.value.map(f=>f.route) : finished.value?[]:previewRoutes.value)
const states = computed(()=>tracking.value ? flights.value : droneStates(routes.value, elapsed.value))
watch(tracking,(v,old)=>{if(old&&!v)finished.value=true})
watch(()=>routes.value.map(r=>r.jobId).join('|'),()=>viewer?.drawRoutes(routes.value))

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
const activeCount = computed(() => states.value.filter(s => s.active).length)
const activeIds = computed(() => states.value.filter(s => s.active).map(s => s.arrayId))
const planTitle = computed(() => {
  if(tracking.value)return flights.value.length ? flights.value.map(f=>f.droneId+" · "+f.phase+" "+Math.round(f.progress)+"%").join(" / ") : "排队或气象暂缓"
  if(finished.value)return "任务已结束 · 机巢待命"
  const p = plan.value
  if (!p) return '暂无计划 · 正在生成预演'
  return p.previewOnly ? `预演回放 · ${p.previewId}` : `已派发计划 · ${p.planId}`
})
const forecastLine = computed(() => {
  const f = ctx.value?.forecast
  if (!f) return ''
  const src = f.source === 'forecast' ? `ECMWF ${f.model || 'IFS'}` : '模拟预报'
  const w = (f.windows || [])[0]
  return `${src} · ${w ? `首窗 ${new Date(w.start).toLocaleTimeString("zh-CN",{timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit"})} 北京时 风 ${w.wind10mMs ?? '—'} m/s` : ''}`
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
      site: ctx.value.site,
      droneUrl: sceneInfo.droneUrl || '/vendor/models/drone.glb',
      dark: document.documentElement.classList.contains('dark')
    })
    viewer.update(states.value)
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
    if (!tracking.value && !finished.value) elapsed.value = Math.min(totalSec.value, elapsed.value + dt * speed.value)
    if (!tracking.value && elapsed.value >= totalSec.value && totalSec.value) elapsed.value = 0
    viewer.update(states.value)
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
    if (tracking.value) {
      plan.value = {routes:[]}
    } else if (active) {
      const saved = await getPlan(active.planId)
      plan.value = saved.data
    } else {
      plan.value = await previewPlan({
        available: ['U01', 'U02'],
        siteRevision: ctx.value.siteRevision,
        assetRevision: ctx.value.assetRevision
      })
    }
    previewRoutes.value = plan.value?.routes || []
    finished.value=false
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
  if (busy.value) return
  if (!ctx.value) load()
  else if(!viewer) initViewerOnce()
  else viewer.resize()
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
