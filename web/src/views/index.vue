<template>
  <div class="app-container pv-page pv-overview">
    <!-- 基地欢迎条 -->
    <section class="welcome-card">
      <div class="welcome-text">
        <h2 class="welcome-title">
          {{ station.baseName || '光伏基地运行总览' }}
          <span class="welcome-badge">模拟运行</span>
        </h2>
        <p class="welcome-desc">
          工程总装机 {{ project.totalCapacityMw }} MW　·　{{ project.location }}
        </p>
        <button type="button" class="welcome-weather" title="查看气象监测" @click="router.push('/inspection/weather')">
          <el-icon><sunny /></el-icon>
          <span>{{ weatherLine }}</span>
          <el-tag v-if="weatherAlert" :type="weatherAlert.level === '紧急' ? 'danger' : 'warning'" size="small" effect="dark">
            {{ weatherAlert.title }}
          </el-tag>
        </button>
      </div>
      <div class="welcome-actions">
        <el-dropdown v-hasPermi="['sim:trigger']" trigger="click" class="welcome-btn" @command="onTool">
          <el-button plain>演示工具<el-icon class="el-icon--right"><arrow-down /></el-icon></el-button>
        <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="fuse">注入组串故障</el-dropdown-item>
              <el-dropdown-item command="dust">注入沙尘积灰</el-dropdown-item>
              <el-dropdown-item v-if="userStore.can('sim:reset')" command="tour" divided>启动自动闭环演示</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-button type="primary" plain @click="router.push('/analysis/decision')">巡检决策 →</el-button>
        <el-button type="primary" @click="goOrders">{{ openOrders.length ? `处理待办 ${openOrders.length} 单` : '工单中心' }}　→</el-button>
      </div>
    </section>

    <!-- 台账口径提示 -->
    <div class="project-model-strip">
      <div class="project-fact"><span class="project-fact-label">工程档案</span><b>{{ project.projectName }}</b><span>{{ project.totalCapacityMw }} MW · {{ project.location }}</span></div>
      <div class="project-model"><el-tag type="warning" effect="plain">运行沙盘 / 模拟数据</el-tag><span>光伏演示子系统 {{ kpi.capacityMw }} MW · 容量分项未核实 · {{ arrays.length }} 个示范方阵 / {{ strings.length }} 路示范组串</span><el-button link type="primary" @click="router.push('/system/assets')">核对设备台账 ↗</el-button></div>
    </div>

    <section class="priority-focus" :class="primaryAlarm ? 'has-alarm' : openOrders.length ? 'has-orders' : 'is-clear'" aria-live="polite">
      <div class="priority-focus-icon" aria-hidden="true">{{ primaryAlarm ? (primaryAlarm.level === '紧急' ? '!' : '△') : openOrders.length ? '↗' : '✓' }}</div>
      <div class="priority-focus-copy">
        <strong>{{ primaryAlarm ? `${primaryAlarm.level} · ${primaryAlarm.title}` : openOrders.length ? '有待处理工单' : '当前无待处置告警' }}</strong>
        <span>{{ primaryAlarm ? `${primaryAlarm.location} · ${orderOf(primaryAlarm.id)?.status || primaryAlarm.status}` : openOrders.length ? `${openOrders.length} 单待办，处理中 ${processingCount} 单` : '方阵运行状态正常；监测数据按页面标注的模拟口径显示。' }}</span>
      </div>
      <el-button v-if="primaryAlarm" :type="primaryAlarm.level === '紧急' ? 'danger' : 'warning'" @click="station.followAlarm(primaryAlarm.id)">
        {{ orderOf(primaryAlarm.id) ? '查看处置进度' : defectOf(primaryAlarm.id) ? '查看诊断' : '查看巡检任务' }} →
      </el-button>
      <el-button v-else-if="openOrders.length" type="primary" @click="goOrders">处理工单 →</el-button>
      <span v-else class="focus-clear-label">运行正常</span>
    </section>

    <!-- 核心指标 -->
    <section class="stat-grid">
      <pv-kpi-card label="活动告警" :value="activeAlarms.length" unit="条" :sub="alarmSummary" :tone="urgent ? 'danger' : ''" to="/inspection/monitor" />
      <pv-kpi-card label="待处置工单" :value="openOrders.length" unit="单" :sub="`现场处理中 ${processingCount} 单`" to="/diagnosis/orders" />
      <pv-kpi-card label="估算日损失" :value="fmt(kpi.estimatedLossKwh)" unit="kWh" :sub="`预计日恢复 ${fmt(kpi.recoveredKwh)} kWh`" tone="warning" to="/analysis/report" :trail="station.kpiTrail.estimatedLossKwh" />
      <pv-kpi-card label="今日发电" :value="fmt(kpi.todayGenerationMwh)" unit="MWh" :sub="`当前性能比 ${fmt(kpi.pr)}%`" tone="success" :trail="station.kpiTrail.todayGenerationMwh" />
    </section>

    <div class="pv-grid">
      <!-- 方阵运行状态 -->
      <pv-panel-card class="pv-col-7" title="方阵运行状态" flush>
        <template #extra>
          <span class="pv-legend">
            <span>正常 {{ countOf('normal') }}</span>
            <span class="warning"><i class="status-pattern warning-pattern" aria-hidden="true" />预警 {{ countOf('warning') }}</span>
            <span class="fault"><i class="status-pattern fault-pattern" aria-hidden="true" />故障 {{ countOf('fault') }}</span>
          </span>
        </template>
        <div class="pv-zones">
          <button v-for="a in arrays" :key="a.id" type="button" class="pv-zone" :class="a.status" @click="station.openZone(a.id)">
            <b>{{ a.code }}</b>
            <span class="pv-zone-meta">{{ a.stringCount }} 串 · {{ statusName(a.status) }}</span>
            <span class="pv-zone-cells">
              <i v-for="s in station.stringsOf(a.id)" :key="s.id" :class="s.status" :style="cellStyle(s)" :title="`${s.id} ${s.current}A · ${statusName(s.status)} · 偏离基准 ${deviationPct(s)}%`" :aria-label="`${s.id}，${statusName(s.status)}，${s.current}安培，偏离基准${deviationPct(s)}%`" />
            </span>
          </button>
        </div>
        <div class="board-foot">
          <span>{{ faultText }}　·　{{ runningMissions.length }} 项任务执行中</span>
          <el-button link type="primary" @click="router.push('/inspection/gis')">GIS 定位 ↗</el-button>
        </div>
      </pv-panel-card>

      <!-- 优先处理 -->
      <pv-panel-card class="pv-col-5" title="其他活动告警" tag="优先级排序" flush>
        <template v-if="otherAlarms.length">
          <div v-for="a in otherAlarms" :key="a.id" class="pv-alert">
            <div class="pv-alert-top">
              <el-tag :type="a.level === '紧急' ? 'danger' : 'warning'" size="small">{{ a.level }} · {{ orderOf(a.id)?.status || a.status }}</el-tag>
              <time>{{ a.ts }}</time>
            </div>
            <b>{{ a.title }}</b>
            <p>{{ a.location }}</p>
            <div v-if="a.scenario === 'fuse' && a.detail" class="pv-proof">{{ a.detail }}</div>
            <div v-if="orderOf(a.id)" class="pv-alert-meta pv-note">工单 {{ orderOf(a.id).code }} · 创建于 {{ orderOf(a.id).ts }}</div>
            <el-button size="small" @click="station.followAlarm(a.id)">{{ a.kind === 'weather' ? '查看气象' : orderOf(a.id) ? '查看处理进度' : defectOf(a.id) ? '查看诊断' : '查看巡检任务' }}　→</el-button>
          </div>
        </template>
        <app-empty-state v-else :text="primaryAlarm ? '其余告警已在顶部突出显示' : '当前无活动告警'" icon="Bell" />
      </pv-panel-card>

      <!-- 目标组串电流趋势 -->
      <pv-panel-card class="pv-col-8 pv-hide-show" title="目标组串电流趋势" :tag="target ? `${target.deviceCode} · 近 3 分钟` : ''" flush>
        <div class="trend-wrap">
          <pv-e-chart :option="trendOption" :height="260" />
        </div>
      </pv-panel-card>

      <!-- 通知公告 -->
      <pv-panel-card class="pv-col-4 pv-hide-show" title="通知公告" flush>
        <template #extra>
          <el-button v-if="userStore.can('system:manage')" link type="primary" size="small" @click="router.push('/platform/notice')">查看全部</el-button>
        </template>
        <ul v-if="notice.latest.length" class="notice-feed">
          <li v-for="item in notice.latest" :key="item.id" class="pv-feed-item">
            <el-tag :type="item.type === '公告' ? 'success' : 'warning'" size="small" effect="light">{{ item.type }}</el-tag>
            <span class="feed-title" :title="item.title">{{ item.title }}</span>
            <time>{{ (item.updatedAt || item.createdAt || '').slice(5, 16) }}</time>
          </li>
        </ul>
        <app-empty-state v-else text="暂无通知公告" icon="Bell" />
      </pv-panel-card>

      <!-- 最近动态 -->
      <pv-panel-card class="pv-col-12 pv-hide-show" title="最近动态" :tag="`模拟台账 · 工程总容量 ${project.totalCapacityMw} MW`" flush>
        <ul class="event-feed">
          <li v-for="(e, i) in recentEvents" :key="e.ts + i" class="pv-feed-item">
            <time>{{ e.ts }}</time>
            <el-tag size="small" effect="plain" :type="e.type === 'alarm' ? 'danger' : e.type === 'order' ? 'warning' : e.type === 'defect' ? 'success' : 'info'">
              {{ eventTypeName(e.type) }}
            </el-tag>
            <span class="feed-text">{{ e.text }}</span>
          </li>
        </ul>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Index">
import { ArrowDown, Sunny } from '@element-plus/icons-vue'
import useStationStore from '@/store/modules/station'
import useTourStore from '@/store/modules/tour'
import useUserStore from '@/store/modules/user'
import useNoticeStore from '@/store/modules/notice'
import { fmt, eventTypeName } from '@/utils/format'
import { useChartTheme, STATUS_COLORS } from '@/utils/chartTheme'

const router = useRouter()
const station = useStationStore()
const tour = useTourStore()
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
const primaryAlarm = computed(() => activeAlarms.value[0] || null)
const otherAlarms = computed(() => activeAlarms.value.slice(primaryAlarm.value ? 1 : 0))
const openOrders = computed(() => station.openOrders)
const runningMissions = computed(() => station.runningMissions)
const target = computed(() => station.target)

// 气象速览：来自 /api/state 的 station.weather（随轮询刷新）
const wx = computed(() => station.station.weather || {})
const weatherLine = computed(() => {
  const w = wx.value
  if (w.irradiance == null) return '气象数据加载中…'
  return `${w.condition || '—'}　${w.temperature ?? '—'}℃　风 ${w.windSpeed ?? '—'} m/s　辐照 ${Math.round(w.irradiance)} W/m²`
})
const weatherAlert = computed(() => activeAlarms.value.find(a => a.kind === 'weather'))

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
  if (command === 'tour') tour.start()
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
    grid: { left: 44, right: 20, top: 22, bottom: 30 },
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
      axisLabel: { color: t.text, interval: 11, fontSize: 12 },
      axisLine: { lineStyle: { color: t.axis } },
      axisTick: { show: false }
    },
    yAxis: {
      type: 'value',
      name: '电流 A',
      nameTextStyle: { color: t.text },
      max: v => Math.max(10, Math.ceil(v.max + 1)),
      axisLabel: { color: t.text, fontSize: 12 },
      splitLine: { lineStyle: { color: t.line } }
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
              { offset: 0, color: fault ? 'rgba(239, 68, 68, 0.28)' : 'rgba(37, 99, 235, 0.22)' },
              { offset: 1, color: 'rgba(37, 99, 235, 0)' }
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
.welcome-card {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-4);
  flex-wrap: wrap;
  margin-bottom: var(--space-4);
  padding: var(--space-4) var(--space-5);
  border-radius: var(--radius-lg);
  color: #fff;
  background:
    radial-gradient(circle at 88% 0%, rgba(34, 211, 238, 0.28), transparent 42%),
    linear-gradient(118deg, #1d4ed8 0%, #2563eb 52%, #0e7490 100%);

  .welcome-text {
    min-width: 0;
  }

  .welcome-title {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin: 0;
    font-size: var(--text-xl);
    font-weight: 600;
    letter-spacing: 0.01em;
  }

  .welcome-badge {
    padding: 0 7px;
    border-radius: var(--radius-sm);
    background: rgba(255, 255, 255, 0.2);
    font-size: var(--text-xs);
    font-weight: 500;
  }

  .welcome-desc {
    margin: var(--space-1) 0 0;
    font-size: var(--pv-small);
    color: rgba(255, 255, 255, 0.86);
  }

  .welcome-weather {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
    margin: var(--space-2) 0 0;
    padding: 0;
    border: 0;
    background: none;
    font-size: var(--pv-small);
    color: rgba(255, 255, 255, 0.92);
    text-align: left;
    cursor: pointer;

    &:hover {
      text-decoration: underline;
    }
  }

  .welcome-actions {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  :deep(.welcome-btn .el-button) {
    --el-button-bg-color: rgba(255, 255, 255, 0.14);
    --el-button-border-color: rgba(255, 255, 255, 0.42);
    --el-button-text-color: #fff;
    --el-button-hover-bg-color: rgba(255, 255, 255, 0.24);
    --el-button-hover-border-color: rgba(255, 255, 255, 0.62);
    --el-button-hover-text-color: #fff;
  }
}

.priority-focus {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-3);
  min-height: 78px;
  margin: 0 0 var(--space-4);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--border-base);
  border-left: 5px solid var(--pv-ok);
  border-radius: var(--radius-lg);
  background: var(--bg-surface);
  box-shadow: var(--shadow-xs);

  &.has-alarm { border-left-color: var(--pv-danger); background: var(--pv-danger-bg); }
  &.has-orders { border-left-color: var(--pv-warn); background: var(--pv-warn-bg); }
  &.is-clear { border-left-color: var(--pv-ok); }
}

.priority-focus-icon {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border: 2px solid currentColor;
  border-radius: 50%;
  color: var(--pv-ok);
  font-size: 20px;
  font-weight: 800;

  .has-alarm & { color: var(--pv-danger); }
  .has-orders & { color: var(--pv-warn); }
}

.priority-focus-copy {
  display: grid;
  gap: 3px;
  min-width: 0;

  strong { color: var(--text-primary); font-size: var(--pv-size); overflow-wrap: anywhere; }
  span { color: var(--text-secondary); font-size: var(--pv-small); overflow-wrap: anywhere; }
}

.focus-clear-label { color: var(--pv-ok); font-weight: 700; }

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}

.board-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  min-height: 48px;
  font-size: var(--pv-small);
  font-weight: 500;
  color: var(--text-secondary);
}

.pv-alert {
  padding: var(--space-3) 0;

  &:first-of-type {
    padding-top: var(--space-2);
  }
}

.trend-wrap {
  padding: var(--space-1) 0 var(--space-2);
}

.notice-feed,
.event-feed {
  margin: 0;
  padding: var(--space-1) 0 0;
  list-style: none;
}

.feed-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--pv-size);
  color: var(--text-regular);
}

.feed-text {
  min-width: 0;
  overflow-wrap: anywhere;
}

@media screen and (max-width: 1400px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media screen and (max-width: 600px) {
  .priority-focus {
    grid-template-columns: 36px minmax(0, 1fr);
    padding: var(--space-3);

    :deep(.el-button), .focus-clear-label { grid-column: 2; justify-self: start; }
  }

  .priority-focus-icon { width: 32px; height: 32px; font-size: 17px; }

  .stat-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
  }

  .welcome-card {
    padding: var(--space-3);

    .welcome-title {
      font-size: var(--text-lg);
    }
  }
}
</style>
