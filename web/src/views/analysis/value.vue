<template>
  <div class="app-container pv-page pv-value">
    <pv-page-header title="降本增效驾驶舱" :description="`工程总装机 ${station.station.project?.totalCapacityMw || '—'} MW；当前价值测算基于六方阵、${station.kpi.capacityMw ?? '—'} MW 光伏模拟模型和可编辑假设，未经工程实绩验证。`">
      <template #actions>
        <el-button @click="router.push('/analysis/cleaning')">清洗决策 →</el-button>
      </template>
    </pv-page-header>

    <div class="pv-stack value-result">
      <pv-panel-card title="年度预算" tag="模拟测算">
        <div class="stat-grid">
          <pv-kpi-card label="人工每轮" :value="num(r.base)" unit="元" />
          <pv-kpi-card label="协同每轮" :value="num(r.cost)" unit="元" />
          <pv-kpi-card label="年现金净节省" :value="num(r.annual)" unit="元" />
          <pv-kpi-card label="静态回收期" :value="r.payback == null ? '—' : num(r.payback)" unit="年" />
        </div>
        <details class="pv-fold assumptions">
          <summary>调整年度假设 <small>{{ params.length }} 项{{ station.comparisonPlan ? ' · 可导入本批次工作量' : '' }}</small></summary>
          <el-button v-if="station.comparisonPlan" class="apply-plan" plain @click="applyPlan">用本批次人工与无人机全检工作量填入预算</el-button>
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
          <p class="pv-note">仅当前会话有效，单价同步至巡检预算对照表。人时和里程手工输入。请避免架次和分钟费用重复计费，未计清洗收益。</p>
        </details>
      </pv-panel-card>

      <plan-costs v-if="station.comparisonPlan" :plan="station.comparisonPlan" :rates="[2,5,7,9].map(i=>params[i][1])"/>
      <el-alert v-else title="先在智能巡检决策预演排程，即可按计划工作量联动比较三种方案。" type="info" :closable="false"/>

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

      <pv-panel-card title="企业价值验收口径">
        <div class="stat-grid field-metrics">
          <pv-kpi-card label="工单完工率" :value="valueMetrics.completion" unit="%" sub="状态记录" />
          <pv-kpi-card label="收益核验率" :value="valueMetrics.verified" unit="%" sub="已核验分区工单" />
          <pv-kpi-card label="清洗实际净收益" :value="num(valueMetrics.net)" unit="元" sub="允许负值 · 仅现场核验" />
          <pv-kpi-card label="实际用水" :value="num(valueMetrics.water)" unit="m³" sub="来自投入登记" />
          <pv-kpi-card label="单位合格对象成本" :value="valueMetrics.objectCost" unit="元/对象" sub="缺少去重对象清单时不可算" />
          <pv-kpi-card label="影像面积覆盖率" :value="valueMetrics.coverage" unit="%" sub="仅合格足迹并集" />
          <pv-kpi-card label="现场人工投入" :value="num(valueMetrics.hours)" unit="人时" sub="投入登记" />
          <pv-kpi-card label="节水量" :value="num(valueMetrics.waterSaved)" unit="m³" sub="与湿洗预算比较" />
        </div>
        <p class="pv-note">模拟预算、工单状态和现场核验分开显示。巡检对象成本和面积覆盖率在缺少去重对象清单/合格影像足迹时显示不可计算，不以方阵数量冒充。</p>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Value">
import { ElMessage } from 'element-plus'
import PlanCosts from '@/components/PlanCosts.vue'
import useStationStore from '@/store/modules/station'
const station=useStationStore()
import { VALUE_PARAMS, valueMax, valueStep, computeValue } from '@/utils/valueLab'
import { num } from '@/utils/format'

const router = useRouter()

// [[名称, 数值], ...]，与 VALUE_PARAMS 同序；仅当前会话有效
const params = ref(VALUE_PARAMS.map(x => [...x]))

const r = computed(() => computeValue(params.value))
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

function applyPlan(){
  const [manual,air]=station.comparisonPlan.comparison
  if(manual.missed.length||air.missed.length){ElMessage.warning('存在未覆盖区，不可比较');return}
  for(const [i,v] of [[0,manual.hours],[1,air.hours],[3,manual.km],[4,air.km],[6,air.flights],[8,air.minutes]])params.value[i][1]=v
}
function setParam(i, val) {
  params.value[i][1] = val
}

// valueStep 的 'any' 表示不限制步进；el-input-number 需要数值步长
function stepOf(name) {
  return valueStep(name) === 1 ? 1 : 0.01
}
</script>

<style lang="scss" scoped>
.value-result {
  margin-top: var(--space-4);
}

.assumptions, .assumptions .pv-params {
  margin-top: var(--space-3);
}

.apply-plan {
  max-width: 100%;
  height: auto;
  white-space: normal;
  line-height: 1.5;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
}

.field-metrics :deep(.pv-kpi) {
  background: transparent;
  padding: var(--space-2) 0;
}

.field-metrics :deep(.pv-kpi-value) {
  font-size: calc(var(--pv-large) + 2px);
}

.table-note {
  margin-top: var(--space-3);
}

@media screen and (max-width: 1100px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media screen and (max-width: 600px) {
  .stat-grid {
    gap: var(--space-2);
  }

  .stat-grid :deep(.pv-kpi-value) { font-size: var(--pv-large); }
  .assumptions :deep(.el-form-item__label) { height: auto; line-height: 1.5; }
}

@media screen and (max-width: 359px) {
  .stat-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
