<template>
  <div class="app-container pv-page pv-overview">
    <FlightStrip />
    <div class="site-summary">
    <section class="site-banner">
      <Sunlight/>
      <button type="button" class="command-open" @click="router.push('/inspection/gis?view=dual&full=1')"><PvGlyph name="pv-gis"/>巡检指挥台 <PvGlyph name="right"/></button>
      <button type="button" class="loop-open" @click="startLoop(true)"><PvGlyph name="pv-route"/>一键闭环演示 <PvGlyph name="right"/></button>
      <div class="site-heading">
        <h2>光伏基地运行总览</h2>
        <button class="project-open" type="button" @click="projectOpen = true">工程档案 <PvGlyph name="right"/></button>
      </div>
      <p class="site-address"><PvGlyph name="pin"/>{{ project.location }}</p>
      <button class="weather-entry" type="button" @click="router.push('/inspection/weather')">{{ station.station.weather?.status === 'fallback' ? '回退模拟' : station.station.weather?.source === 'ec' ? 'EC 格点' : '模拟气象' }} · {{ station.station.weather?.irradiance ?? '—' }} W/m² · {{ station.station.weather?.windSpeed ?? '—' }} m/s <PvGlyph name="right"/></button>
      <div class="site-facts">
        <span>光伏演示子系统 <b>{{ kpi.capacityMw ?? '—' }}</b> MW</span>
        <small>模拟数据 · {{ arrays.length }} 方阵 / {{ strings.length }} 路组串</small>
      </div>
      <el-dropdown trigger="click" class="sim-tools" @command="onTool" placement="bottom-end">
        <button class="quick-open" :class="{ 'tools-open':userStore.can('sim:trigger') }" type="button"><PvGlyph name="dashboard"/>快捷操作<PvGlyph name="down"/></button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item v-for="item in actions" :key="item.path" :command="item.path">
              <PvGlyph :name="item.icon" style="margin-right:10px"/>{{ item.label }}
            </el-dropdown-item>
            <template v-if="userStore.can('sim:trigger')">
            <el-dropdown-item command="fuse" divided>注入组串故障</el-dropdown-item>
            <el-dropdown-item command="dust">注入沙尘积灰</el-dropdown-item>
            <el-dropdown-item v-if="userStore.can('sim:reset')" command="tour" divided>启动自动闭环演示</el-dropdown-item>
            <el-dropdown-item command="loop-auto">一键闭环演示（自动）</el-dropdown-item>
            <el-dropdown-item command="loop-manual">闭环实操（手动）</el-dropdown-item>
            <el-dropdown-item command="console">演示控制台</el-dropdown-item>
            </template>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </section>
    <el-drawer v-model="projectOpen" title="工程档案" size="min(440px,100%)" append-to-body>
      <h3>{{ project.projectName }}</h3>
      <p class="pv-note">{{ project.location }}</p>
      <p>工程总装机 {{ project.totalCapacityMw }} MW</p>
      <el-divider/>
      <el-tag type="warning">运行沙盘 / 模拟数据</el-tag>
      <p>光伏演示子系统 {{ kpi.capacityMw }} MW · 容量分项未核实</p>
      <p>{{ arrays.length }} 个示范方阵 / {{ strings.length }} 路示范组串</p>
      <p class="pv-note">{{ assetBook?.notice }}。首页场景为 AI 生成示意图。</p>
      <el-button type="primary" @click="openBook">核对设备台账</el-button>
    </el-drawer>

    <section class="stat-grid" aria-label="运行指标">
      <pv-kpi-card label="今日发电" :value="fmt(kpi.todayGenerationMwh)" unit="MWh" :sub="`当前性能比 ${fmt(kpi.pr)}%`" :trail="station.kpiTrail.todayGenerationMwh">
        <template #icon><i class="stat-icon"><PvGlyph name="power"/></i></template>
      </pv-kpi-card>
      <pv-kpi-card label="估算日损失" :value="fmt(kpi.estimatedLossKwh)" unit="kWh" :sub="`${station.station.rehearsal?'历单日估算合计':'预计日恢复'} ${fmt(kpi.recoveredKwh)} kWh`" to="/analysis/report" :trail="station.kpiTrail.estimatedLossKwh">
        <template #icon><i class="stat-icon" :class="{warm:kpi.estimatedLossKwh > 0}"><PvGlyph name="loss"/></i></template>
      </pv-kpi-card>
      <pv-kpi-card label="活动告警" :value="activeAlarms.length" unit="条" :sub="alarmSummary" :tone="urgent ? 'danger' : activeAlarms.length ? 'warning' : ''" to="/inspection/monitor">
        <template #icon><i class="stat-icon" :class="{hot:urgent,warm:!urgent && activeAlarms.length}"><PvGlyph name="bell"/></i></template>
      </pv-kpi-card>
      <pv-kpi-card label="待处置工单" :value="openOrders.length" unit="单" :sub="`现场处理中 ${processingCount} 单`" to="/diagnosis/orders">
        <template #icon><i class="stat-icon blue"><PvGlyph name="form"/></i></template>
      </pv-kpi-card>
    </section>

    </div>

    <div class="overview-grid">
      <section class="pv-card array-panel">
        <div class="view-tabs" role="group" aria-label="方阵视图">
          <button type="button" :aria-pressed="!trend" @click="trend=false">方阵运行状态</button>
          <button type="button" :aria-pressed="trend" @click="trend=true">电流趋势</button>
          <div v-if="!trend" class="view-extra">
          <span class="legend"><span>正常 {{ countOf('normal') }}</span><span class="warning">预警 {{ countOf('warning') }}</span><span class="fault">故障 {{ countOf('fault') }}</span></span>
          </div>
          <div v-else class="view-extra">
          <button type="button" v-if="target" class="inline-link" @click="station.openZone(target.arrayId)">查看监测<PvGlyph name="right"/></button>
          </div>
        </div>
        <template v-if="!trend">
        <div class="array-board">
          <button v-for="a in arrays" :key="a.id" type="button" class="array-block" :class="a.status" @click="station.openZone(a.id)"
            :aria-label="`${a.code} 方阵，${statusName(a.status)}，${a.stringCount} 路组串，查看组串监测`">
            <span class="zone-heading">
              <b>{{ a.code }}</b><span>{{ a.stringCount }} 串</span><em>{{ statusName(a.status) }}</em>
            </span>
            <span class="module-grid">
              <i v-for="s in station.stringsOf(a.id)" :key="s.id" :class="s.status" :style="cellStyle(s)"
                :title="`${s.id} · ${s.current} A · ${statusName(s.status)} · 偏离基准 ${deviationPct(s)}%`" />
            </span>
          </button>
        </div>
        <footer class="array-foot">
          <span>{{ arrays.length }} 个方阵 <i/> {{ strings.length }} 路组串</span>
          <span class="string-fault" v-if="countOf('fault')">故障 {{ faultText }}</span>
          <router-link to="/inspection/gis"><PvGlyph name="pv-gis"/> GIS 定位 <PvGlyph name="right"/></router-link>
        </footer>
        </template>
        <div v-else class="trend-panel" aria-label="目标组串电流趋势">
          <span class="pv-note" :title="target?.deviceCode">目标组串电流趋势 · {{ target?.id }} · 近 3 分钟</span>
          <pv-e-chart :option="trendOption" :height="238"/>
        </div>
      </section>
      <section class="pv-card alerts-panel">
        <div class="view-tabs" role="group" aria-label="消息视图">
          <button v-for="(label, id) in {alerts:'告警与待办', events:'最近动态', notices:'通知公告'}" :key="id" type="button" :aria-pressed="feed === id" @click="feed=id">
            {{ label }}<i v-if="id==='alerts' && feed!==id && activeAlarms.length" class="alert-dot"/>
          </button>
        </div>
        <template v-if="feed==='alerts'">
        <div class="alerts-list">
          <article v-for="a in activeAlarms" :key="a.id" class="alarm-row" :class="{critical:a.level === '紧急'}">
            <div class="alarm-line">
              <strong><PvGlyph :name="a.level === '紧急' ? 'alert' : 'pv-clean'"/>{{ a.level }}</strong>
              <span>{{ orderOf(a.id)?.status || a.status }}</span>
              <el-popover v-if="a.scenario === 'fuse' && a.detail" trigger="click" title="断路判据" width="min(340px,86vw)" :content="a.detail">
                <template #reference><button class="evidence-link" type="button">断路判据</button></template>
              </el-popover>
              <time :title="a.ts">{{ friendlyTime(a.ts) }}</time>
            </div>
            <p>{{ a.title }}</p>
            <div class="alarm-line">
              <span class="place">{{ a.location }}</span>
              <button type="button" class="inline-link" @click="station.followAlarm(a.id)">
                {{ a.kind==='weather' ? '查看气象' : orderOf(a.id) ? '查看处置进度' : defectOf(a.id) ? '查看诊断' : '查看巡检任务' }} <PvGlyph name="arrow"/>
              </button>
            </div>
            <div v-if="orderOf(a.id)" class="pv-note">工单 {{ orderOf(a.id).code }} · 创建于 {{ orderOf(a.id).ts }}</div>

          </article>
          <div v-if="!activeAlarms.length" class="no-alarm">
            <PvGlyph :name="openOrders.length ? 'form':'safe'"/>
            <strong>{{ openOrders.length ? '有待处理工单' : '当前无待处置告警' }}</strong>
            <span>{{ openOrders.length ? `${openOrders.length} 单待办，处理中 ${processingCount} 单` : '方阵运行状态正常 · 模拟数据' }}</span>
            <el-button v-if="openOrders.length" type="primary" @click="goOrders">处理工单</el-button>
          </div>
        </div>
        <div class="alerts-actions">
        <router-link class="mission-link" to="/inspection/missions">
          <PvGlyph name="pv-drone"/><span>执行中的巡检任务</span><b>{{ runningMissions.length }} 项</b><PvGlyph name="right"/>
        </router-link>
          <button type="button" class="inline-link" @click="goOrders">{{ openOrders.length ? `处理待办 ${openOrders.length} 单` : '工单中心' }}<PvGlyph name="right"/></button>
        </div>
        </template>
        <div v-else-if="feed==='events'" class="feed-pane">
          <span class="pv-note">模拟台账</span>
        <ul class="event-feed">
          <li v-for="(e, i) in recentEvents" :key="e.ts + i" class="pv-feed-item">
            <time :title="e.ts">{{ friendlyTime(e.ts) }}</time>
            <el-tag size="small" effect="light" :type="e.type === 'alarm' ? 'danger' : e.type === 'order' ? 'warning' : e.type === 'defect' ? 'success' : 'info'">{{ eventTypeName(e.type) }}</el-tag>
            <span class="feed-text">{{ e.text }}</span>
          </li>
        </ul>
        <app-empty-state v-if="!recentEvents.length" text="暂无动态" />
        </div>
        <div v-else class="feed-pane">
          <el-button v-if="userStore.can('system:manage')" link type="primary" size="small" @click="router.push('/platform/notice')">查看全部</el-button>
        <ul v-if="notice.latest.length" class="notice-feed">
          <li v-for="item in notice.latest" :key="item.id" class="pv-feed-item">
            <el-tag :type="item.type === '公告' ? 'success' : 'warning'" size="small">{{ item.type }}</el-tag>
            <span class="feed-title" :title="item.title">{{ item.title }}</span>
            <time>{{ (item.updatedAt || item.createdAt || '').slice(5, 16) }}</time>
          </li>
        </ul>
        <app-empty-state v-else text="暂无通知公告" icon="Bell" />
        </div>
      </section>
    </div>
  </div>
</template>

<script setup name="Index">
import FlightStrip from '@/components/FlightStrip.vue'
import Sunlight from '@/components/Pv/Sunlight.vue'
const trend = ref(false)
const feed = ref('alerts')
import useStationStore from '@/store/modules/station'
import useTourStore from '@/store/modules/tour'
import useLoopStore from '@/store/modules/loop'
import useUserStore from '@/store/modules/user'
import useNoticeStore from '@/store/modules/notice'
import { fmt, eventTypeName } from '@/utils/format'
import { useChartTheme, STATUS_COLORS } from '@/utils/chartTheme'

const router = useRouter()
const station = useStationStore()
const tour = useTourStore()
const loop = useLoopStore()

/** 一键闭环演示入口：自动演示；rail 内可暂停/继续或切回手动实操 */
async function startLoop(auto = true) {
  if (loop.active) {
    if (auto) loop.setAuto()
    else loop.toManual()
    loop.folded = false
    return
  }
  await loop.start({ auto })
}
const userStore = useUserStore()
const notice = useNoticeStore()

const kpi = computed(() => station.kpi)
const project = computed(() => station.station.project || {
  projectName: station.station.baseName || '项目档案待配置',
  location: station.station.location || '项目地点待确认',
  totalCapacityMw: '—',
  dataMode: '模拟数据'
})
const arrays = computed(() => station.arrays)
const strings = computed(() => station.strings)
const assetBook = computed(() => station.assetBook)
const activeAlarms = computed(() => station.activeAlarms)
const projectOpen = ref(false)
const actions = [
  { icon:'pv-route', label:'巡检决策', path:'/analysis/decision' },
  { icon:'pv-clean', label:'清洗决策', path:'/analysis/cleaning' },
  { icon:'pv-ai', label:'AI 诊断', path:'/diagnosis/ai' },
  { icon:'form', label:'工单中心', path:'/diagnosis/orders' },
  { icon:'documentation', label:'分析报告', path:'/analysis/report' },
  { icon:'tree-table', label:'设备台账', path:'/system/assets' }
]
function openBook() {
  projectOpen.value = false
  router.push('/system/assets')
}
function friendlyTime(ts) {
  if (!ts) return '—'
  return ts.slice(0,10) === station.history.at(-1)?.ts?.slice(0,10) ? ts.slice(11,19) : ts.slice(5,16)
}
const openOrders = computed(() => station.openOrders)
const runningMissions = computed(() => station.runningMissions)
const target = computed(() => station.target)

const urgent = computed(() => activeAlarms.value.some(a => a.level === '紧急'))
const alarmSummary = computed(() => {
  if (!activeAlarms.value.length) return '暂无未关闭告警'
  return [...new Set(activeAlarms.value.map(a => a.level))].map(level => `${level} ${activeAlarms.value.filter(a => a.level === level).length} 条`).join(' · ')
})
const processingCount = computed(() => openOrders.value.filter(o => o.status === '处理中').length)
const recentEvents = computed(() => station.events.slice(-8).reverse())

onMounted(() => notice.load())

function countOf(status) {
  return arrays.value.filter(a => a.status === status).length
}

function statusName(status) {
  return { normal: '正常', warning: '预警', fault: '故障' }[status] || status
}

/** 组串电流相对自身基准的偏离幅度（百分比，只读展示，不参与状态判定） */
function deviationPct(s) {
  if (!s.baseCurrent) return '—'
  return Math.round(Math.abs(s.current - s.baseCurrent) / s.baseCurrent * 100)
}

/**
 * 预警/故障格子按偏离幅度调制视觉强度，让早期轻度偏离和严重异常在方阵缩略图里可区分；
 * 状态分类本身仍完全由后端判据给出，这里只做强弱着色，不改变三态结论。
 */
function cellStyle(s) {
  if (s.status === 'normal' || !s.baseCurrent) return {}
  const pct = Math.abs(s.current - s.baseCurrent) / s.baseCurrent
  const intensity = Math.max(0.35, Math.min(1, pct / 0.3))
  return { '--cell-intensity': intensity }
}

const orderOf = (alarmId) => station.openOrders.find(o => o.alarmId === alarmId)
const defectOf = (alarmId) => station.defects.find(d => d.alarmId === alarmId)

const faultText = computed(() => {
  const ids = strings.value.filter(x => x.status === 'fault').map(x => x.id)
  return ids.length ? ids.join('、') : '无故障组串'
})

function goOrders() {
  station.orderFilter = ''
  station.selectedWO = station.openOrders[0]?.id || null
  router.push('/diagnosis/orders')
}

function onTool(command) {
  if (command === '/diagnosis/orders') return goOrders()
  if (actions.some(item => item.path === command)) return router.push(command)
  if (command === 'tour') tour.start()
  else if (command === 'loop-auto') startLoop(true)
  else if (command === 'loop-manual') startLoop(false)
  else if (command === 'console') router.push('/system/console')
  else station.trigger(command)
}

// 目标组串近 60 个采样点的电流，附同组中位数参考线；故障时曲线转红
const chartTheme = useChartTheme()
const trendOption = computed(() => {
  const t = chartTheme.value
  const history = station.history.slice(-60)
  const fault = target.value?.status === 'fault'
  const color = fault ? STATUS_COLORS.danger[0] : t.series[0]
  const medianValue = station.currentEvidence?.median
  return {
    grid: { left: 44, right: 24, top: 28, bottom: 22 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: t.tooltipBg,
      borderColor: t.axis,
      textStyle: { color: t.text, fontSize: 12 },
      valueFormatter: v => (v == null ? '—' : v + ' A')
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: history.map(h => h.ts.slice(11)),
      axisLabel: { color: t.text, hideOverlap:true, fontSize: 12 },
      axisLine: { lineStyle: { color: t.axis } },
      axisTick: { show: false }
    },
    yAxis: {
      type: 'value',
      name: '电流 A',
      nameGap: 11, splitNumber: 4,
      nameTextStyle: { color: t.text },
      max: v => Math.max(10, Math.ceil(v.max + 1)),
      axisLabel: { color: t.text, fontSize: 12 },
      splitLine: { lineStyle: { color: t.line, type: 'dashed' } }
    },
    series: [
      {
        name: target.value?.id || '目标组串',
        type: 'line',
        smooth: true,
        showSymbol: false,
        data: history.map(h => h.current),
        lineStyle: { color, width: 2.5 },
        itemStyle: { color },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0, y: 0, x2: 0, y2: 1,
            colorStops: [
              { offset: 0, color: fault ? 'rgba(239, 68, 68, 0.28)' : 'rgba(11, 144, 135, 0.22)' },
              { offset: 1, color: 'rgba(11, 144, 135, 0)' }
            ]
          }
        },
        markLine: Number.isFinite(medianValue)
          ? {
              silent: true,
              symbol: 'none',
              lineStyle: { color: t.series[1], type: 'dashed', width: 1.5 },
              label: { color: t.series[1], formatter: `同组中位数 ${Number(medianValue).toFixed(2)} A`, position: 'insideEndTop' },
              data: [{ yAxis: medianValue }]
            }
          : undefined
      }
    ]
  }
})
</script>

<style lang="scss" scoped>
.pv-overview {
  --gap:clamp(16px,1.45vw,26px); --pad:clamp(22px,2vw,36px);
  --normal:#168c83; --warning:#de9225; --danger:#da4257;
  --cell:#40798b; --edge:#2f6173; --glass:#ffffff43;
}
:global(html.dark .pv-overview) { --normal:#45c7ae; --warning:#f9b647; --danger:#ff7b83; --cell:#5895a8; --edge:#377386 }
.site-summary, .pv-overview .pv-card {
  background:var(--bg-surface); border:1px solid var(--border-light);
  box-shadow:var(--shadow-sm); border-radius:var(--radius-xl);
}
.site-summary { margin-bottom:var(--gap); overflow:hidden }
.site-banner {
  position:relative; isolation:isolate; display:flex; align-items:flex-start; justify-content:center; flex-direction:column;
  min-height:clamp(172px,22vh,252px); padding:26px var(--pad); color:#122f3e;
  background:linear-gradient(96deg, #eef7f9 0%, #eef7f9f7 18%, #edf6f8ed 34%, #e4f1f5cf 46%, #e6f2ff0d 68%),
    url('@/assets/images/kubuqi.webp') center 45% / cover;
  & > *:not(.sunlight,.sim-tools) { position:relative }
  button { font-family:inherit; color:inherit; cursor:pointer; border:0; display:inline-flex; align-items:center; gap:4px; transition:background .18s }
}
:global(html.dark .pv-overview .site-banner) {
  color:#f7ffff; background:linear-gradient(95deg,#103244 3%,#103244f0 23%,#103244d9 35%,#10324442 76%),url('@/assets/images/kubuqi.webp') center 45% / cover;
}
.site-heading, .site-address, .site-facts { display:flex; align-items:center; flex-wrap:wrap }
.site-heading {
  gap:18px;
  h2 { font-size:calc(var(--pv-large) + 14px); font-weight:700; letter-spacing:-.025em; margin:0; line-height:1.35 }
}
.project-open { font-size:var(--pv-small); padding:6px 8px; border-radius:7px; background:transparent; opacity:.84; &:hover {background:#8aabba33;opacity:1} }
.site-address { font-size:var(--pv-small); margin:8px 0 2px; gap:6px; opacity:.82 }
.site-facts { gap:6px 18px; font-size:var(--pv-small);
  b { font:600 calc(var(--pv-large) + 1px)/1.3 'Segoe UI',var(--font-sans); margin-left:6px }
  span + span { padding-left:18px; border-left:1px solid #87a7ae77 }
  small { font-size:12px; opacity:.86 }
}
.sim-tools {
  position:absolute; right:24px; bottom:22px;
  .quick-open { background:#ffffffec; backdrop-filter:blur(12px); color:#153c46; border:1px solid #ffffffab; box-shadow:0 3px 16px #0c1f2c19; border-radius:10px; height:40px; gap:8px; font-size:14px; font-weight:600; padding:0 14px }
  .quick-open:hover { background:white }
}
.stat-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); padding-block:clamp(17px,2.3vh,26px) }
.stat-grid :deep(.pv-kpi) {
  position:relative; padding:3px var(--pad); border:0; border-radius:0; box-shadow:none;
  & + .pv-kpi { border-left:1px solid var(--border-light) }
  .pv-kpi-value { font-size:calc(var(--pv-number) + 8px); letter-spacing:-.045em; line-height:1.2; margin:8px 0 5px }
  .pv-kpi-sub { line-height:1.45 }
  .pv-kpi-trail polyline { stroke:var(--pv-info) }
  .pv-kpi-trail { bottom:28px; right:var(--pad); opacity:.72 }
  .pv-kpi-trail + .pv-kpi-sub { padding:0 }
  .pv-kpi-label > svg { margin-left:0; opacity:.6 }
  &.is-clickable:hover { transform:none; box-shadow:none }
  &.is-clickable:hover .pv-kpi-label { color:var(--el-color-primary) }
  &:focus-visible { outline-offset:-3px }
}
.stat-icon {
  color:var(--pv-info); font-size:15px; display:flex;
  &.warm { color:var(--pv-warn) }
  &.hot { color:var(--pv-danger) }
}
.overview-grid { display:grid; grid-template-columns:minmax(0,1.56fr) minmax(390px,1fr); gap:var(--gap); align-items:stretch }
.pv-overview .overview-grid > .pv-card { margin:0; min-width:0; display:flex; flex-direction:column; padding:0 var(--pad) 21px; overflow:hidden }
.view-tabs {
  display:flex; align-items:center; flex-wrap:wrap; gap:0 24px; border-bottom:1px solid var(--border-lighter);
  > button {
    font:500 var(--pv-size) var(--font-sans); background:none; cursor:pointer; border:0; color:var(--text-secondary);
    display:flex; align-items:center; min-height:62px; position:relative; padding:0;
    &:hover { color:var(--el-color-primary) }
    &[aria-pressed=true] { color:var(--text-primary); font-weight:650; font-size:var(--pv-large) }
    &[aria-pressed=true]:after { content:''; position:absolute; left:0; bottom:-1px; width:100%; height:3px; border-radius:2px; background:var(--el-color-primary) }
  }
}
.view-extra { margin-left:auto }
.alert-dot { width:6px; height:6px; border-radius:50%; background:var(--pv-danger); margin-left:6px }
.trend-panel,.feed-pane { padding-top:18px }
.feed-pane { max-height:310px; overflow:auto }
.legend, .legend span, .zone-heading, .array-foot, .array-foot a, .inline-link, .mission-link, .alarm-line, .alarm-line strong { display:flex; align-items:center }
.legend { gap:14px; font-size:var(--pv-small); color:var(--text-secondary) }
.legend span::before, .zone-heading em::before {
  content:''; width:7px; height:7px; background:var(--state,var(--normal)); border-radius:50%; margin-right:6px; display:inline-block; vertical-align:1px;
}
.warning { --state:var(--warning) }
.fault { --state:var(--danger) }
.array-board {
  display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); flex:1;
  gap:10px clamp(10px,1vw,22px); padding-block:clamp(12px,1.7vh,20px); margin-inline:-9px;
}
.array-block {
  min-width:0; text-align:left; padding:10px 11px 14px; color:var(--text-primary); border:1px solid transparent; border-radius:12px;
  background:none; font:inherit; cursor:pointer; transition:background .18s,border-color .18s,transform .18s;
  &:hover { background:var(--bg-surface-2); border-color:var(--border-lighter); transform:translateY(-1px) }
  &:focus-visible { outline:2px solid var(--color-primary); outline-offset:1px }
}
.zone-heading {
  gap:6px; margin-bottom:11px; flex-wrap:wrap;
  b { font-size:calc(var(--pv-large) - 1px); font-weight:650; line-height:1.3 }
  span { color:var(--text-secondary); font-size:var(--text-xs) }
  em { font-size:var(--text-xs); font-style:normal; margin-left:auto; color:var(--pv-ok) }
  .fault & em { color:var(--pv-danger) }
  .warning & em { color:var(--pv-warn) }
}
.module-grid {
  display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:5px 3px; transform:skewX(-9deg); margin:0 4px;
  i {
    height:clamp(17px,2.35vh,26px); border-radius:2px; box-shadow:0 2px var(--edge);
    background:linear-gradient(90deg,transparent 48%,var(--glass) 48% 52%,transparent 52%),
      linear-gradient(transparent 48%,var(--glass) 48% 52%,transparent 52%),
      linear-gradient(145deg,color-mix(in srgb,var(--cell) 78%,white),var(--cell));
  }
  .warning, .fault {
    --cell:color-mix(in srgb,var(--state) calc(55% + 45% * var(--cell-intensity,1)),var(--bg-surface));
    --edge:color-mix(in srgb,var(--cell) 80%,#573721)
  }
  .fault { background:repeating-linear-gradient(135deg,var(--danger) 0 4px,#ad3144 4px 7px); outline:2px solid var(--pv-danger); outline-offset:1px }
}
.array-foot { gap:8px; border-top:1px solid var(--border-lighter); padding-top:17px; color:var(--text-secondary); font-size:var(--pv-small); flex-wrap:wrap;
  i { display:inline-block; height:11px; width:1px; margin:0 8px; background:var(--border-base); vertical-align:middle }
  .string-fault { color:var(--pv-danger) }
  a { margin-left:auto }
}
.array-foot a,.inline-link {
  color:var(--el-color-primary); font-size:var(--pv-small); font-weight:500; gap:4px; padding:0; border:0; background:none; white-space:nowrap; cursor:pointer; font-family:inherit; line-height:1.6;
  svg:last-child { width:14px; transition:transform .18s }
  &:hover svg:last-child { transform:translateX(2px) }
}
.alerts-list { display:flex; flex-direction:column; flex:1; justify-content:center }
.alarm-row {
  --badge-bg:var(--pv-warn-bg); --badge:var(--pv-warn);
  padding:14px 0;
  &.critical { --badge-bg:var(--pv-danger-bg); --badge:var(--pv-danger) }
  & + & { border-top:1px solid var(--border-lighter) }
  p { margin:7px 0; font-size:var(--pv-size); font-weight:600; line-height:1.5; overflow-wrap:anywhere }
  .evidence-link { font:inherit; font-size:var(--text-xs); color:var(--pv-info); background:none; padding:0 0 0 10px; border:none; border-left:1px solid var(--border-base); cursor:pointer }
}
.alarm-line {
  gap:9px; font-size:var(--pv-small); color:var(--text-secondary); line-height:1.5;
  strong { color:var(--badge); background:var(--badge-bg); padding:2px 7px; gap:4px; border-radius:5px; font-weight:600; font-size:var(--text-xs) }
  .place { overflow-wrap:anywhere }
  > :last-child { margin-left:auto }
}
.alerts-actions,.mission-link { display:flex; align-items:center; gap:9px; flex-wrap:wrap }
.alerts-actions { justify-content:space-between; border-top:1px solid var(--border-lighter); padding-top:17px }
.mission-link {
  font-size:var(--pv-small); color:var(--text-regular);
  svg:first-child { color:var(--pv-info) }
  &:hover { color:var(--pv-info) }
}
.no-alarm {
  display:flex; flex-direction:column; align-items:center; gap:7px; padding:16px 0 24px;
  svg { width:60px; height:60px; padding:12px; color:var(--pv-ok); background:var(--pv-ok-bg); border-radius:50%; margin-bottom:6px; stroke-width:1.5 }
  strong { font-size:var(--pv-size) }
  span { font-size:var(--pv-small); color:var(--text-secondary) }
}
.site-summary { position:relative }
.site-summary:after { content:''; display:block; height:3px; background:linear-gradient(90deg,var(--color-primary),color-mix(in srgb,var(--color-primary) 8%,transparent) 72%,transparent) }
.stat-grid :deep(.pv-kpi-label) { font-weight:550; color:var(--text-secondary) }
.stat-grid :deep(.pv-kpi:nth-child(1) .pv-kpi-value) { color:var(--pv-info) }
.alerts-panel:has(.alarm-row.critical) { border-top:2px solid var(--pv-danger) }
.event-feed, .notice-feed { margin:0; padding:0; list-style:none; overflow-wrap:anywhere }
.feed-title { flex:1; white-space:nowrap; overflow:hidden; text-overflow:ellipsis }
@media (min-width:1081px) and (max-height:810px) {
  .site-banner { min-height:162px; padding-block:20px }
  .site-address { margin-block:7px 18px }
  .stat-grid { padding-block:15px }
  .view-tabs > button { min-height:57px }
  .array-board { gap:6px 14px; padding-block:12px }
  .alarm-row { padding-block:12px }
  .pv-overview .overview-grid > .pv-card { padding-bottom:16px }
}
@media(max-width:1250px) {
  .pv-overview { --pad:20px }
  .array-board { column-gap:4px }
  .site-facts small { flex-basis:100% }
  .view-tabs { column-gap:15px }
}
@media(max-width:1080px) {
  .overview-grid { grid-template-columns:minmax(0,1fr) }
  .alerts-panel { grid-row:1 }
  .site-facts small { flex-basis:100% }
  .zone-heading span { font-size:12px }
  .stat-grid :deep(.pv-kpi-trail) { display:none }
}
@media(max-width:820px) {
  .pv-overview { --gap:14px; --pad:17px }
  .site-banner { min-height:175px; padding-block:18px; background-position:center,65% 45%; background-image:linear-gradient(100deg,#ecf6f9fc,#ecf6f9ed 50%,#ecf6f953 100%),url('@/assets/images/kubuqi.webp') }
  .site-heading h2 { font-size:calc(var(--pv-large) + 3px) }
  .site-heading { gap:6px }
  .site-address { flex-wrap:nowrap; font-size:12px; max-width:100%; text-wrap:balance; margin-block:7px 10px }
  .sim-tools { right:11px; bottom:11px;
    .quick-open { font-size:12px; height:30px; padding-inline:8px; gap:4px }
    svg:first-child { display:none }
  }
  .project-open { font-size:12px; padding:3px }
  .site-facts { font-size:12px; column-gap:8px;
    b { font-size:15px; margin-left:2px }
    span + span { padding-left:8px }
    small { margin-top:5px }
  }
  .stat-grid { grid-template-columns:repeat(2,minmax(0,1fr)); row-gap:16px; padding-block:17px }
  .stat-grid :deep(.pv-kpi) { padding:0 14px;
    &:nth-child(3) { border:0 }
    .pv-kpi-value { font-size:calc(var(--pv-number) - 2px); margin-block:4px 2px }
    .pv-kpi-sub { font-size:var(--text-xs) }
    .pv-kpi-label > svg { display:none }
  }
  .stat-icon { font-size:13px }
  .array-board { grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px }
  .zone-heading { gap:4px; span {font-size:11px} }
  .legend { font-size:12px; gap:8px }
  .view-tabs { column-gap:16px }
  .view-tabs > button { min-height:54px; font-size:13px }
  .view-tabs > button[aria-pressed=true] { font-size:15px }
  .alarm-line { flex-wrap:wrap }
  .array-foot { font-size:12px }
  .mission-link { gap:5px }
}
@media(max-width:540px) {
  .pv-overview .overview-grid > .pv-card { padding-inline:15px }
  .site-summary, .pv-overview .pv-card { border-radius:14px }
  .site-heading h2 { max-width:100%; overflow-wrap:anywhere }
  .array-panel .view-tabs { border:0 }
  .view-extra { flex-basis:100%; border-top:1px solid var(--border-lighter); padding-top:16px }
  .site-facts small { flex-basis:calc(100% - 78px) }
  .site-address { font-size:11.8px }
}
@media(max-width:365px) {
  .zone-heading span { display:none }
  .site-banner { padding-bottom:50px }
  .site-facts small { flex-basis:100% }
  .site-facts span + span { border:0; padding:0 }
  .view-tabs { column-gap:10px }
}
@media(prefers-reduced-motion:reduce) { .array-block:hover { transform:none } }

.command-open,.loop-open,.weather-entry {display:inline-flex;align-items:center;gap:7px;border:0;cursor:pointer;font:inherit;font-weight:600}
.command-open {position:absolute!important;right:24px;top:22px;z-index:1;color:white!important;background:#006e69;padding:12px 16px;border-radius:11px;box-shadow:0 4px 14px #003e453b}
.command-open:hover{background:#005951}
.loop-open {position:absolute!important;right:24px;top:72px;z-index:1;color:white!important;background:#0c5964;padding:10px 16px;border-radius:11px;border:1px solid rgba(119,238,210,.65)!important;box-shadow:0 4px 14px #003e453b}
.loop-open:hover{background:#08464f}
.weather-entry {padding:3px 0;margin:4px 0 8px;color:var(--color-primary);background:none;font-size:13px}
@media(max-width:760px){.command-open,.loop-open{position:relative!important;inset:auto;margin:0 0 10px;padding:8px 12px;font-size:14px}.site-heading{flex-wrap:wrap}}
</style>
