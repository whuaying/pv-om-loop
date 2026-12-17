<template>
  <div class="app-container pv-page pv-cleaning">
    <pv-page-header title="积灰清洗决策" description="六方阵模拟测算 · 参数及依据见下方">
      <template #actions>
        <el-button @click="load">刷新预报</el-button>
      </template>
      <template #more>
        <el-button v-hasPermi="['sim:trigger']" type="primary" @click="station.trigger('dust')">模拟积灰</el-button>
        <el-button @click="router.push('/analysis/value')">降本增效</el-button>
      </template>
    </pv-page-header>

    <!-- 可编辑参数（仅本次会话保留） -->
    <pv-panel-card class="clean-input" title="测算条件" tag="本次会话有效">
      <el-form label-position="top" class="pv-params" @submit.prevent>
        <el-form-item v-for="f in headFields" :key="f.key" :label="f.label">
          <el-input-number
            v-model="params[f.key]"
            :min="f.key === 'days' ? 1 : 0"
            :max="f.max ?? 1000000"
            :step="f.step || 1"
            :precision="f.step ? 0 : 2"
            controls-position="right"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="清洁方式"><el-select v-model="params.method"><el-option v-for="m in CLEANING_METHODS" :key="m.id" :label="m.label" :value="m.id"/></el-select></el-form-item>
      </el-form>
      <el-collapse class="pv-more">
        <el-collapse-item title="高级假设 · 资源、成本与天气" name="more">
          <el-form label-position="top" class="pv-params">
            <el-form-item label="道路通行"><el-select v-model="station.road"><el-option v-for="(v,i) in ['通畅','绕行 · 运输费 ×1.84','中断']" :key="i" :value="i" :label="v"/></el-select></el-form-item>
            <el-form-item v-for="(label,k) in resources" :key="k" :label="label"><el-input-number v-model="params[k]" :min="k==='minutes'?1:0" :max="100000" :precision="k==='waterLimit'?2:0" controls-position="right"/></el-form-item>
            <el-form-item label="机器人折旧与维护 元/区"><el-input-number v-model="params.robotDepreciation" :min="0" :max="100000"/></el-form-item>
            <el-form-item label="机械湿洗用水 m³/区"><el-input-number v-model="params.mechanicalWater" :min="0" :max="100000" :precision="2"/></el-form-item>
            <el-form-item label="积灰沉降系数 %/日"><el-input-number v-model="params.depositionRate" :min="0" :max="100" :precision="3"/></el-form-item>
          </el-form>
          <el-form label-position="top" class="pv-params">
            <el-form-item v-for="f in costFields" :key="f.key" :label="f.label">
              <el-input-number
                v-model="params[f.key]"
                :min="f.key === 'days' ? 1 : 0"
                :max="f.max ?? 1000000"
                :step="f.step || 1"
                :precision="f.step ? 0 : 2"
                controls-position="right"
                style="width: 100%"
              />
            </el-form-item>
          </el-form>
          <div v-if="activeTariff" class="tariff-reference">
            <div class="tariff-reference__head">
              <span>官方目录电价参考</span>
              <el-tag :type="activeTariff.verified ? 'success' : 'warning'" size="small">
                {{ activeTariff.reviewStatus || (activeTariff.verified ? '已核验' : '待复核') }}
              </el-tag>
            </div>
            <el-form label-position="top" class="pv-params">
              <el-form-item label="用电分类">
                <el-select v-model="tariffSel.usageType">
                  <el-option v-for="u in activeTariff.usageTypes || []" :key="u" :label="usageLabel(u)" :value="u" />
                </el-select>
              </el-form-item>
              <el-form-item label="电压等级">
                <el-select v-model="tariffSel.voltageLevel">
                  <el-option v-for="v in activeTariff.voltageLevels || []" :key="v" :label="v" :value="v" />
                </el-select>
              </el-form-item>
              <el-form-item label="分时口径">
                <el-select v-model="tariffSel.period">
                  <el-option v-for="p in TARIFF_PERIODS" :key="p.id" :label="p.label" :value="p.id" />
                </el-select>
              </el-form-item>
              <el-form-item label="高耗能等 1.5 倍表">
                <el-switch v-model="tariffSel.highEnergy" />
              </el-form-item>
            </el-form>
            <div class="tariff-reference__action">
              <div>
                <b>{{ tariffPrice == null ? '暂无可引用价格' : `${num(tariffPrice, 6)} 元/kWh` }}</b>
                <span class="pv-note">{{ activeTariff.effectiveMonth }} · 代理购电目录价；不会自动覆盖当前有效电价。</span>
              </div>
              <el-button size="small" :disabled="tariffPrice == null" @click="applyTariffPrice">填入有效电价</el-button>
            </div>
            <p class="pv-note">{{ activeTariff.boundary }}</p>
          </div>
          <p v-else class="pv-note">官方目录电价未加载或未复核；清洗收益仍使用上方可编辑“有效电价”演示假设。</p>
          <el-form label-position="top" class="pv-params">
            <el-form-item v-for="f in rainFields" :key="f.key" :label="f.label">
              <el-input-number
                v-model="params[f.key]"
                :min="f.key === 'days' ? 1 : 0"
                :max="f.max ?? 1000000"
                :step="f.step || 1"
                :precision="f.step ? 0 : 2"
                controls-position="right"
                style="width: 100%"
              />
            </el-form-item>
          </el-form>
          <el-checkbox v-model="useHistory">优先采用本区最近一次已关闭且复飞通过的清洗效果</el-checkbox>
          <p class="pv-note">第 1 天从样例时钟起算。手动降雨日仅替换指定日，输入 0 恢复预报。所有费用、阈值和恢复率均为可编辑假设。</p>
        </el-collapse-item>
      </el-collapse>
    </pv-panel-card>

    <el-alert
      v-if="invalid"
      type="error"
      title="请核对输入范围，模拟降雨日不能超过预测天数。"
      role="alert"
      show-icon
      :closable="false"
      class="pv-alert-bar"
    />

    <div v-else-if="result" class="pv-stack result-stack">
      <!-- 建议结论 -->
      <pv-panel-card class="clean-result" :title="resultTitle" :tag="namesOf(result.best)">
        <template #extra><span class="pv-note">模拟估算 · 预测 {{ params.days }} 天</span></template>
        <div class="stat-grid">
          <pv-kpi-card v-for="(k,i) in kpis" :key="k.label" :label="k.label" :value="k.value" :unit="k.unit" :tone="i===1 ? (result.best.net < 0 ? 'danger' : 'info') : ''">
            <template #icon><PvGlyph :name="['pv-gis','money','power','pv-clean'][i]" /></template>
          </pv-kpi-card>
        </div>
        <div class="pv-proof" :class="{'limited-forecast': proofText.includes('可能高估')}">{{ proofText }}</div>
        <p class="pv-note">{{ resultNote }}</p>
        <p v-if="!result.full.feasible" class="pv-note">全部清洗超出本次资源或道路限制，仅作假设对照。每组同时使用一台设备。</p>
        <p class="pv-note">本轮已登记或预留 {{num(result.reservedWater)}} m³、{{result.reservedMinutes}} 分钟。复飞通过前可返工。分区工单只确认当日方案。</p>
        <p class="pv-note">天气敏感性 · {{ sensitivity }}。采用两种假设，不代表降雨概率。</p>
        <div class="order-actions">
        <el-button v-hasPermi="['order:transition']" type="primary" :loading="saving" :disabled="!ctx?.site || !ctx.forecast || station.offline || result.best.day!==0 || loading" @click="submit">确认当日分区工单</el-button>
        <el-button @click="router.push('/diagnosis/orders')">查看工单</el-button>
        </div>
      </pv-panel-card>

      <!-- 方阵收益排序 -->
      <pv-panel-card flush title="方阵收益排序" :tag="result.best.day == null ? '立即清洗试算' : `第 ${result.best.day + 1} 天`">
        <el-table :data="rankRows">
          <el-table-column prop="id" label="方阵" min-width="70" />
          <el-table-column label="功率降幅" min-width="90">
            <template #default="{ row }">{{ row.block ? '—' : `${num(row.loss * 100)}%` }}</template>
          </el-table-column>
          <el-table-column label="恢复率与依据" min-width="150">
            <template #default="{ row }">{{ row.candidate ? `${num(row.eff * 100)}% · ${row.record || '假设'}` : '—' }}</template>
          </el-table-column>
          <el-table-column label="收益 / 元" min-width="100">
            <template #default="{ row }">{{ row.candidate ? num(row.gain) : '—' }}</template>
          </el-table-column>
          <el-table-column label="扣区内成本 / 元" min-width="120">
            <template #default="{ row }">{{ row.candidate ? num(row.margin) : '—' }}</template>
          </el-table-column>
          <el-table-column label="建议" min-width="110">
            <template #default="{ row }">
              <el-tag :type="adviceOf(row).type" size="small">{{ adviceOf(row).text }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
        <p class="pv-note table-note">同一时刻按基准电流归一化功率，与正常参考串中位数比较。仅积灰告警区估算可恢复电量。故障、高温与缺测区排除。每区 {{ num(result.cost) }} 元，运输 {{ num(params.transport*(station.road===1?1.84:1)) }} 元每次另扣。</p>
      </pv-panel-card>

      <!-- 方案比较 -->
      <pv-panel-card title="方案比较">
        <el-table v-if="result.eligible.length" :data="compareRows">
          <el-table-column prop="name" label="策略" min-width="150" />
          <el-table-column prop="range" label="范围" min-width="110" />
          <el-table-column prop="kwh" label="恢复 kWh" min-width="100" />
          <el-table-column prop="water" label="用水 m³" min-width="90" />
          <el-table-column prop="spend" label="总成本 · 元" min-width="100" />
          <el-table-column prop="net" label="净收益 · 元" min-width="100" />
        </el-table>
        <p v-else>无可评估区域</p>
        <el-collapse class="pv-more">
          <el-collapse-item title="逐日收益与降雨依据" name="daily">
            <el-table :data="dailyRows">
              <el-table-column prop="day" label="周期日" min-width="70" />
              <el-table-column prop="mm" label="雨量 mm" min-width="80" />
              <el-table-column prop="source" label="依据" min-width="90" />
              <el-table-column prop="kwh" label="建议方案恢复 kWh" min-width="140" />
              <el-table-column prop="gain" label="恢复收益 · 元" min-width="110" />
            </el-table>
            <p class="pv-note table-note">每天比较不洗及清洗后的功率损失。先清洗，再按有效降雨比例减少双方积灰，日末按剩余清洁比例再次积灰。非零降雨仅累计完整落在当日内的预报窗口。未覆盖时段不推定晴天。参数仅本次会话保留，建议不自动派单。</p>
          </el-collapse-item>
        </el-collapse>
      </pv-panel-card>
      <pv-panel-card title="清洁工艺成本与节水对比">
        <el-table :data="result.methods">
          <el-table-column prop="label" label="方式" min-width="130"/><el-table-column prop="water" label="水量 m³/区"/><el-table-column prop="cost" label="预算 元/区"/><el-table-column prop="basis" label="口径说明" min-width="220"/>
        </el-table>
        <p class="pv-note">沙尘预测读取有效预报中的 PM10、风速和沉降系数；任一输入缺失时使用页面显式的基准积灰率假设。降雨方式无现场清洁工单，也不认定已恢复；需以实际降雨和对照电量核验。</p>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Cleaning">
import useStationStore from '@/store/modules/station'
import { getContext } from '@/api/v1'
import { CLEANING_FIELDS, CLEANING_DEFAULTS, CLEANING_METHODS, TARIFF_PERIODS, calculateCleaning, findTariffPrice, defaultTariffSelection } from '@/utils/cleaning'
import { getReferenceData } from '@/api/weather'
import { ElMessage, ElMessageBox } from 'element-plus'
import { post } from '@/utils/request'
import { num, fmtBjTime } from '@/utils/format'

const router = useRouter()
const station = useStationStore()

// 参数仅本次会话保留：页签切回不重置
const resources={waterLimit:'供水上限 m³', crews:'班组数', machines:'设备数',shift:'每组可用分钟',minutes:'每区作业分钟'}
const params = reactive({ ...CLEANING_DEFAULTS,method:'wet',robotDepreciation:360,mechanicalWater:3,mechanicalEquipment:270,depositionRate:0.005,maintenance:40,waterLimit:10,crews:1,machines:1,shift:480,minutes:60 })
if (station.station.rehearsal) params.method='robot_dry'
const saving=ref(false)
const useHistory = ref(true)
const ctx = ref(null)
const loading = ref(false)
const referenceData = ref(null)
const tariffSel = reactive({ tariffId: '', usageType: '', voltageLevel: '', period: 'energy', highEnergy: false })
let request = 0

const fieldMeta = CLEANING_FIELDS.map(([key, label, , max, step]) => ({ key, label, max, step }))
const headFields = fieldMeta.slice(0, 4)
const costFields = fieldMeta.slice(4, 10)
const rainFields = fieldMeta.slice(10, 17)

async function load() {
  const id = ++request
  loading.value = true
  ctx.value = null
  try {
    const res = await getContext()
    // 只接受最后一次请求的结果
    if (id === request) ctx.value = res.data
  } catch {
    // 预报不可用时结果区按“预报不可用”展示
  } finally {
    if (id === request) loading.value = false
  }
}

function usageLabel(u) {
  return String(u || '').replace('工商业用电（', '').replace('）', '') || '—'
}

const activeTariff = computed(() => {
  const tariffs = referenceData.value?.tariffs || []
  return tariffs.find(t => t.id === tariffSel.tariffId && t.verified)
    || tariffs.find(t => t.verified && t.rows?.length)
    || null
})

const tariffPrice = computed(() => activeTariff.value
  ? findTariffPrice(activeTariff.value, tariffSel)
  : null)

function applyTariffPrice() {
  if (tariffPrice.value == null) return
  params.price = Number(tariffPrice.value.toFixed(6))
  ElMessage.success('已填入目录参考电价；该值仍需合同或结算单核验')
}

async function loadReference({ preserveSelection = true } = {}) {
  try {
    const res = await getReferenceData()
    referenceData.value = res.data
    const current = (res.data?.tariffs || []).find(t => t.id === tariffSel.tariffId && t.verified && t.rows?.length)
    if (!preserveSelection || !current) {
      const preferred = (res.data?.tariffs || []).find(t => t.verified && t.rows?.length)
      if (preferred) Object.assign(tariffSel, defaultTariffSelection(preferred))
    }
  } catch {
    referenceData.value = null
  }
}

const invalid = computed(() => {
  // method 等字符串选项不参与数值有限性校验，否则清洁方式选择后整页恒为空态。
  const numericInvalid = Object.values(params).some(x => typeof x === 'number' && !Number.isFinite(x))
  return params.rainDay > params.days || !Number.isInteger(params.days) || !Number.isInteger(params.rainDay) || numericInvalid
})

const result = computed(() => {
  if (!station.data || invalid.value) return null
  return calculateCleaning(station.data, {...params, road:station.road}, ctx.value, useHistory.value)
})

const resultTitle = computed(() => {
  const r = result.value
  if (!r) return ''
  if (!r.eligible.length) return '等待有效采样'
  if(station.road===2) return '道路中断，暂缓地面清洗'
  if (!station.scenario.dust) return '当前无积灰告警'
  if (r.best.day === null) return '本周期暂缓清洗'
  return r.best.day === 0 ? '本轮立即清洗' : `建议第 ${r.best.day + 1} 天清洗`
})

const namesOf = t => t.selected.map(a => a.id).join('、') || '—'

const kpis = computed(() => {
  const r = result.value
  if (!r) return []
  const values = [
    ['建议清洗', r.best.selected.length, '区'],
    ['周期净收益', r.best.net, '元'],
    ['预计恢复电量', r.best.kwh, 'kWh'],
    ['相比全洗少用水', r.full.water - r.best.water, 'm³']
  ]
  return values.map(([label, value, unit]) => ({ label, value: r.eligible.length ? num(value) : '—', unit }))
})

const proofText = computed(() => {
  const r = result.value
  if (!r) return ''
  const head = loading.value
    ? '正在加载预报'
    : ctx.value?.forecast
      ? ctx.value.forecast.source === 'forecast'
        ? `天气预报 · ECMWF ${ctx.value.forecast.model || 'IFS'} · 获取 ${ctx.value.forecast.fetchedAt}`
        : `天气回放 · 模拟预报 · ${fmtBjTime(ctx.value.asOf)}`
      : '预报不可用'
  const manual = params.rainDay ? `　第 ${params.rainDay} 天手动模拟 ${params.rain} mm。` : ''
  const partial = r.weather.some(w => ['未知', '部分覆盖'].includes(w.source))
    ? '预报未覆盖完整周期，未知时段未计自然去灰，可能高估清洗收益。'
    : '已按有效雨量修正。'
  return head + '　' + manual + partial
})

const resultNote = computed(() => {
  const r = result.value
  if (!r) return ''
  return `${r.eligible.length} / ${r.rows.length} 区可评估 · 相比全部可评估区立即清洗少支出 ${num(r.full.spend - r.best.spend)} 元 · 模拟辐照 ${num(station.station.weather.irradiance)} W/m² · 合格历史工单 ${r.records.length} 单`
})

const rankRows = computed(() => {
  const r = result.value
  if (!r) return []
  return [...r.plans[r.best.day ?? 0].options, ...r.rows.filter(x => x.block)]
})

function adviceOf(row) {
  const r = result.value
  if (row.block) return { text: row.block, type: 'warning' }
  if (!row.candidate) return { text: '无积灰告警', type: 'info' }
  return r.best.selected.some(a => a.id === row.id)
    ? { text: '建议清洗', type: 'success' }
    : { text: '暂缓清洗', type: 'info' }
}

const compareRows = computed(() => {
  const r = result.value
  if (!r) return []
  const list = [['不洗', r.none], [r.full.feasible?'全部可评估区立即洗':'全洗假设（不可执行）', r.full], ['按区立即洗', r.plans[0]]]
  const later = r.plans.length > 1 ? r.plans.slice(1).sort((a, b) => b.net - a.net)[0] : null
  if (later) list.push([`延后至第 ${later.day + 1} 天`, later])
  return list.map(([name, t]) => ({ name, range: namesOf(t), kwh: num(t.kwh), water: num(t.water), spend: num(t.spend), net: num(t.net) }))
})

const dailyRows = computed(() => {
  const r = result.value
  if (!r) return []
  return r.weather.map((w, i) => ({
    day: i + 1,
    mm: num(w.mm),
    source: w.source,
    kwh: num(r.best.daily[i]),
    gain: num(r.best.daily[i] * params.price)
  }))
})

const sensitivity=computed(()=>[0,1].map(rainDay=>{
  const test=calculateCleaning(station.data,{...params,road:station.road,rainDay,rain:Math.max(1,params.threshold)},null,useHistory.value).best
  return (rainDay?'首日有效雨':'无有效雨')+' '+(test.day===null?'不洗':'第'+(test.day+1)+'天 '+namesOf(test))
}).join(' / '))
async function submit(){
  const t=result.value.best
  const body={requestId:`wash-${station.data.scenarioEvents.dust}-${ctx.value.siteRevision}-${ctx.value.forecast?.revision}-${JSON.stringify(t.selected.map(x=>x.id))}`,day:t.day,alarmId:station.data.scenarioEvents.dust,
    assetRevision:station.data.assetBook.revision,siteRevision:ctx.value.siteRevision,weatherRevision:ctx.value.forecast?.revision,
    params:{...params},useHistory:useHistory.value,road:station.road,selected:t.selected.map(x=>({id:x.id,kwh:x.daily.reduce((a,b)=>a+b,0),loss:x.loss,eff:x.eff}))}
  saving.value=true
  try{
    await ElMessageBox.confirm('仅处理 '+namesOf(t)+'，预计用水 '+num(t.water)+' m³，预算 '+num(t.spend)+' 元。未选区域保留待办。','确认分区范围')
    if(body.road!==station.road)throw Error('道路状态已变化')
    const ids=await post('/api/v1/cleaning/commit',body)
    await station.refresh(true)
    station.selectedWO=ids[0]
    ElMessage.success('已生成 '+ids.length+' 张分区工单')
    router.push('/diagnosis/orders')
  }catch(e){if(e?.message)ElMessage.error(e.message)}
  finally{saving.value=false}
}
onMounted(() => {
  load()
  loadReference()
})
// keep-alive 页签切回时刷新预报；已选电价口径保留，后台资料静默更新。
onActivated(() => {
  load()
  loadReference()
})
</script>

<style lang="scss" scoped>
.pv-alert-bar {
  margin-bottom: var(--space-4);
}

.result-stack {
  margin-top: var(--space-4);
}

.pv-more {
  margin-top: var(--space-4);
}

.tariff-reference {
  margin: var(--space-3) 0;
  padding: var(--space-3);
  border: 1px solid var(--border-color, #dcdfe6);
  border-radius: 8px;
  background: var(--fill-color-light, #f8fafc);
}

.tariff-reference__head,
.tariff-reference__action {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.tariff-reference__head {
  margin-bottom: var(--space-2);
  font-weight: 600;
}

.tariff-reference__action {
  margin: var(--space-2) 0;
}

.tariff-reference__action .pv-note {
  display: block;
  margin-top: 2px;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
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
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
  }
}
.clean-input :deep(.el-collapse) { border-bottom:none }
.clean-input :deep(.el-collapse-item__header) { height:36px; padding-top:8px; border:none; color:var(--pv-info) }
.clean-input :deep(.el-input-number__decrease), .clean-input :deep(.el-input-number__increase) { background:var(--bg-surface-2) }
.clean-input :deep(.el-input-number .el-input__inner) { text-align:left; font-variant-numeric:tabular-nums; font-weight:600 }
.clean-result :deep(.pv-kpi-label > .pv-glyph) { margin:0; color:var(--pv-info); width:17px }
.clean-result :deep(.pv-kpi-value) { margin-top:6px }
.clean-result .pv-note { margin:6px 0 }
.clean-result .limited-forecast { background:var(--pv-warn-bg); color:var(--pv-warn); border-color:color-mix(in srgb,var(--pv-warn) 14%,transparent) }
.order-actions { display:flex; flex-wrap:wrap; gap:10px; margin-top:14px }
.order-actions .el-button { margin:0 }
@media(max-width:600px) {
  .stat-grid { grid-template-columns:repeat(2,minmax(0,1fr)) }
  .stat-grid :deep(.pv-kpi-value) { font-size:calc(var(--pv-large) + 2px) }
}
</style>
