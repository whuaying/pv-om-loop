<template>
  <div class="app-container pv-page pv-lab">
    <pv-page-header title="巡检调度与经济性" :description="`工程总装机 ${station.station.project?.totalCapacityMw || '—'} MW；本页成本与资源结果基于 ${station.kpi.capacityMw} MW 光伏演示模型和可修改假设，不代表工程报价。道路状态同步至本机 GIS 和移动导航。`">
      <template #actions>
        <el-button @click="resetAssumptions">恢复假设</el-button>
      </template>
    </pv-page-header>

    <div class="pv-grid">
      <!-- 参数沙盘 -->
      <pv-panel-card class="pv-col-3" title="场站与资源">
        <el-collapse v-model="openGroups" class="lab-groups">
          <el-collapse-item v-for="g in LAB_GROUPS" :key="g[0]" :name="g[0]" :title="g[0]">
            <el-form label-position="top" class="pv-params" @submit.prevent>
              <el-form-item v-for="k in g[1]" :key="k" :label="LAB_FIELDS[k][0]">
                <el-input-number
                  :model-value="p[k]"
                  :min="LAB_FIELDS[k][2]"
                  :max="LAB_FIELDS[k][3]"
                  :precision="k === 'window' ? 1 : 0"
                  :disabled="useWeather && k === 'window'"
                  controls-position="right"
                  style="width: 100%"
                  @update:model-value="val => values[k] = val"
                />
              </el-form-item>
            </el-form>
          </el-collapse-item>
        </el-collapse>
        <div class="road-row">
          <span class="road-label">道路通行</span>
          <el-select v-model="station.road" aria-label="道路通行">
            <el-option v-for="(name, i) in LAB_ROADS" :key="i" :label="name" :value="i" />
          </el-select>
        </div>
        <div class="road-row">
          <span class="road-label">采用真实气象</span>
          <el-switch v-model="useWeather" aria-label="采用真实气象" />
        </div>
        <p class="pv-note road-note">{{ weatherNote }}</p>
        <p class="pv-note road-note">软基区车辆停在硬化路口。飞行保留 20% 续航，周转 12 分钟，按最早空闲机巢分配。模拟任务不会下发给设备。</p>
      </pv-panel-card>

      <!-- 测算结果 -->
      <pv-panel-card v-if="!station.data" class="pv-col-9">
        <app-empty-state text="正在加载全站状态" />
      </pv-panel-card>
      <div v-else class="pv-col-9 pv-stack">
        <div class="stat-grid">
          <pv-kpi-card label="最低完整轮成本" :value="bestCost" unit="元" :sub="summary.best?.name || '覆盖未达标'" />
          <pv-kpi-card label="混合方案节省" :value="summary.saving == null ? '—' : summary.saving.toFixed(1)" unit="%" sub="对比全人工 · 含折旧" />
          <pv-kpi-card label="静态回收期" :value="summary.payback == null ? '—' : summary.payback.toFixed(2)" unit="年" :sub="summary.paybackNote" />
          <pv-kpi-card label="混合方案周期" :value="plan.missed.length ? '未完成' : plan.days" unit="天" :sub="plan.days * p.rounds > 365 ? '年计划超出可用天数' : '按有效窗口排程'" />
        </div>

        <!-- 方案对照 -->
        <pv-panel-card :title="`方案对照 · 同一批 ${p.n} 个方阵`">
          <div class="pv-costs pv-bars">
            <div v-for="x in rows" :key="x.name" class="pv-cost">
              <span>{{ x.name }}</span>
              <div class="pv-cost-track">
                <i class="pv-cost-fill" :style="{ width: (x.cost / peak * 100) + '%' }" />
              </div>
              <b>{{ amount(x.cost) }} 元{{ x.missed.length ? ' · 未完成' : '' }}</b>
            </div>
          </div>
          <el-table :data="compareRows">
            <el-table-column prop="name" label="方式" min-width="110" />
            <el-table-column prop="capital" label="首投 元" min-width="90" />
            <el-table-column prop="cost" label="每轮 元" min-width="90" />
            <el-table-column prop="perMw" label="元每 MW" min-width="90" />
            <el-table-column prop="hours" label="工时" min-width="70" />
            <el-table-column prop="sorties" label="架次" min-width="60" />
            <el-table-column prop="flightMinutes" label="飞行分钟" min-width="80" />
            <el-table-column prop="doneRate" label="完成率" min-width="80" />
            <el-table-column prop="days" label="周期" min-width="80" />
          </el-table>
          <p class="pv-note table-note">每轮费用包含人工、里程、架次、飞行分钟、折旧和维护。回收期按未扣折旧的年度净节省估算。假设各方案满足相同质量要求，未验证识别率。计划轮数超过年容量时需下调。</p>
        </pv-panel-card>

        <!-- 混合调度 -->
        <pv-panel-card :title="`混合调度 · 优先复核 ${urgentCount} 区 · 未覆盖 ${plan.missed.length} 区`">
          <p class="pv-note">{{ routeLine }}</p>
          <div class="pv-chips">
            <span v-for="t in plan.tasks.slice(0, 100)" :key="t.id" :class="{ 'is-urgent': t.abnormal }" :title="`方阵 ${t.id} · ${t.dock}`">{{ t.id }}</span>
          </div>
          <p class="pv-note chips-note">按模拟风险由高到低排列，橙色为重点复核，最多显示前 100 区。{{ missedText }}</p>
          <div v-for="t in plan.tasks.slice(0, 6)" :key="'line-' + t.id" class="pv-task-line">
            <b>方阵 {{ t.id }}</b>
            <span>{{ t.dock }}</span>
            <span>{{ t.terrain }}</span>
            <strong class="pv-text-info">{{ t.minutes }} 分钟</strong>
          </div>
          <el-button class="export-btn" @click="exportLab">导出全部排程与假设</el-button>
        </pv-panel-card>
      </div>
    </div>
  </div>
</template>

<script setup name="Lab">
import useStationStore from '@/store/modules/station'
import { LAB_FIELDS, LAB_GROUPS, LAB_ROADS, labParams, labRoute, calculateLab, summarizeLab } from '@/utils/lab'
import { downloadJson } from '@/utils/download'
import { getWeatherSeries } from '@/api/weather'
import { planningSummary, planningBadge } from '@/utils/weather'

const station = useStationStore()

// 未填写的参数取默认值（装机默认取站点容量）；道路通行状态跨页共享（GIS / 移动导航）
const values = reactive({})
const openGroups = ref(['场站与人员', '飞行与地形'])

/* ---------- 真实气象（可选，默认关闭，不影响既有假设口径） ---------- */
const useWeather = ref(false)
const weatherSeries = ref(null)
const wxSummary = computed(() => planningSummary(weatherSeries.value))
const weatherNote = computed(() => {
  if (!useWeather.value) return '真实气象未启用，按手填“日可飞小时”测算。'
  const badge = planningBadge(wxSummary.value)
  return wxSummary.value?.avgFlyable == null
    ? badge
    : `${badge}。“日可飞小时”已按预报推导为 ${p.value.window} h。`
})

async function loadWeather() {
  try {
    const res = await getWeatherSeries()
    weatherSeries.value = res.data
  } catch {
    weatherSeries.value = null
  }
}

function onWeatherToggle(on) {
  if (on) loadWeather()
}

const p = computed(() => {
  const base = labParams(values, station.kpi.capacityMw)
  if (useWeather.value && wxSummary.value?.avgFlyable != null) {
    // 用预报推导的日均可飞小时替代手填值，限幅在参数允许范围内
    const w = Math.max(0, Math.min(LAB_FIELDS.window[3], Math.round(wxSummary.value.avgFlyable * 10) / 10))
    return { ...base, window: w }
  }
  return base
})
const rows = computed(() => calculateLab(p.value, station.road, station.scenario))
const summary = computed(() => summarizeLab(rows.value, p.value))
const plan = computed(() => rows.value[2])
const peak = computed(() => Math.max(1, ...rows.value.map(x => x.cost)))
const urgentCount = computed(() => plan.value.tasks.filter(t => t.abnormal).length)

const amount = v => Math.round(v).toLocaleString('zh-CN')

const bestCost = computed(() => (summary.value.best ? Math.round(summary.value.best.cost).toLocaleString('zh-CN') : '—'))

const routeLine = computed(() => {
  const r = labRoute(station.road)
  const dist = r.distanceM == null ? '—' : `${r.distanceM} m`
  const eta = r.etaMin == null ? '—' : `${r.etaMin} 分钟`
  return `${r.route}　/　${dist}　·　${eta}`
})

const missedText = computed(() => plan.value.missed.slice(0, 12).map(([i, c]) => `A${i} ${c}`).join(' / '))

const compareRows = computed(() => rows.value.map(x => ({
  name: x.name,
  capital: amount(x.capital),
  cost: amount(x.cost),
  perMw: x.done ? amount(x.cost / x.done / x.unit) : '—',
  hours: x.hours.toFixed(1),
  sorties: x.sorties,
  flightMinutes: x.flightMinutes,
  doneRate: (100 * x.done / p.value.n).toFixed(1) + '%',
  days: x.missed.length ? '未完成' : x.days + ' 天'
})))

function resetAssumptions() {
  Object.keys(values).forEach(k => delete values[k])
  station.road = 0
}

function exportLab() {
  downloadJson(
    {
      parameters: p.value,
      road: station.road,
      weather: useWeather.value ? wxSummary.value : null,
      plans: rows.value
    },
    '巡检调度模拟.json'
  )
}

onMounted(() => loadWeather())
</script>

<style lang="scss" scoped>
.lab-groups {
  .pv-params {
    margin-top: var(--space-2);
  }
}

.road-row {
  margin-top: var(--space-4);

  .road-label {
    display: block;
    margin-bottom: var(--space-1);
    font-size: var(--pv-small);
    color: var(--text-secondary);
  }
}

.road-note {
  margin-top: var(--space-3);
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
}

.table-note {
  margin-top: var(--space-3);
}

.chips-note {
  margin: var(--space-3) 0;
}

.pv-task-line {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  padding: var(--space-2) 0;
  font-size: var(--pv-size);
  color: var(--text-regular);

  + .pv-task-line {
    border-top: 1px solid var(--border-light);
  }

  &:first-of-type {
    border-top: 1px solid var(--border-light);
  }

  b {
    color: var(--text-primary);
    font-weight: 600;
  }

  span {
    color: var(--text-secondary);
    font-size: var(--pv-small);
  }
}

.export-btn {
  margin-top: var(--space-4);
}

@media screen and (max-width: 1400px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media screen and (max-width: 600px) {
  .stat-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
  }
}
</style>
