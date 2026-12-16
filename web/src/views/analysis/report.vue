<template>
  <div class="app-container pv-page">
    <pv-page-header title="运维分析报告" description="巡检效率、缺陷闭环、电量恢复与少人化指标">
      <template #actions>
        <div class="pv-no-print pv-report-actions">
          <el-button @click="station.exportWorkOrdersCsv()">导出工单CSV</el-button>
          <el-button type="primary" @click="printReport">打印 / 导出PDF</el-button>
        </div>
      </template>
    </pv-page-header>

    <!-- 核心指标 -->
    <div class="pv-grid pv-kpi-grid">
      <pv-kpi-card label="巡检周期" :value="cycleText" unit="天" />
      <pv-kpi-card label="缺陷定位" :value="k.avgLocateMin == null ? '暂无' : k.avgLocateMin" :unit="k.avgLocateMin == null ? '' : '分钟'" />
      <pv-kpi-card label="工单闭环率" :value="k.closedOrderRate == null ? '暂无' : k.closedOrderRate" :unit="k.closedOrderRate == null ? '' : '%'" />
      <pv-kpi-card label="预计日恢复电量" :value="fmt(k.recoveredKwh)" unit="kWh" tone="success" />
    </div>

    <div class="pv-grid">
      <!-- 近 30 天运行趋势 -->
      <pv-panel-card class="pv-col-12" title="近 30 天运行趋势" :tag="historyNote" flush>
        <template #extra>
          <el-button size="small" class="pv-no-print" @click="loadHistory">刷新</el-button>
        </template>
        <template v-if="historyDays.length">
          <div class="history-grid">
            <div>
              <p class="pv-note">日发电量与日辐照量</p>
              <pv-e-chart :option="genOption" :height="200" />
            </div>
            <div>
              <p class="pv-note">实时 PR（按辐照归一）</p>
              <pv-e-chart :option="prOption" :height="200" />
            </div>
            <div>
              <p class="pv-note">新增告警（按类型）</p>
              <pv-e-chart :option="alarmOption" :height="200" />
            </div>
            <div>
              <p class="pv-note">气象日汇总：可飞小时 / 日辐照</p>
              <el-table :data="historyDays" size="small" class="history-table">
                <el-table-column prop="date" label="日期" width="90" />
                <el-table-column label="发电 MWh" width="95" align="right">
                  <template #default="{ row }">{{ row.generationMwh }}</template>
                </el-table-column>
                <el-table-column label="可飞 h" width="80" align="right">
                  <template #default="{ row }">{{ row.flyableHours }}</template>
                </el-table-column>
                <el-table-column label="辐照" width="90" align="right">
                  <template #default="{ row }">{{ row.ghiKwhM2 }}</template>
                </el-table-column>
                <el-table-column label="沙尘 h" width="80" align="right">
                  <template #default="{ row }">{{ row.dustHours || '—' }}</template>
                </el-table-column>
                <el-table-column label="告警" width="70" align="right">
                  <template #default="{ row }">{{ row.alarms?.total || 0 }}</template>
                </el-table-column>
                <el-table-column label="关单" width="70" align="right">
                  <template #default="{ row }">{{ row.ordersClosed }}</template>
                </el-table-column>
              </el-table>
            </div>
          </div>
        </template>
        <app-empty-state v-else text="暂无历史数据" icon="TrendCharts" />
      </pv-panel-card>

      <!-- 本次模拟结果 -->
      <pv-panel-card class="pv-col-8" title="本次模拟结果 · 周期为规划目标" flush>
        <pv-e-chart v-if="station.workOrders.length" :option="recoveryOption" :height="220" class="pv-report-chart" />
        <el-table :data="station.workOrders" size="small">
          <el-table-column label="工单" prop="code" min-width="140" />
          <el-table-column label="缺陷" min-width="160">
            <template #default="{ row }">
              <span class="pv-cell-ellipsis">{{ row.title }}</span>
            </template>
          </el-table-column>
          <el-table-column label="位置" min-width="140">
            <template #default="{ row }">
              <span class="pv-cell-ellipsis">{{ row.location }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <pv-status-tag :status="row.status" />
            </template>
          </el-table-column>
          <el-table-column label="恢复电量" width="110">
            <template #default="{ row }">{{ row.status === '已关闭' ? (row.creditedKwh ?? row.lossKwhPerDay) + ' kWh/日' : '待验收' }}</template>
          </el-table-column>
          <el-table-column label="关闭时间" min-width="150">
            <template #default="{ row }">{{ row.closedAt || '—' }}</template>
          </el-table-column>
        </el-table>
      </pv-panel-card>

      <!-- 验收进度与结论 -->
      <pv-panel-card class="pv-col-4" title="工单验收进度">
        <p class="pv-progress-text">已关闭 {{ closed.length }} 单，待验收或处理中 {{ station.workOrders.length - closed.length }} 单</p>
        <el-progress :percentage="percent" :stroke-width="14" />
        <h3 class="pv-section-title">报告结论</h3>
        <p class="pv-note">系统以无人机自动巡检扩大复杂地形覆盖，以组串电气数据减少无效飞行，以工单状态机连接现场处置和复飞验证，形成可审计闭环。</p>
        <div class="pv-timeline pv-report-timeline">
          <div v-for="(e, i) in reportEvents" :key="e.ts + i" class="pv-tl-item">
            <div class="pv-tl-time">{{ e.ts }}</div>
            <span>{{ e.text }}</span>
          </div>
        </div>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Report">
import useStationStore from '@/store/modules/station'
import { fmt } from '@/utils/format'
import { useChartTheme } from '@/utils/chartTheme'
import { getDailyHistory } from '@/api/history'

const station = useStationStore()
const k = computed(() => station.kpi)

/* ---------- 近 30 天运行趋势 ---------- */
const historyDays = ref([])
const historySynthetic = ref(false)
const historyNote = computed(() => (historySynthetic.value ? '含气象模型回填区间' : '实测口径'))

async function loadHistory() {
  try {
    const res = await getDailyHistory(30)
    historyDays.value = res.data?.days || []
    historySynthetic.value = !!res.data?.synthetic
  } catch {
    historyDays.value = []
  }
}

onMounted(loadHistory)

const closed = computed(() => station.workOrders.filter(w => w.status === '已关闭'))
const percent = computed(() => {
  const total = station.workOrders.length
  return total ? Math.round(100 * closed.value.length / total) : 0
})

const cycleText = computed(() =>
  k.value.manualCycleDays == null || k.value.targetCycleDays == null ? null : `${k.value.manualCycleDays}→${k.value.targetCycleDays}`
)

const reportEvents = computed(() => station.events.slice(-10).reverse())

function printReport() {
  window.print()
}

/* 各工单恢复电量柱状图：未关闭工单取 0 并在名称后标注（待验收） */
const chartTheme = useChartTheme()

/* 近 30 天趋势图 */
const historyBase = () => {
  const t = chartTheme.value
  return {
    grid: { left: 44, right: 44, top: 26, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: t.tooltipBg,
      borderColor: t.axis,
      textStyle: { color: t.text, fontSize: 12 }
    },
    xAxis: {
      type: 'category',
      data: historyDays.value.map(r => r.date.slice(5)),
      axisLabel: { color: t.text, fontSize: 11, interval: 4 },
      axisLine: { lineStyle: { color: t.axis } },
      axisTick: { show: false }
    },
    yAxis: {
      type: 'value',
      nameTextStyle: { color: t.text },
      axisLabel: { color: t.text, fontSize: 11 },
      splitLine: { lineStyle: { color: t.line } }
    }
  }
}

const genOption = computed(() => {
  const t = chartTheme.value
  const opt = historyBase()
  opt.yAxis.name = 'MWh'
  opt.yAxis[1] = {
    type: 'value',
    name: 'kWh/m²',
    nameTextStyle: { color: t.text },
    axisLabel: { color: t.text, fontSize: 11 },
    splitLine: { show: false }
  }
  opt.series = [
    {
      name: '日发电量',
      type: 'bar',
      barMaxWidth: 14,
      itemStyle: { color: t.series[0], borderRadius: [3, 3, 0, 0] },
      data: historyDays.value.map(r => r.generationMwh)
    },
    {
      name: '日辐照量',
      type: 'line',
      yAxisIndex: 1,
      smooth: true,
      showSymbol: false,
      lineStyle: { color: '#f59e0b', width: 2 },
      itemStyle: { color: '#f59e0b' },
      data: historyDays.value.map(r => r.ghiKwhM2)
    }
  ]
  opt.legend = { data: ['日发电量', '日辐照量'], textStyle: { color: t.text }, top: 0, right: 8, itemWidth: 14 }
  return opt
})

const prOption = computed(() => {
  const t = chartTheme.value
  const opt = historyBase()
  opt.yAxis.name = '%'
  const rows = historyDays.value.filter(r => r.livePrAvg != null)
  opt.xAxis.data = rows.map(r => r.date.slice(5))
  opt.series = [{
    name: '实时 PR 均值',
    type: 'line',
    smooth: true,
    showSymbol: false,
    lineStyle: { color: t.series[1], width: 2 },
    itemStyle: { color: t.series[1] },
    areaStyle: { color: 'rgba(37, 99, 235, 0.10)' },
    data: rows.map(r => r.livePrAvg)
  }]
  return opt
})

const alarmOption = computed(() => {
  const t = chartTheme.value
  const opt = historyBase()
  opt.yAxis.name = '条'
  const kinds = [
    ['fuse', '组串故障', t.series[0]],
    ['dust', '积灰', t.series[1]],
    ['weather', '气象', '#f59e0b']
  ]
  opt.series = kinds.map(([key, name, color]) => ({
    name,
    type: 'bar',
    stack: 'alarms',
    barMaxWidth: 14,
    itemStyle: { color },
    data: historyDays.value.map(r => r.alarms?.[key] || 0)
  }))
  opt.legend = { data: kinds.map(x => x[1]), textStyle: { color: t.text }, top: 0, right: 8, itemWidth: 14 }
  return opt
})

const recoveryOption = computed(() => {
  const t = chartTheme.value
  const rows = station.workOrders
  return {
    grid: { left: 48, right: 16, top: 30, bottom: 28 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: t.tooltipBg,
      borderColor: t.axis,
      textStyle: { color: t.text, fontSize: 12 },
      valueFormatter: v => `${v} kWh/日`
    },
    xAxis: {
      type: 'category',
      data: rows.map(w => w.code + (w.status === '已关闭' ? '' : '（待验收）')),
      axisLabel: { color: t.text, fontSize: 11, interval: 0, rotate: rows.length > 6 ? 30 : 0 },
      axisLine: { lineStyle: { color: t.axis } },
      axisTick: { show: false }
    },
    yAxis: {
      type: 'value',
      name: 'kWh/日',
      nameTextStyle: { color: t.text },
      axisLabel: { color: t.text, fontSize: 11 },
      splitLine: { lineStyle: { color: t.line } }
    },
    series: [
      {
        name: '恢复电量',
        type: 'bar',
        barMaxWidth: 36,
        itemStyle: { color: t.series[0], borderRadius: [4, 4, 0, 0] },
        data: rows.map(w => (w.status === '已关闭' ? (w.creditedKwh ?? w.lossKwhPerDay) || 0 : 0))
      }
    ]
  }
})
</script>

<style lang="scss" scoped>
.pv-report-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.pv-report-chart {
  margin-bottom: var(--space-3);
}

.history-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);

  .pv-note {
    margin: 0 0 var(--space-1);
    font-weight: 600;
    color: var(--text-regular);
  }
}

.history-table {
  :deep(.el-table__row) {
    height: 30px;
  }
}

@media screen and (max-width: 900px) {
  .history-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.pv-cell-ellipsis {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}

.pv-progress-text {
  margin: 0 0 var(--space-2);
  font-size: var(--pv-size);
  color: var(--text-regular);
}

.pv-section-title {
  margin: var(--space-4) 0 var(--space-2);
  font-size: var(--pv-size);
  font-weight: 600;
  color: var(--text-primary);
}

.pv-report-timeline {
  margin-top: var(--space-3);
}
</style>
