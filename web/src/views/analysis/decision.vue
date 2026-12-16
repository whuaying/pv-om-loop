<template>
  <div class="app-container pv-page pv-decision">
    <pv-page-header title="智能巡检决策" description="模拟排程 · 故障优先 · 只生成站内任务">
      <template #actions>
        <el-button @click="load">重新加载</el-button>
        <el-button @click="router.push('/inspection/missions')">巡检任务 →</el-button>
      </template>
    </pv-page-header>

    <!-- 模拟注入与设备选择 -->
    <div class="pv-toolbar">
      <el-button v-hasPermi="['sim:trigger']" @click="station.trigger('fuse')">模拟低电流</el-button>
      <el-button v-hasPermi="['sim:trigger']" @click="station.trigger('dust')">模拟积灰</el-button>
      <el-checkbox-group v-model="devices" class="pv-fleet" @change="onDevices">
        <el-checkbox-button v-for="d in ctx?.site?.fleet || []" :key="d.id" :value="d.id">{{ d.id }}</el-checkbox-button>
      </el-checkbox-group>
      <el-button
        v-hasPermi="['plans:commit']"
        type="primary"
        :disabled="!ctx?.site || station.offline || busy"
        @click="run('preview')"
      >预演排程</el-button>
    </div>

    <el-alert v-if="error" type="error" :title="error" show-icon :closable="false" role="alert" class="pv-alert-bar" />

    <div class="pv-grid">
      <!-- 场地与路线 -->
      <pv-panel-card class="pv-col-7" title="场地与路线" :tag="ctx?.siteRevision || '等待加载'">
        <div v-if="site" class="pv-site-map">
          <svg viewBox="-48 0 696 375" role="img" aria-label="局部米制场地与模拟往返路线">
            <g v-for="a in site.arrays" :key="a.id">
              <rect
                :x="a.center[0] - a.sizeM[0] / 2"
                :y="330 - a.center[1] - a.sizeM[1] / 2"
                :width="a.sizeM[0]"
                :height="a.sizeM[1]"
                rx="7"
                :fill="activeOf(a.id) ? 'rgba(74, 222, 128, 0.55)' : 'var(--bg-muted)'"
              />
              <text :x="a.center[0]" :y="330 - a.center[1] + 7">{{ a.id }}</text>
            </g>
            <polyline
              v-for="r in planRoutes"
              :key="r.droneId + '-' + r.arrayId"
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
        <p class="pv-note">北向上 · 东北天坐标（米） · 蓝线 U01，棕线 U02 · 模拟往返，非导航</p>
      </pv-panel-card>

      <!-- 巡检优先级 / 已派发 -->
      <pv-panel-card class="pv-col-5" :title="planTitle">
        <template v-if="!plan">
          <p v-for="a in pendingAlarms" :key="a.id">{{ a.level }} · {{ a.location }}</p>
          <p v-if="!pendingAlarms.length" class="pv-note">当前无待巡告警。可模拟低电流和积灰后预演。</p>
        </template>
        <p v-else-if="!plan.jobs.length">暂无未分配的活动告警。</p>
        <template v-else>
          <div v-for="j in plan.jobs" :key="j.id" class="pv-proof">
            <b>P{{ j.priority }}　{{ j.arrayId }}　{{ j.reason }}</b><br>
            {{ jobLine(j) }}{{ missionLine(j) }}
          </div>
          <p>已覆盖 {{ plan.routes.length }} / {{ plan.jobs.length }} 项　预计 {{ plan.makespanSec }} 秒</p>
          <el-button
            v-if="plan.previewOnly && plan.routes.length && !plan.pending.length"
            v-hasPermi="['plans:commit']"
            type="primary"
            :loading="busy"
            @click="run('commit')"
          >确认模拟派发</el-button>
        </template>
        <p class="pv-note plan-note">按最早完成时间选机。模拟速度 8 m/s，每架次续航 20 分钟，预留 20%。演示按约 10 倍速推进。</p>
        <el-button link type="primary" @click="router.push('/analysis/cleaning')">查看清洗决策 →</el-button>
      </pv-panel-card>

      <!-- 模块接入状态 -->
      <pv-panel-card class="pv-col-12" title="模块接入状态">
        <div class="pv-toolbar">
          <el-tag v-for="(v, k) in ctx?.modules || {}" :key="k" size="small" effect="plain">{{ k }} · {{ moduleLabel(v) }}</el-tag>
        </div>
        <p>{{ forecastText }}</p>
        <p class="pv-note">时钟为服务器实时 UTC（可在参数设置固定回放时刻）。场地和设备编号待企业确认，降级时可返回原巡检任务。</p>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Decision">
import { ElMessage } from 'element-plus'
import useStationStore from '@/store/modules/station'
import { getContext, getPlan, previewPlan, commitPlan } from '@/api/v1'
import { errorMessage } from '@/utils/request'

const router = useRouter()
const station = useStationStore()

const ctx = ref(null)
const plan = ref(null)
const devices = ref(['U01', 'U02'])
const error = ref('')
const busy = ref(false)

const site = computed(() => ctx.value?.site || null)
const planRoutes = computed(() => plan.value?.routes || [])
const planTitle = computed(() => (plan.value?.planId ? '已派发 · ' + plan.value.planId : '巡检优先级'))
// 与旧版口径一致：只统计“活动”状态下的低电流与积灰告警
const pendingAlarms = computed(() => station.alarms.filter(a => a.status === '活动' && ['fuse', 'dust'].includes(a.scenario)))

const why = { BATTERY: '超出模拟续航', NO_DEVICE: '无空闲设备', WINDOW_END: '窗口不足', WEATHER_REVIEW: '天气待复核' }

function moduleLabel(v) {
  return v === 'mock' ? '模拟' : v === 'forecast' ? 'ECMWF 预报' : v
}

const forecastText = computed(() => {
  const f = ctx.value?.forecast
  if (!f) return '预报不可用'
  const src = f.source === 'forecast'
    ? `ECMWF ${f.model || 'IFS'}${f.provider ? '（' + f.provider + ' 转发）' : ''}`
    : '模拟预报'
  const slots = f.windows || []
  let text = slots.slice(0, 2)
    .map(w => `${src}　${w.start} ~ ${w.end} · 风 ${w.wind10mMs ?? '缺测'} m/s${w.advisory !== 'normal' ? ' · ' + w.reason : ''}`)
    .join('；')
  if (slots.length > 2) text += `　等共 ${slots.length} 个窗口`
  if (f.note) text += `　⚠ ${f.note}`
  if (plan.value) text += `　计算时刻 ${plan.value.asOf}`
  return text
})

async function load() {
  error.value = ''
  ctx.value = null
  plan.value = null
  try {
    const res = await getContext()
    if (!res.data) throw Error('模块状态不可用')
    ctx.value = res.data
    // 有进行中的协同排程任务时回显已保存的计划
    const active = station.missions.find(m => m.planId && m.status !== 'completed')
    if (active) {
      const saved = await getPlan(active.planId)
      if (saved.data?.siteRevision === ctx.value.siteRevision && !plan.value) plan.value = saved.data
    }
  } catch {
    error.value = '场地数据加载失败，请重新加载。原巡检任务仍可使用。'
  }
}

async function run(action) {
  if (busy.value || station.offline) return
  busy.value = true
  error.value = ''
  try {
    if (action === 'preview') {
      plan.value = null
      plan.value = await previewPlan({ available: devices.value, siteRevision: ctx.value.siteRevision, assetRevision: ctx.value.assetRevision })
      await station.refresh(true)
    } else if (action === 'commit') {
      plan.value = await commitPlan({
        previewId: plan.value.previewId,
        inputRevision: plan.value.inputRevision,
        idempotencyKey: plan.value.previewId
      })
      await station.refresh(true)
      ElMessage.success('已加入模拟巡检队列')
    }
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}

function onDevices() {
  plan.value = null
  error.value = ''
}

function activeOf(arrayId) {
  return planRoutes.value.some(r => r.arrayId === arrayId)
}

function polyPoints(r) {
  return r.points.map(p => `${p.enu[0]},${330 - p.enu[1]}`).join(' ')
}

function jobLine(j) {
  const r = plan.value.routes.find(v => v.jobId === j.id)
  if (r) return `${r.droneId}　${r.startSec}–${r.endSec} 秒　${r.lengthM} 米`
  return why[plan.value.pending.find(v => v.jobId === j.id)?.reason] || ''
}

function missionLine(j) {
  const m = station.missions.find(x => x.planId === plan.value.planId && x.jobId === j.id)
  return m ? `　·　${m.status === 'completed' ? '已完成' : m.status} ${Math.round(m.progress)}%` : ''
}

// 对应计划的任务从状态里消失（如演示重置）时，回到优先级视图
watch(() => station.missions, missions => {
  if (plan.value?.planId && !missions.some(m => m.planId === plan.value.planId)) plan.value = null
})

onMounted(load)
// keep-alive 页签切回时重新拉取
onActivated(load)
</script>

<style lang="scss" scoped>
.pv-toolbar {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-bottom: var(--space-4);
}

.pv-alert-bar {
  margin-bottom: var(--space-4);
}

.plan-note {
  margin: var(--space-3) 0 var(--space-1);
}
</style>
