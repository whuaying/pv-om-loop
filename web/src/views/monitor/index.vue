<template>
  <div class="app-container pv-page pv-monitor">
    <FlightStrip />
    <pv-page-header more-permission="sim:trigger" :title="`组串级发电监测 · ${arrayId}`" :description="`${target?.deviceCode || ''} · ${assetBook?.notice || ''}`">
      <template #actions>
        <el-select v-model="arrayId" aria-label="选择方阵" class="pv-filter-select">
          <el-option v-for="a in station.arrays" :key="a.id" :label="a.id" :value="a.id" />
        </el-select>
        <el-button v-hasPermi="['mission:create']" type="primary" @click="station.createMission('inspect', arrayId)"><PvGlyph name="pv-drone" />　派无人机复核</el-button>
      </template>
      <template #more>
        <el-button v-hasPermi="['sim:trigger']" @click="injectFuse">注入 {{ assetBook?.target || '组串' }} 故障</el-button>
      </template>
    </pv-page-header>

    <app-empty-state v-if="!target" text="当前方阵暂无数据" />

    <template v-else>
      <!-- 关键指标 -->
      <section class="pv-kpi-grid">
        <pv-kpi-card label="同类电流中位数" :value="group.length > 1 ? fmt(med, 2) : '—'" unit="A" :sub="`${target.inverter} · ${target.mppt} · ${group.length} 路`" />
        <pv-kpi-card label="电流离散率" :value="group.length > 1 ? fmt(cvValue, 1) : '—'" unit="%" :sub="cvText" :tone="cvValue > 10 ? 'danger' : 'success'" />
        <pv-kpi-card :label="`${target.code} 电流`" :value="fmt(target.current, 2)" unit="A" :sub="`电压 ${fmt(target.voltage, 0)} V`" :tone="target.status === 'fault' ? 'danger' : ''" />
        <pv-kpi-card :label="`${target.code} 温度`" :value="fmt(target.temperature, 1)" unit="℃" sub="异常时伴随热斑风险" :tone="target.status === 'fault' ? 'warning' : ''" />
        <pv-kpi-card label="估算日损失" :value="fmt(kpi.estimatedLossKwh)" unit="kWh" sub="场景预设 · 全站合计" tone="warning" />
        <pv-kpi-card label="模拟状态" :value="stateName" sub="规则引擎每3秒计算" :tone="stateTone" />
      </section>

      <!-- 断路判据证据 -->
      <div v-if="currentEvidence && currentEvidence.deviceCode === target.deviceCode" class="pv-proof" :class="{'sample-fault':target.status === 'fault'}">
        实时采样 · {{ currentEvidence.detail }}
      </div>

      <div class="pv-grid">
        <pv-panel-card class="pv-col-7" :title="`${strings.length} 路组串实时电流`" tag="单位 A">
          <pv-e-chart :option="barsOption" :height="256" />
        </pv-panel-card>
        <pv-panel-card class="pv-col-5" :title="`${target.code} 电流趋势`">
          <pv-e-chart v-if="target.id === assetBook?.target" :option="trendOption" :height="256" />
          <app-empty-state v-else text="该组串暂无历史采样" />
        </pv-panel-card>
      </div>

      <!-- 组串明细 -->
      <pv-panel-card class="pv-stack-top" title="组串明细" flush>
        <el-table :data="strings" :row-class-name="rowClass">
          <el-table-column label="组串" min-width="160">
            <template #default="{ row }">
              <b>{{ row.code }}</b>
              <div class="pv-cell-sub">{{ row.id }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="mppt" label="MPPT" width="110" />
          <el-table-column label="电流(A)" width="110" align="right">
            <template #default="{ row }">{{ fmt(row.current, 2) }}</template>
          </el-table-column>
          <el-table-column label="电压(V)" width="110" align="right">
            <template #default="{ row }">{{ fmt(row.voltage, 1) }}</template>
          </el-table-column>
          <el-table-column label="功率(kW)" width="120" align="right">
            <template #default="{ row }">{{ fmt(row.power, 2) }}</template>
          </el-table-column>
          <el-table-column label="温度(℃)" width="110" align="right">
            <template #default="{ row }">{{ fmt(row.temperature, 1) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="96">
            <template #default="{ row }"><pv-status-tag :status="statusName(row)" /></template>
          </el-table-column>
        </el-table>
      </pv-panel-card>
    </template>
  </div>
</template>

<script setup name="Monitor">
import FlightStrip from '@/components/FlightStrip.vue'
import useStationStore from '@/store/modules/station'
import { fmt, median, cv } from '@/utils/format'
import { useChartTheme, STATUS_COLORS } from '@/utils/chartTheme'

const station = useStationStore()
const chartTheme = useChartTheme()

const assetBook = computed(() => station.assetBook)
const kpi = computed(() => station.kpi)
const currentEvidence = computed(() => station.currentEvidence)

// 当前方阵：总览点进来的方阵 → 台账目标方阵 → 首个方阵
const arrayId = computed({
  get: () => station.zone || station.target?.arrayId || station.arrays[0]?.id || '',
  set: id => station.openZone(id)
})
const strings = computed(() => station.stringsOf(arrayId.value))
// 监测对象：故障组串 → 台账目标组串 → 首路
const target = computed(() =>
  strings.value.find(s => s.status === 'fault') ||
  strings.value.find(s => s.id === station.assetBook?.target) ||
  strings.value[0]
)
// 同一逆变器、同一 MPPT 的组串互为对照
const group = computed(() => (target.value ? strings.value.filter(s => s.inverter === target.value.inverter && s.mppt === target.value.mppt) : []))
const med = computed(() => median(group.value.map(s => s.current)))
const cvValue = computed(() => cv(group.value))

const cvText = computed(() => {
  if (group.value.length < 2) return '无同组对照'
  if (cvValue.value > 20) return '超过20%，需排查'
  if (cvValue.value > 10) return '处于关注区间'
  return '一致性正常'
})
const stateName = computed(() => (target.value?.status === 'fault' ? '异常' : target.value?.status === 'warning' ? '预警' : '正常'))
const stateTone = computed(() => ({ fault: 'danger', warning: 'warning', normal: 'success' }[target.value?.status] || 'info'))

function statusName(s) {
  return s.status === 'fault' ? '异常' : s.status === 'warning' ? '预警' : '正常'
}

function rowClass({ row }) {
  return row.status === 'fault' ? 'is-fault' : row.status === 'warning' ? 'is-warning' : ''
}

/** 注入台账目标组串的断路故障，并把监测切到目标方阵 */
function injectFuse() {
  station.zone = station.target?.arrayId || arrayId.value
  station.trigger('fuse')
}

const barColor = s => (s.status === 'fault' ? STATUS_COLORS.danger[0] : s.status === 'warning' ? STATUS_COLORS.warning[0] : chartTheme.value.series[0])

const barsOption = computed(() => {
  const t = chartTheme.value
  const rows = strings.value
  return {
    grid: { left: 48, right: 16, top: 34, bottom: 32 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: t.tooltipBg,
      borderColor: t.axis,
      textStyle: { color: t.text, fontSize: 12 },
      formatter: params => {
        const s = rows[params[0].dataIndex]
        return `${s.id}<br/>电流 ${fmt(s.current, 2)} A · ${statusName(s)}`
      }
    },
    xAxis: {
      type: 'category',
      data: rows.map(s => s.code),
      axisLabel: { color: t.text, fontSize: 12, rotate: rows.length > 14 ? 45 : 0 },
      axisLine: { lineStyle: { color: t.axis } },
      axisTick: { show: false }
    },
    yAxis: {
      type: 'value',
      name: '电流 A',
      nameTextStyle: { color: t.text },
      max: v => Math.max(10, Math.ceil(v.max + 1)),
      axisLabel: { color: t.text, fontSize: 12 },
      splitLine: { lineStyle: { color: t.line, type: 'dashed' } }
    },
    series: [
      {
        name: '组串电流',
        type: 'bar',
        barMaxWidth: 28,
        data: rows.map(s => ({ value: s.current, label:{ show:s.status==='fault', position:'top', color:barColor(s), fontWeight:600, formatter: () => fmt(s.current,2) }, itemStyle: { color: barColor(s), borderRadius: [4, 4, 0, 0] } }))
      }
    ]
  }
})

const trendOption = computed(() => {
  const t = chartTheme.value
  const history = station.history.slice(-60)
  const color = target.value?.status === 'fault' ? STATUS_COLORS.danger[0] : t.series[0]
  return {
    grid: { left: 48, right: 20, top: 34, bottom: 32 },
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
      axisLabel: { color: t.text, hideOverlap: true, fontSize: 12 },
      axisLine: { lineStyle: { color: t.axis } },
      axisTick: { show: false }
    },
    yAxis: {
      type: 'value',
      name: '电流 A',
      nameTextStyle: { color: t.text },
      max: v => Math.max(10, Math.ceil(v.max + 1)),
      axisLabel: { color: t.text, fontSize: 12 },
      splitLine: { lineStyle: { color: t.line, type: 'dashed' } }
    },
    series: [
      {
        name: target.value?.id || '目标组串',
        type: 'line',
        smooth: false,
        showSymbol: false,
        data: history.map(h => h.current),
        lineStyle: { color, width: 2.5 },
        itemStyle: { color },
        areaStyle: { color: color + '22' }
      }
    ]
  }
})
</script>

<style lang="scss" scoped>
.pv-filter-select {
  width: 132px;
}

.pv-stack-top {
  margin-top: var(--space-4);
}

.pv-cell-sub {
  font-size: var(--pv-small);
  color: var(--text-secondary);
}

/* 异常 / 预警行底色 */
:deep(.el-table .is-fault td.el-table__cell) {
  background: var(--pv-danger-bg);
}

:deep(.el-table .is-warning td.el-table__cell) {
  background: var(--pv-warn-bg);
}

.sample-fault.pv-proof { background:var(--pv-danger-bg); border-color:color-mix(in srgb,var(--pv-danger) 16%,transparent) }
.pv-monitor .pv-kpi-grid { grid-template-columns:repeat(6,minmax(0,1fr)) }
.pv-monitor .pv-kpi-grid :deep(.pv-kpi) { padding:13px 14px }
@media(max-width:1300px) { .pv-monitor .pv-kpi-grid { grid-template-columns:repeat(3,minmax(0,1fr)) } }
@media(max-width:660px) { .pv-monitor .pv-kpi-grid { grid-template-columns:repeat(2,minmax(0,1fr)) } }
</style>
