<template>
  <div class="app-container pv-page pv-value">
    <pv-page-header title="降本增效驾驶舱" description="六方阵模拟测算 · 参数及依据见下方">
      <template #actions>
        <el-button @click="router.push('/analysis/cleaning')">清洗决策 →</el-button>
      </template>
    </pv-page-header>

    <el-button v-if="station.comparisonPlan" @click="applyPlan">用本批次人工与无人机全检工作量填入预算</el-button>
    <plan-costs v-if="station.comparisonPlan" :plan="station.comparisonPlan" :rates="[2,5,7,9].map(i=>params[i][1])"/>
    <el-alert v-else title="先在智能巡检决策预演排程，即可按计划工作量联动比较三种方案。" type="info" :closable="false"/>
    <!-- 可编辑投入假设 -->
    <pv-panel-card title="独立年度假设 · 单价同步至上方对照表">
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

    <!-- 官方参考数据：电价与碳因子 -->
    <pv-panel-card title="官方参考数据 · 电价与碳因子" tag="可审计 · 未复核不入账">
      <template v-if="refData">
        <div v-if="refData.activeCarbon" class="value-ref">
          <el-tag type="success" size="small" effect="light">{{ refData.activeCarbon.reviewStatus || '已核验' }}</el-tag>
          <span>
            <b>{{ refData.activeCarbon.value }}</b> {{ refData.activeCarbon.unit }}
            · {{ refData.activeCarbon.name }}（{{ refData.activeCarbon.year }}）
          </span>
          <span class="pv-note">来源：{{ refData.activeCarbon.sourceTitle }}</span>
        </div>
        <p v-if="refData.activeCarbon" class="pv-note">适用边界：{{ refData.activeCarbon.boundary }}</p>
        <div v-if="refData.activeCarbon && canReviewCarbon" class="carbon-baseline">
          <div class="carbon-baseline__title">减排估算电量基线（需凭证）</div>
          <el-form label-position="top" class="carbon-baseline__form" @submit.prevent>
            <el-form-item label="核验发电量/上网电量 kWh">
              <el-input-number v-model="carbonForm.generationKwh" :min="0" :max="1000000000000" :step="10000" controls-position="right" />
            </el-form-item>
            <el-form-item label="电表/结算单/台账凭证">
              <el-input v-model="carbonForm.evidence" maxlength="500" placeholder="例如：2026-12 上网电量结算单编号" />
            </el-form-item>
            <el-button type="primary" size="small" :loading="carbonSaving" @click="saveCarbonBaseline">保存并计算估算值</el-button>
          </el-form>
          <p class="pv-note">
            <template v-if="carbonEstimateT != null">
              当前估算替代排放 <b>{{ num(carbonEstimateT) }} tCO₂e</b>；该值不是核证减排量。
            </template>
            <template v-else>未填写经凭证核验的电量前，不展示碳减排估算；系统也不会生成核证减排量。</template>
          </p>
        </div>
        <div v-for="t in refData.tariffs" :key="t.id" class="value-ref value-ref-tariff">
          <el-tag :type="t.verified ? 'success' : 'warning'" size="small" effect="light">
            {{ t.reviewStatus || (t.verified ? '已核验' : '待人工复核') }}
          </el-tag>
          <span>{{ t.name }} · 生效月份 {{ t.effectiveMonth }} · 适用电压等级 {{ (t.voltageLevels || []).join(' / ') || '—' }}</span>
          <template v-if="t.verified && t.rows?.length">
            <div class="value-tariff-wrap">
              <table class="value-tariff-table" aria-label="代理购电工商业用户电价表（元/千瓦时，电度用电价格）">
                <thead>
                  <tr>
                    <th scope="col">用电分类</th>
                    <th v-for="v in t.voltageLevels" :key="v" scope="col">{{ v }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="u in t.usageTypes" :key="u">
                    <th scope="row">{{ usageLabel(u) }}</th>
                    <td v-for="v in t.voltageLevels" :key="v">{{ tierPrice(t, u, v) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <span class="pv-note">
              电度用电价格（元/kWh）· 来源：{{ t.sourceTitle }}；原始 PDF 直链暂未取得，已按政府官网转载公告图核读并与集团原件索引摘录比对。
            </span>
            <span class="pv-note">{{ t.boundary }}</span>
          </template>
          <span v-else class="pv-note">
            {{ t.priceCnyPerKwh != null && t.verified ? `复核电价 ${t.priceCnyPerKwh} ${t.unit}` : '电价数值未复核，不参与测算（当前测算仍为演示假设）' }}
          </span>
        </div>
        <p class="pv-note">{{ refData.boundary }}</p>
      </template>
      <p v-else class="pv-note">官方参考数据加载中或暂不可用；当前测算仍全部使用可编辑演示假设。</p>
    </pv-panel-card>

    <div class="pv-stack value-result">
      <pv-panel-card v-if="station.station.rehearsal" title="本批次复盘 · 模拟数据">
        <div class="stat-grid">
          <pv-kpi-card label="分区完工率" :value="valueMetrics.completion" unit="%" sub="分区工单" />
          <pv-kpi-card label="五日对照净收益" :value="num(valueMetrics.net)" unit="元" sub="含负收益区 · 样例" />
          <pv-kpi-card label="投入工时" :value="num(valueMetrics.hours)" unit="人时" sub="两区登记合计" />
          <pv-kpi-card label="组串采样" :value="sampleCount" unit="路" sub="按组串编号去重" />
        </div>
        <p class="pv-note">采样仅代表模拟遥测回传。缺少合格航摄影像，不能计算影像覆盖率或单位合格对象成本。</p>
      </pv-panel-card>
      <pv-panel-card v-else title="企业价值验收口径">
        <div class="stat-grid">
          <pv-kpi-card label="工单完工率" :value="valueMetrics.completion" unit="%" sub="状态记录" />
          <pv-kpi-card label="收益核验率" :value="valueMetrics.verified" unit="%" sub="已核验分区工单" />
          <pv-kpi-card label="清洗实际净收益" :value="num(valueMetrics.net)" unit="元" sub="允许负值 · 仅现场核验" />
          <pv-kpi-card label="实际用水" :value="num(valueMetrics.water)" unit="m³" sub="来自投入登记" />
        </div>
        <div class="stat-grid">
          <pv-kpi-card label="单位合格对象成本" :value="valueMetrics.objectCost" unit="元/对象" sub="缺少去重对象清单时不可算" />
          <pv-kpi-card label="影像面积覆盖率" :value="valueMetrics.coverage" unit="%" sub="仅合格足迹并集" />
          <pv-kpi-card label="现场人工投入" :value="num(valueMetrics.hours)" unit="人时" sub="投入登记" />
          <pv-kpi-card label="节水量" :value="num(valueMetrics.waterSaved)" unit="m³" sub="与湿洗预算比较" />
        </div>
        <p class="pv-note">模拟预算、工单状态和现场核验分开显示。巡检对象成本和面积覆盖率在缺少去重对象清单/合格影像足迹时显示不可计算，不以方阵数量冒充。</p>
      </pv-panel-card>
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
import { ElMessage } from 'element-plus'
import PlanCosts from '@/components/PlanCosts.vue'
import useStationStore from '@/store/modules/station'
import useUserStore from '@/store/modules/user'
const station=useStationStore()
const sampleCount=computed(()=>new Set(station.missions.filter(m=>m.planId && m.planId===station.comparisonPlan?.planId).flatMap(m=>m.replaySample?.rows.map(r=>r.id)||[])).size)
const userStore=useUserStore()
import { VALUE_PARAMS, valueMax, valueStep, computeValue } from '@/utils/valueLab'
import { num } from '@/utils/format'
import { getWeatherSeries, getReferenceData, reviewReferenceData } from '@/api/weather'
import { planningSummary, planningBadge } from '@/utils/weather'

const router = useRouter()

// [[名称, 数值], ...]，与 VALUE_PARAMS 同序；仅当前会话有效
const params = ref(VALUE_PARAMS.map(x => [...x]))

const valueMetrics=computed(()=>{
  const orders=station.workOrders.filter(o=>o.zone)
  const verified=orders.filter(o=>o.settlement)
  const pct=xs=>xs.length?Math.round(xs.length/Math.max(1,orders.length)*100):0
  const cost=orders.reduce((n,o)=>n+(o.actual?.cost||0),0)
  const objects=new Set(station.missions.flatMap(m=>m.coverage?.validObjects||[]))
  const required=station.missions.reduce((n,m)=>n+(m.coverage?.requiredAreaM2||0),0)
  const covered=station.missions.reduce((n,m)=>n+(m.coverage?.validAreaM2||0),0)
  const full=station.missions.length>0&&station.missions.every(m=>m.coverage?.qualityStatus==='合格')
  return {completion:pct(orders.filter(o=>o.status==='已关闭')),verified:pct(verified),net:verified.reduce((n,o)=>n+(o.settlement?.net||0),0),water:orders.reduce((n,o)=>n+(o.actual?.water||0),0),hours:orders.reduce((n,o)=>n+(o.actual?.personHours||0),0),
    objectCost:objects.size?num(cost/objects.size):'—',coverage:full&&required?num(covered/required*100):'—',waterSaved:Math.max(0,orders.reduce((n,o)=>n+(o.estimate?.water||0),0)-orders.reduce((n,o)=>n+(o.actual?.water||0),0))}
})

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

function applyPlan(){
  const [manual,air]=station.comparisonPlan.comparison
  if(manual.missed.length||air.missed.length){ElMessage.warning('存在未覆盖区，不可比较');return}
  for(const [i,v] of [[0,manual.hours],[1,air.hours],[3,manual.km],[4,air.km],[6,air.flights],[8,air.minutes]])params.value[i][1]=v
}
function setParam(i, val) {
  params.value[i][1] = val
}

function usageLabel(u) {
  return String(u || '').replace('工商业用电（', '').replace('）', '') || '—'
}
function tierPrice(t, usage, voltage) {
  const row = (t.rows || []).find(r => r.usageType === usage && r.voltageLevel === voltage)
  return row && row.energyPriceCnyPerKwh != null ? Number(row.energyPriceCnyPerKwh).toFixed(6) : '—'
}

/* ---------- 官方参考数据（电价与碳因子） ---------- */
const refData = ref(null)
const carbonSaving = ref(false)
const carbonForm = reactive({ generationKwh: 0, evidence: '' })
const canReviewCarbon = computed(() => ['admin', 'local'].includes(userStore.role))
const carbonEstimateT = computed(() => {
  const c = refData.value?.activeCarbon
  const kwh = Number(c?.verifiedGenerationKwh)
  const factor = Number(c?.value)
  if (!c || !Number.isFinite(kwh) || kwh <= 0 || !String(c?.generationEvidence || '').trim()
      || !Number.isFinite(factor) || factor <= 0) return null
  return kwh * factor / 1000
})

function syncCarbonForm() {
  const c = refData.value?.activeCarbon
  carbonForm.generationKwh = c?.verifiedGenerationKwh ?? 0
  carbonForm.evidence = c?.generationEvidence || ''
}

async function loadReference() {
  try {
    const res = await getReferenceData()
    refData.value = res.data
    syncCarbonForm()
  } catch {
    refData.value = null
  }
}

async function saveCarbonBaseline() {
  const carbon = refData.value?.activeCarbon
  if (!carbon) return
  if ((carbonForm.generationKwh || 0) > 0 && !carbonForm.evidence.trim()) {
    ElMessage.warning('请填写电表、结算单或发电量台账凭证')
    return
  }
  carbonSaving.value = true
  try {
    const res = await reviewReferenceData({
      kind: 'carbon',
      id: carbon.id,
      verified: carbon.verified === true,
      verifiedGenerationKwh: carbonForm.generationKwh || null,
      generationEvidence: carbonForm.evidence.trim(),
      note: '页面补录经凭证核验的电量基线',
    })
    refData.value = res.data
    syncCarbonForm()
    ElMessage.success('电量基线已保存；估算值不代表核证减排量')
  } catch (e) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    carbonSaving.value = false
  }
}

watch(useWeather, on => {
  if (on) loadWeather()
})
onMounted(() => {
  loadWeather()
  loadReference()
})
onActivated(() => loadReference())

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

.value-ref {
  display: flex;
  align-items: center;
  gap: var(--space-2) var(--space-3);
  flex-wrap: wrap;
  margin-bottom: var(--space-2);
  font-size: var(--pv-size);
  color: var(--text-secondary);

  b {
    color: var(--text-primary);
    font-weight: 600;
  }
}

.value-ref-tariff {
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-light, rgba(128, 128, 128, 0.16));
}

.carbon-baseline {
  width: 100%;
  margin: var(--space-2) 0;
  padding: var(--space-3);
  border: 1px solid var(--border-light, rgba(128, 128, 128, 0.18));
  border-radius: 8px;
  background: var(--fill-light, rgba(128, 128, 128, 0.06));
}

.carbon-baseline__title {
  margin-bottom: var(--space-2);
  font-weight: 600;
  color: var(--text-primary);
}

.carbon-baseline__form {
  display: grid;
  grid-template-columns: minmax(220px, 0.8fr) minmax(260px, 1.4fr) auto;
  gap: var(--space-3);
  align-items: end;
}

.carbon-baseline__form :deep(.el-form-item) {
  margin-bottom: 0;
}

@media screen and (max-width: 900px) {
  .carbon-baseline__form {
    grid-template-columns: 1fr;
  }
}

.value-tariff-wrap {
  width: 100%;
  overflow-x: auto;
  margin: var(--space-2) 0;
}

.value-tariff-table {
  width: 100%;
  min-width: 640px;
  border-collapse: collapse;
  font-size: var(--pv-small, 12px);
  color: var(--text-regular);

  th,
  td {
    padding: 6px 8px;
    border: 1px solid var(--border-light, rgba(128, 128, 128, 0.18));
    text-align: center;
    white-space: nowrap;
  }

  thead th,
  tbody th {
    font-weight: 600;
    color: var(--text-primary);
    background: var(--fill-light, rgba(128, 128, 128, 0.08));
  }

  td {
    font-variant-numeric: tabular-nums;
  }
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
