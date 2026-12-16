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

    <pv-panel-card title="分区清洗 · 周期收益核验" v-if="station.workOrders.some(o=>o.zone)">
      <el-table :data="station.workOrders.filter(o=>o.zone)">
        <el-table-column label="范围" min-width="150"><template #default="{row}">{{row.zone}} · {{row.status}}<br>{{row.code}}</template></el-table-column>
        <el-table-column label="周期预测" min-width="145"><template #default="{row}">{{row.estimate.days}} 天 · {{fmt(row.estimate.kwh)}} kWh<br>净收益 {{fmt(row.estimate.net)}} 元</template></el-table-column>
        <el-table-column label="执行记录" min-width="180"><template #default="{row}"><span v-if="row.actual">{{row.actual.personHours}} 人时 · {{row.actual.km}} km<br>{{row.actual.water}} m³ · {{row.actual.cost}} 元</span><span v-else>待登记</span></template></el-table-column>
        <el-table-column label="人工核验（含负值）" min-width="180"><template #default="{row}"><span v-if="row.settlement">{{row.settlement.delta}} kWh · {{row.settlement.net}} 元<br>{{row.settlement.source}}</span><span v-else>待核验</span><field-record :order="row"/></template></el-table-column>
      </el-table>
      <p class="pv-note">工单关闭不自动确认电量。分区核验使用人工录入的同期对照，独立于下方演示日估算。</p>
    </pv-panel-card>
    <pv-panel-card title="历次巡检变化分析" v-if="historyRows.length">
      <div class="pv-toolbar"><el-select v-model="olderId" placeholder="基准巡检"><el-option v-for="x in historyRows" :key="x.id" :label="x.ts+' · '+x.id" :value="x.id"/></el-select><el-select v-model="newerId" placeholder="本次巡检"><el-option v-for="x in historyRows" :key="x.id" :label="x.ts+' · '+x.id" :value="x.id"/></el-select></div>
      <el-table :data="changeRows"><el-table-column prop="asset" label="对象"/><el-table-column prop="previous" label="上期判读"/><el-table-column prop="current" label="本期判读"/><el-table-column prop="change" label="变化"/><el-table-column prop="evidence" label="覆盖证据" min-width="160"/></el-table>
      <p class="pv-note">本功能按稳定资产/方阵与告警类型关联。新一期没有记录只标“缺少本期证据”，不会自动推断为已修复；需补拍或人工复核。</p>
    </pv-panel-card>
    <!-- 核心指标 -->
    <div class="pv-grid pv-kpi-grid">
      <pv-kpi-card label="巡检周期" :value="cycleText" unit="天" />
      <pv-kpi-card label="缺陷定位" :value="k.avgLocateMin == null ? '暂无' : k.avgLocateMin" :unit="k.avgLocateMin == null ? '' : '分钟'" />
      <pv-kpi-card label="工单闭环率" :value="k.closedOrderRate == null ? '暂无' : k.closedOrderRate" :unit="k.closedOrderRate == null ? '' : '%'" />
      <pv-kpi-card label="预计日恢复电量" :value="fmt(k.recoveredKwh)" unit="kWh" tone="success" />
    </div>

    <div class="pv-grid">
      <!-- 本次模拟结果 -->
      <pv-panel-card class="pv-col-8" title="本次模拟结果 · 周期为规划目标" flush>
        <pv-e-chart v-if="station.workOrders.some(o=>!o.zone)" :option="recoveryOption" :height="220" class="pv-report-chart" />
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
            <template #default="{ row }">{{ row.zone ? '见周期核验' : row.status === '已关闭' ? (row.creditedKwh ?? row.lossKwhPerDay) + ' kWh/日' : '待验收' }}</template>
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
import FieldRecord from '@/components/FieldRecord.vue'
import useStationStore from '@/store/modules/station'
import { fmt } from '@/utils/format'
import { useChartTheme } from '@/utils/chartTheme'

const station = useStationStore()
const historyRows = computed(()=>[...(station.data?.inspectionHistory||station.defects.map(d=>({id:d.id,ts:d.ts,arrayId:d.arrayId,stringId:d.stringId,kind:d.thermalKind,status:d.status,summary:d.summary})))].sort((a,b)=>String(a.ts).localeCompare(String(b.ts))))
const olderId=ref(''),newerId=ref('')
watch(historyRows,rows=>{if(rows.length>1){olderId.value ||= rows[0].id;newerId.value ||= rows[rows.length-1].id}}, {immediate:true})
const changeRows=computed(()=>{
  const a=historyRows.value.find(x=>x.id===olderId.value),b=historyRows.value.find(x=>x.id===newerId.value)
  if(!a&&!b)return []
  const key=x=>`${x.arrayId||'未知'}|${x.stringId||''}|${x.kind||''}`
  const prev=new Map((a?[a]:[]).map(x=>[key(x),x])),curr=new Map((b?[b]:[]).map(x=>[key(x),x]))
  return [...new Set([...prev.keys(),...curr.keys()])].map(id=>{
    const x=prev.get(id),y=curr.get(id)
    return {asset:id.split('|').slice(0,2).join(' / '),previous:x?.status||x?.summary||'无记录',current:y?.status||y?.summary||'无记录',
      change:!x?'新增':!y?'缺少本期证据':x.status==='已关闭'&&y.status!=='已关闭'?'复发':x.status!==y.status?'状态变化':'持续',evidence:y?.fusion?.independentDirect?`${y.fusion.independentDirect} 份独立凭据`:'待核证'}
  })
})
const k = computed(() => station.kpi)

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
const recoveryOption = computed(() => {
  const t = chartTheme.value
  const rows = station.workOrders.filter(o=>!o.zone)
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
