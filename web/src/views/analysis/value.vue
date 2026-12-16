<template>
  <div class="app-container pv-page pv-value">
    <pv-page-header title="降本增效驾驶舱" description="六方阵演示站 · 可编辑假设 · 未经企业验证">
      <template #actions>
        <el-button @click="router.push('/analysis/cleaning')">清洗决策 →</el-button>
      </template>
    </pv-page-header>

    <!-- 可编辑投入假设 -->
    <pv-panel-card title="同覆盖、同检出水平假设下的投入">
      <el-form label-position="top" class="pv-params" @submit.prevent>
        <el-form-item v-for="(item, i) in params" :key="item[0]" :label="item[0]">
          <el-input-number
            :model-value="item[1]"
            :min="0"
            :max="valueMax(item[0])"
            :step="stepOf(item[0])"
            :precision="valueStep(item[0]) === 1 ? 0 : 2"
            controls-position="right"
            style="width: 100%"
            @update:model-value="val => setParam(i, val)"
          />
        </el-form-item>
      </el-form>
      <div class="road-row value-weather-row">
        <span class="road-label">采用真实气象</span>
        <el-switch v-model="useWeather" aria-label="采用真实气象" />
      </div>
      <p class="pv-note">{{ weatherNote }}</p>
      <p class="pv-note">仅当前会话有效。人时和里程手工输入。请避免架次和分钟费用重复计费，未计清洗收益。</p>
    </pv-panel-card>

    <!-- 气象影响（开启真实气象后显示） -->
    <pv-panel-card v-if="useWeather" title="气象影响" tag="未来 5 天预报口径">
      <p class="pv-note">{{ weatherBadge }}</p>
      <p v-if="roundsCap != null" class="pv-note">
        每轮需可飞 {{ perRoundHours.toFixed(1) }} h，预报可支撑年轮数上限约 {{ roundsCap }} 轮；
        {{ roundsCap < roundValue ? `已按较小值 ${roundsCap} 轮计` : '未成为约束，按设定轮数计' }}。
      </p>
      <p v-if="wxSummary?.rainDays" class="pv-note">
        未来 {{ wxSummary.rainDays }} 天有有效降雨（合计 {{ wxSummary.rainMmTotal }} mm），
        降雨可自然去灰，可结合
        <el-button link type="primary" @click="router.push('/analysis/cleaning')">积灰清洗决策</el-button>
        评估等雨延后清洗。
      </p>
      <p class="pv-note">夜间与低辐照不作放飞限制；口径与气象监测页一致。</p>
    </pv-panel-card>

    <div class="pv-stack value-result">
      <div class="stat-grid">
        <pv-kpi-card label="人工每轮" :value="num(r.base)" unit="元" sub="模拟测算" />
        <pv-kpi-card label="协同每轮" :value="num(r.cost)" unit="元" sub="模拟测算" />
        <pv-kpi-card label="年现金净节省" :value="num(r.annual)" unit="元" sub="模拟测算" />
        <pv-kpi-card label="静态回收期" :value="r.payback == null ? '—' : num(r.payback)" unit="年" sub="模拟测算" />
      </div>

      <!-- 情景对比 -->
      <pv-panel-card flush>
        <el-table :data="r.rows">
          <el-table-column prop="label" label="协同成本情景" min-width="120" />
          <el-table-column label="协同元每轮" min-width="100">
            <template #default="{ row }">{{ num(row.cost) }}</template>
          </el-table-column>
          <el-table-column label="单轮节省 · 元" min-width="110">
            <template #default="{ row }">{{ num(r.base - row.cost) }}</template>
          </el-table-column>
          <el-table-column label="年净节省 · 元" min-width="110">
            <template #default="{ row }">{{ num(row.saving) }}</template>
          </el-table-column>
          <el-table-column label="回收期" min-width="90">
            <template #default="{ row }">{{ row.payback == null ? '—' : num(row.payback) + ' 年' }}</template>
          </el-table-column>
        </el-table>
        <p class="pv-note table-note">年净节省 = 单轮差额 × 年轮数 − 新增年运维。仅用于等覆盖假设下的预算对比，未验证实际年容量。年净节省非正或无投资时不列回收期。</p>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Value">
import { VALUE_PARAMS, valueMax, valueStep, computeValue } from '@/utils/valueLab'
import { num } from '@/utils/format'
import { getWeatherSeries } from '@/api/weather'
import { planningSummary, planningBadge } from '@/utils/weather'

const router = useRouter()

// [[名称, 数值], ...]，与 VALUE_PARAMS 同序；仅当前会话有效
const params = ref(VALUE_PARAMS.map(x => [...x]))

/* ---------- 真实气象（可选，默认关闭） ---------- */
const useWeather = ref(false)
const weatherSeries = ref(null)
const wxSummary = computed(() => planningSummary(weatherSeries.value))
const weatherBadge = computed(() => planningBadge(wxSummary.value))

const paramValue = name => params.value.find(([k]) => k === name)?.[1] ?? 0
// 每轮需要无人机可飞小时 = 架次 × 飞行分钟 / 60
const perRoundHours = computed(() => (paramValue('架次') * paramValue('飞行分钟')) / 60)
// 预报可支撑年轮数上限 = 日均可飞小时 × 365 ÷ 每轮可飞小时
const roundsCap = computed(() => {
  if (!useWeather.value || wxSummary.value?.avgFlyable == null || perRoundHours.value <= 0) return null
  return Math.floor((wxSummary.value.avgFlyable * 365) / perRoundHours.value)
})
const roundValue = computed(() => paramValue('年轮数'))
const weatherNote = computed(() => (useWeather.value ? '真实气象已启用：年轮数按预报可支撑上限封顶。' : '真实气象未启用，全部按手填假设测算。'))

const r = computed(() => {
  if (roundsCap.value != null && roundsCap.value < roundValue.value) {
    return computeValue(params.value.map(([k, v]) => [k, k === '年轮数' ? roundsCap.value : v]))
  }
  return computeValue(params.value)
})

async function loadWeather() {
  try {
    const res = await getWeatherSeries()
    weatherSeries.value = res.data
  } catch {
    weatherSeries.value = null
  }
}

function setParam(i, val) {
  params.value[i][1] = val
}

watch(useWeather, on => {
  if (on) loadWeather()
})
onMounted(() => loadWeather())

// valueStep 的 'any' 表示不限制步进；el-input-number 需要数值步长
function stepOf(name) {
  return valueStep(name) === 1 ? 1 : 0.01
}
</script>

<style lang="scss" scoped>
.value-weather-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-top: var(--space-3);

  .road-label {
    font-size: var(--pv-size);
    color: var(--text-regular);
  }
}

.value-result {
  margin-top: var(--space-4);
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
}

.table-note {
  margin-top: var(--space-3);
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
