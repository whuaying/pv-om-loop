<template>
  <div class="app-container pv-page">
    <FlightStrip />
    <pv-page-header more-permission="sim:trigger" more-label="模拟样本" title="AI 缺陷诊断与组件定位" description="按可用证据初筛 · 模拟巡检与外部判读">
      <template #more>
        <el-button v-hasPermi="['sim:trigger']" type="warning" plain @click="station.trigger('fuse')">注入断路样本</el-button>
        <el-dropdown v-hasPermi="['sim:trigger']" @command="profile => station.trigger('dust', profile)">
          <el-button>注入脏污仿真 ▾</el-button>
          <template #dropdown><el-dropdown-menu>
            <el-dropdown-item v-for="(label,key) in { sand:'沙尘沉积', local:'局部积灰', bird:'鸟粪', mud:'泥斑', shade:'局部遮阴', mixed:'积灰与断路复合' }" :key="key" :command="key">{{ label }}</el-dropdown-item>
          </el-dropdown-menu></template>
        </el-dropdown>
      </template>
    </pv-page-header>

    <TokenDancePanel />
    <FusionPanel />
    <div v-if="d" class="pv-grid">
      <pv-panel-card class="pv-col-8" :title="d.type" :tag="d.location">
        <!-- 影像证据（模拟） -->
        <div class="pv-note" v-if="d.fusion">归档时采用 · {{d.fusion.rows.filter(r=>d.fusion.used.includes(r.id)).map(r=>r.name).join('、')}} · {{d.fusion.ts}}</div>
        <div class="pv-evidence" v-if="has('visible') || has('thermal')">
          <div class="pv-evidence-box" v-if="has('visible')">
            <div class="pv-evidence-cap">可见光影像（模拟）</div>
            <div class="pv-visual pv-visual-visible">
              <div v-if="d.thermalKind === 'dust'" class="pv-dust" />
              <div class="pv-scan" />
            </div>
          </div>
          <div class="pv-evidence-box" v-if="has('thermal')">
            <div class="pv-evidence-cap">红外热成像（模拟）</div>
            <div class="pv-visual pv-visual-thermal">
              <div :class="d.thermalKind === 'fuse' ? 'pv-hotspot' : 'pv-dust'" />
              <div class="pv-scan" />
            </div>
          </div>
        </div>

        <div class="pv-grid ai-body">
          <div class="pv-col-6" v-if="d.ivCurve?.length">
            <h4 class="ai-sub-title">IV 曲线形态对比 <span class="pv-note iv-hint">模拟样本 · 归档 {{ d.fusion?.ts || d.ts }}</span></h4>
            <pv-e-chart :option="ivOption" :height="250" />
            <p class="pv-note iv-source-note">曲线来源：{{ curveSource }}。仅供形态演示，不等同于现场组件电气参数或厂家 IV 测试结论。</p>
          </div>
          <div :class="d.ivCurve?.length?'pv-col-6':'pv-col-12'">
            <h4 class="ai-sub-title">已归档结论</h4>
            <div class="ai-score">
              <div class="ai-score-text">
                <b>{{ d.type }}</b>
                <div class="pv-note">{{ d.summary }}</div>
              </div>
            </div>
            <div class="pv-kv ai-kv">
              <div class="pv-kv-key">定位</div><div>{{ d.location }}</div>
              <template v-if="d.deviceCode">
                <div class="pv-kv-key">设备编码</div><div class="pv-mono">{{ d.deviceCode }}</div>
              </template>
              <div class="pv-kv-key">日损失</div><div class="pv-text-warning">{{d.zone?'按周期待核验':'约 '+d.lossKwhPerDay+' kWh/日'}}</div>
              <div class="pv-kv-key">建议</div><div>{{ d.recommendation }}</div>
            </div>
            <el-button
              v-if="userStore.can('defect:confirm') && d.status!=='已分区' && !d.workOrderId"
              type="success"
              class="ai-confirm"
              :disabled="d.status === '已转工单' || d.status === '已关闭'"
              @click="station.confirmDefect(d.id)"
            >
              确认并生成工单
            </el-button>
            <pv-status-tag v-else-if="d.workOrderId" :status="d.status" />
          </div>
        </div>
      </pv-panel-card>

      <pv-panel-card class="pv-col-4" title="缺陷队列" flush>
        <div
          v-for="x in station.defects"
          :key="x.id"
          class="ai-defect"
          :class="{ 'is-selected': x.id === d.id }"
          tabindex="0"
          role="button"
          @click="station.selectDefect(x.id)"
          @keydown.enter="station.selectDefect(x.id)"
        >
          <div class="ai-defect-title">
            <span>{{ x.type }}</span>
            <pv-status-tag :status="x.status" />
          </div>
          <div class="pv-note">{{ x.location }}<br />{{ x.ts }}{{ x.fusion ? ' · '+x.fusion.direct+' 路直接证据' : '' }}</div>
        </div>
      </pv-panel-card>
    </div>

    <pv-panel-card v-else>
      <app-empty-state text="暂无归档缺陷。可在上方试算，或执行巡检复核。" />
    </pv-panel-card>
  </div>
</template>

<script setup name="Ai">
import FlightStrip from '@/components/FlightStrip.vue'
import FusionPanel from '@/components/FusionPanel.vue'
import TokenDancePanel from '@/components/TokenDancePanel.vue'
import useStationStore from '@/store/modules/station'
import useUserStore from '@/store/modules/user'
import { useChartTheme } from '@/utils/chartTheme'

const station = useStationStore()
const userStore = useUserStore()
const chartTheme = useChartTheme()

// 当前诊断的缺陷：选中的 → 队列首条
const d = computed(() => station.defect(station.selectedDefect) || station.defects[0])

const has = key => d.value?.fusion?.used.includes(key) ?? !d.value?.zone
const curveSource = computed(() => {
  const rows=d.value?.fusion?.rows || []
  const used=d.value?.fusion?.used || []
  const labels=rows.filter(r=>used.includes(r.id) && (r.id==='iv' || /IV/i.test(r.name))).map(r=>r.name)
  return labels.length ? labels.join('、') : '缺少 IV 来源标识'
})
const ivOption = computed(() => {
  const t = chartTheme.value
  const curve = d.value?.ivCurve || []
  const reference = d.value?.referenceCurve || []
  const kind = d.value?.thermalKind
  const seriesColor = kind === 'fuse' ? (t.series[4] || '#dc2626') : kind === 'dust' ? (t.series[2] || '#f59e0b') : '#facc15'
  const seriesName = kind === 'fuse' ? '实测 · 疑似断路' : kind === 'dust' ? '实测 · 疑似积灰' : '实测曲线'
  const peak = curve.reduce((best, point) => point[1] > (best?.[1] ?? -Infinity) ? point : best, null)
  const knee = peak ? curve.find(point => point[0] > peak[0] && peak[1] - point[1] >= Math.max(0.8, peak[1] * 0.2)) : null
  return {
    grid: { left: 46, right: 18, top: 36, bottom: 38 },
    legend: {
      top: 0,
      right: 0,
      textStyle: { color: t.text, fontSize: 12 },
      data: reference.length ? [seriesName, '健康参考'] : [seriesName]
    },
    tooltip: {
      trigger: 'axis',
      backgroundColor: t.tooltipBg,
      borderColor: t.axis,
      textStyle: { color: t.text, fontSize: 12 },
      formatter: params => params.map(p => `${p.seriesName}：${p.value[1]} A（${p.value[0]} V）`).join('<br/>')
    },
    xAxis: {
      type: 'value',
      name: '电压 V',
      min: 0,
      max: 720,
      axisLabel: { color: t.text, fontSize: 12 },
      axisLine: { lineStyle: { color: t.axis } },
      splitLine: { show: false }
    },
    yAxis: {
      type: 'value',
      name: '电流 A',
      min: 0,
      max: 9,
      axisLabel: { color: t.text, fontSize: 12 },
      axisLine: { show: false },
      splitLine: { lineStyle: { color: t.line } }
    },
    series: [
      ...(reference.length ? [{
        name: '健康参考',
        type: 'line',
        smooth: true,
        showSymbol: false,
        data: reference,
        lineStyle: { color: t.text, width: 1.5, type: 'dashed', opacity: 0.6 },
        itemStyle: { color: t.text },
        z: 1
      }] : []),
      {
        name: seriesName,
        type: 'line',
        smooth: true,
        showSymbol: false,
        data: curve,
        lineStyle: { color: seriesColor, width: 2.5 },
        itemStyle: { color: seriesColor },
        areaStyle: reference.length ? { color: seriesColor, opacity: 0.08 } : undefined,
        markPoint: {
          symbol: 'circle',
          symbolSize: 8,
          itemStyle: { color: seriesColor, borderColor: t.tooltipBg, borderWidth: 2 },
          label: { color: t.text, fontSize: 10, formatter: p => p.name },
          data: [
            ...(peak ? [{ name: '峰值采样', coord: peak, symbolOffset: [0, -10] }] : []),
            ...(knee ? [{ name: '明显下降点', coord: knee, symbolOffset: [0, 10] }] : [])
          ]
        },
        z: 2
      }
    ]
  }
})
</script>

<style lang="scss" scoped>
.ai-body {
  margin-top: var(--space-4);
}

.ai-sub-title {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin: 0 0 var(--space-2);
  font-size: var(--pv-size);
  font-weight: 600;
  color: var(--text-primary);
}

.iv-hint {
  font-size: var(--pv-small);
  font-weight: 400;
}

.ai-score {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-bottom: var(--space-3);

  b {
    display: block;
    margin-bottom: var(--space-1);
    font-size: var(--pv-size);
    color: var(--text-primary);
  }
}

.ai-score-text {
  min-width: 0;
}

.ai-kv {
  margin-bottom: var(--space-4);
}

.ai-confirm {
  width: 100%;
}

/* 缺陷队列 */
.ai-defect {
  padding: var(--space-3) var(--space-5);
  cursor: pointer;
  transition: background-color 0.2s;

  + .ai-defect {
    border-top: 1px solid var(--border-lighter);
  }

  &:hover,
  &:focus-visible {
    background: var(--bg-hover);
    outline: none;
  }

  &.is-selected {
    background: var(--pv-accent-bg);
    box-shadow: inset 3px 0 0 var(--pv-accent);
  }
}

.ai-defect-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
  font-size: var(--pv-size);
  font-weight: 600;
  color: var(--text-primary);
}
</style>
