<template>
  <div class="app-container pv-page pv-decision">
    <pv-page-header title="智能巡检决策" :description="`${station.station.project?.projectName || station.station.baseName || '待确认'} · 总装机 ${station.station.project?.totalCapacityMw || '—'} MW。排程仅用 ${station.kpi.capacityMw ?? '—'} MW 光伏演示模型，不代表工程实绩。`">
      <template #actions>
        <el-button @click="router.push('/inspection/missions')">巡检任务 →</el-button>
      </template>
      <template #more>
        <el-button v-hasPermi="['sim:trigger']" @click="station.trigger('fuse')">模拟低电流</el-button>
        <el-button v-hasPermi="['sim:trigger']" @click="station.trigger('dust')">模拟积灰</el-button>
        <el-button @click="load">重新加载</el-button>
      </template>
    </pv-page-header>

    <pv-panel-card class="plan-tools">
      <div class="pv-toolbar plan-primary">
        <span class="road-label"><PvGlyph name="pv-route"/> 场内道路</span>
        <el-select v-model="station.road" class="road-select" aria-label="场内道路">
          <el-option v-for="(v,i) in ['主路通畅','北侧绕行','地面中断']" :key="i" :label="v" :value="i"/>
        </el-select>
        <el-checkbox v-model="survey" @change="onDevices">全站周期普查</el-checkbox>
        <el-button
          v-hasPermi="['plans:commit']"
          class="preview-action"
          type="primary"
          :loading="busy"
          :disabled="!ctx?.site || station.offline || busy"
          @click="run('preview')"
        >预演排程</el-button>
      </div>
      <details class="pv-fold">
        <summary>
          排程条件
          <small>
            <span v-if="!devices.length" class="pv-text-warning">未选设备</span>
            <span v-else>已选 {{ devices.length }} 台</span>
            · {{ qualityRequired ? '要求成像覆盖' : '不限成像能力' }}<template v-if="historyIds.length"> · 历史批次</template>
          </small>
        </summary>
        <div class="pv-toolbar plan-options">
          <span class="fleet-label">作业设备</span>
          <el-checkbox-group v-model="devices" class="pv-fleet" aria-label="作业设备" @change="onDevices">
            <el-checkbox-button v-for="d in ctx?.site?.fleet || []" :key="d.id" :value="d.id">{{ d.id }}</el-checkbox-button>
          </el-checkbox-group>
          <el-checkbox v-model="qualityRequired" @change="onDevices">仅推荐具备成像覆盖能力的任务</el-checkbox>
          <el-select v-if="historyIds.length" :model-value="plan?.planId" @change="restorePlan" placeholder="历史巡检批次" aria-label="历史巡检批次" style="width:180px">
            <el-option v-for="id in historyIds" :value="id" :key="id" :label="id"/>
          </el-select>
        </div>
      </details>
    </pv-panel-card>

    <el-alert v-if="error" type="error" :title="error" show-icon :closable="false" role="alert" class="pv-alert-bar" />

    <div class="pv-grid">
      <plan-costs class="pv-col-12" :plan="plan"/>
      <!-- 场地与路线 -->
      <pv-panel-card class="pv-col-7" title="场地与路线" :tag="ctx?.siteRevision || '等待加载'">
        <div v-if="site" class="pv-site-map">
          <svg :viewBox="mapBox" role="img" aria-label="局部米制场地与模拟往返路线">
            <defs>
              <pattern id="planSolar" width="14" height="7" patternUnits="userSpaceOnUse" patternTransform="skewX(-10)">
                <rect width="12.4" height="5.5" fill="currentColor" rx="0.8"/>
              </pattern>
            </defs>
            <g v-for="a in site.arrays" :key="a.id" class="planned-array" :class="[areaStatus(a.id), {planned:activeOf(a.id)}]">
              <rect
                :x="a.center[0] - a.sizeM[0] / 2"
                :y="330 - a.center[1] - a.sizeM[1] / 2"
                :width="a.sizeM[0]"
                :height="a.sizeM[1]"
                rx="7"
                class="array-field"
              />
              <rect class="array-pattern" :x="a.center[0]-a.sizeM[0]/2+6" :y="330-a.center[1]-a.sizeM[1]/2+6"
                :width="Math.max(0,a.sizeM[0]-12)" :height="Math.max(0,a.sizeM[1]-12)" rx="3" fill="url(#planSolar)" />
              <rect class="nameplate" :x="a.center[0] - 30" :y="330 - a.center[1] - 15" width="60" height="30" rx="6"/>
              <text :x="a.center[0]" :y="330 - a.center[1] + 6">{{ a.id }}</text>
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
          <article v-for="a in pendingAlarms" :key="a.id" class="priority-row">
            <div><el-tag size="small" :type="a.level==='紧急' ? 'danger' : 'warning'">{{a.level}}</el-tag> {{a.location}}</div>
            <b>{{a.title}}</b>
          </article>
          <p v-if="!pendingAlarms.length" class="pv-note">当前无待巡告警。可模拟低电流和积灰后预演。</p>
        </template>
        <p v-else-if="!plan.jobs.length">暂无未分配的活动告警。</p>
        <template v-else>
          <div v-for="j in plan.jobs" :key="j.id" class="pv-proof">
            <b>P{{ j.priority }}　{{ j.arrayId }}　{{ j.reason }}</b><br>
            {{ jobLine(j) }}{{ missionLine(j) }}
          </div>
          <p>计划覆盖 {{ plan.routes.length }} / {{ plan.jobs.length }} 项　预计 {{ plan.makespanSec }} 秒</p>
          <el-button
            v-if="plan.previewOnly && plan.routes.length && !plan.pending.length"
            v-hasPermi="['plans:commit']"
            type="primary"
            :loading="busy"
            @click="run('commit')"
          >确认模拟派发</el-button>
        </template>
        <div class="pv-note plan-summary">
          <span><PvGlyph name="pv-drone"/> 已选设备 <b>{{ devices.length }} / {{ site?.fleet?.length || 0 }}</b></span>
          <span>待巡告警 <b>{{ pendingAlarms.length }}</b></span>
        </div>
        <p class="pv-note plan-note">按最早完成时间选机。模拟速度 8 m/s，每架次续航 20 分钟，预留 20%。演示按约 10 倍速推进。</p>
        <el-button link type="primary" @click="router.push('/analysis/cleaning')">查看清洗决策 →</el-button>
      </pv-panel-card>

      <pv-panel-card v-if="plan?.required" class="pv-col-12" title="全站覆盖核对">
        <p class="pv-proof">应检 {{plan.required.length}} 区 · 计划 {{planned.size}} 区 · 已完成 {{done.length}} 区 · 证据验收 {{accepted.length}} / {{plan.required.length}} 区</p>
        <p>未验收 {{plan.required.filter(id=>!accepted.includes(id)).join('、')||'无'}} · {{plan.road===2?'地面中断，仅可空中复核':plan.road===1?'北侧绕行':'主路通畅'}}</p>
        <p class="pv-note">模拟航迹只证明任务进度。须经人工核对全区资料，填写唯一证据编号后计入验收，系统不自动判读影像。</p>
        <div v-for="m in finished" :key="m.id" class="pv-toolbar">
          <b>{{m.target}}</b><span>{{m.coverage?.validCoveragePct ?? '—'}}% 有效覆盖 · {{m.coverage?.qualityStatus || '待影像验收'}}<template v-if="m.evidence"> · {{m.evidence.reference}} · {{m.evidence.ts}}</template></span>
          <el-button v-if="!m.evidence" v-hasPermi="['plans:commit']" link type="primary" @click="accept(m)">核验有效覆盖并验收</el-button>
        </div>
      </pv-panel-card>
      <pv-panel-card class="pv-col-12">
        <details v-if="ctx?.terrain && site" class="pv-fold">
          <summary>地形与遥感核对 <small>高程与植被指数</small></summary>
          <div class="terrain-details">
            <site-terrain :context="ctx"/>
          </div>
        </details>
        <details class="pv-fold">
          <summary>模块接入状态 <small>{{ ctx?.forecast?.windows?.length ? '查看预报回放' : '预报不可用' }}</small></summary>
          <div class="pv-toolbar plan-options">
            <el-tag v-for="(v, k) in ctx?.modules || {}" :key="k" size="small" effect="plain">{{ k }} · {{ v === 'mock' ? '模拟' : v }}</el-tag>
          </div>
          <p>{{ forecastText }}</p>
          <p class="pv-note">按数据包时钟联调。场地和设备编号待企业确认，降级时可返回原巡检任务。</p>
        </details>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Decision">
import SiteTerrain from '@/components/SiteTerrain.vue'
import PlanCosts from '@/components/PlanCosts.vue'
import { post } from '@/utils/request'
import { ElMessage, ElMessageBox } from 'element-plus'
import useStationStore from '@/store/modules/station'
import { getContext, getPlan, previewPlan, commitPlan } from '@/api/v1'
import { errorMessage } from '@/utils/request'

const router = useRouter()
const station = useStationStore()

const ctx = ref(null)
const plan = ref(null)
const survey=ref(false), qualityRequired=ref(true)
const historyIds=computed(()=>[...new Set(station.missions.map(m=>m.planId).filter(Boolean))])
async function restorePlan(id){
  try{
    const {data:saved}=await getPlan(id)
    if(saved.siteRevision!==ctx.value?.siteRevision)throw Error('场地版本已变化，无法在当前底图显示')
    if(!busy.value && ctx.value){
      survey.value=saved.jobs.some(j=>j.scenario==='survey')
      devices.value=saved.available
      plan.value=saved
    }
  }catch(e){error.value=errorMessage(e)}
}
watch([()=>ctx.value?.siteRevision,()=>historyIds.value[0]],([rev,id])=>{
  if(rev && id && !plan.value && !busy.value)restorePlan(id)
})
const planned=computed(()=>new Set(plan.value.routes.map(r=>r.arrayId)))
const finished=computed(()=>station.missions.filter(m=>plan.value?.planId && m.planId===plan.value.planId && m.status==='completed'))
const done=computed(()=>[...new Set(finished.value.map(m=>m.target))])
const accepted=computed(()=>[...new Set(finished.value.filter(m=>m.evidence && m.coverage?.validCoveragePct>=99.99).map(m=>m.target))])
watch(plan,p=>{station.comparisonPlan=p})
watch(()=>station.road,()=>{if(plan.value?.previewOnly)onDevices()})
async function accept(m){
  try{
    const {value}=await ElMessageBox.prompt('填入合格影像覆盖面积（m²）；目标面积 '+(m.coverage?.requiredAreaM2||'未知')+'。中心点航迹不能作为覆盖证明。','覆盖验收',{inputPattern:/^\d+(\.\d+)?$/,inputErrorMessage:'请输入有效的覆盖面积'})
    const { value:reference }=await ElMessageBox.prompt('填写影像证据编号（模拟资料请标注）','证据编号',{inputPattern:/\S/})
    await post('/api/v1/evidence',{id:m.id,reference,accepted:true,coverage:{requiredAreaM2:m.coverage?.requiredAreaM2,validAreaM2:Number(value),footprints:[]}})
    await station.refresh(true)
  }catch(e){if(e?.message)ElMessage.error(e.message)}
}
const devices = ref(['U01', 'U02'])
const error = ref('')
const busy = ref(false)

const site = computed(() => ctx.value?.site || null)
const mapBox=computed(()=>{
 const pts=[...site.value.arrays.flatMap(a=>[-1,1].map(n=>[a.center[0]+n*a.sizeM[0]/2,a.center[1]+n*a.sizeM[1]/2])),...site.value.fleet.map(d=>d.dock)]
 const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1])
 return [Math.min(...xs)-48,330-Math.max(...ys)-24,Math.max(...xs)-Math.min(...xs)+96,Math.max(...ys)-Math.min(...ys)+70].join(' ')
})
const planRoutes = computed(() => plan.value?.routes || [])
const planTitle = computed(() => (plan.value?.planId ? '已派发 · ' + plan.value.planId : '巡检优先级'))
// 与旧版口径一致：只统计“活动”状态下的低电流与积灰告警
const pendingAlarms = computed(() => station.activeAlarms.filter(a => a.status === '活动' && ['fuse', 'dust'].includes(a.scenario)))

const why = { BATTERY: '超出模拟续航', NO_DEVICE: '无空闲设备', WINDOW_END: '窗口不足', WEATHER_REVIEW: '天气待复核' }

const forecastText = computed(() => {
  const slots = ctx.value?.forecast?.windows || []
  let text = slots.map(w => `预报回放　${w.start} 至 ${w.end} · 风速 ${w.wind10mMs ?? '缺测'} m/s`).join('；') || '预报不可用'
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
      plan.value = await previewPlan({ survey:survey.value,road:station.road,available: devices.value, siteRevision: ctx.value.siteRevision, assetRevision: ctx.value.assetRevision,qualityRequired:qualityRequired.value })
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

function areaStatus(id) {
  return station.arrays.find(a => a.id === id)?.status || 'unknown'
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
.plan-tools {
  margin-bottom:var(--space-4);
  .pv-toolbar { gap:10px var(--space-4) }
  .plan-primary { margin-bottom:var(--space-2) }
  .preview-action { margin-left:auto }
  .road-select { width:165px }
  .road-label, .fleet-label { display:inline-flex; align-items:center; gap:7px; font-size:var(--pv-small); color:var(--text-regular); font-weight:500 }
  .pv-fleet { max-width:100%; display:flex; flex-wrap:wrap }
  :deep(.el-checkbox) { margin-right:0; max-width:100%; height:auto; min-height:32px; white-space:normal }
  :deep(.el-checkbox__label) { line-height:1.5 }
}
.plan-options { margin:var(--space-2) 0 0 }
.terrain-details { padding-block:var(--space-2) var(--space-4) }
.pv-site-map {
  background-color:var(--bg-surface-2);
  background-image:radial-gradient(color-mix(in srgb,var(--text-disabled) 20%,transparent) 1px,transparent 1px);
  background-size:16px 16px;
  border:1px solid var(--border-light);
}
.planned-array {
  --field:var(--pv-info);
  &.warning { --field:var(--pv-warn) }
  &.fault { --field:var(--pv-danger) }
  &.unknown { --field:var(--text-secondary) }
  .array-field { fill:color-mix(in srgb,var(--field) 14%,var(--bg-surface)); stroke:var(--field); stroke-opacity:.55 }
  .array-pattern { color:var(--field); opacity:.12 }
  .nameplate { fill:var(--bg-surface); fill-opacity:.95 }
  text { font-size:18px; fill:var(--field); font-weight:600 }
  &.planned .array-field { stroke-width:3; stroke:var(--color-primary); stroke-opacity:1 }
}
.priority-row { padding:10px 0 14px; border-bottom:1px solid var(--border-light); font-size:var(--pv-size) }
.priority-row div { display:flex; align-items:center; gap:9px; margin-bottom:6px; color:var(--text-secondary); font-size:var(--pv-small) }
.plan-summary { display:flex; gap:24px; align-items:center; margin-top:16px; padding:14px; border-radius:var(--radius-md); background:var(--bg-surface-2) }
.plan-summary b { color:var(--text-primary); margin-left:4px }
.plan-summary svg { margin-right:6px; color:var(--color-primary) }
@media(max-width:600px) {
  .plan-tools .plan-primary { display:grid;grid-template-columns:auto minmax(0,1fr) }
  .plan-tools .road-select { width:100% }
  .plan-tools .preview-action { justify-self:end }
}
</style>
