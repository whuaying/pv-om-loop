/**
 * 积灰清洗经济决策：单一移动班组，每个规划周期最多出勤一次，所有电量均为增量。
 * 纯计算模块，不依赖 Vue，可在 Node 中直接测试（web/test/cleaning.test.mjs）。
 */

// [键, 标签, 默认值, 最大值, 步长]
export const CLEANING_FIELDS = [
  ['energy', '每区清洁日电量 kWh', 10000],
  ['price', '有效电价 元/kWh', 0.35],
  ['days', '预测天数', 5, 30, 1],
  ['eff', '默认恢复比例 %', 80, 100],
  ['labor', '人工 元/区', 280],
  ['equipment', '设备 元/区', 200],
  ['transport', '运输 元/次', 120],
  ['water', '用水 m³/区', 5],
  ['waterPrice', '水价 元/m³', 6],
  ['power', '能耗费用 元/区', 70],
  ['dust', '再积灰 %/天', 0.5, 100],
  ['threshold', '有效雨量 mm/天', 5, 500],
  ['rinse', '有效降雨去灰 %', 65, 100],
  ['rainDay', '模拟降雨日（0 关闭）', 0, 30, 1],
  ['rain', '模拟雨量 mm', 12, 500],
  ['minSun', '最低辐照 W/m²', 200, 1500],
  ['heat', '高温复核线 ℃', 58, 120]
]

export const CLEANING_DEFAULTS = Object.fromEntries(CLEANING_FIELDS.map(([k, , v]) => [k, v]))

export const CLEANING_METHODS = [
  { id: 'wet', label: '人工湿洗' },
  { id: 'mechanical_wet', label: '机械湿洗' },
  { id: 'robot_dry', label: '机器人干洗' },
  { id: 'rain', label: '等待自然降雨' }
]

export const TARIFF_PERIODS = [
  { id: 'energy', label: '电度电价（平时目录）', field: 'energyPriceCnyPerKwh' },
  { id: 'peak', label: '高峰时段', field: 'peakCnyPerKwh' },
  { id: 'flat', label: '平段', field: 'flatCnyPerKwh' },
  { id: 'valley', label: '低谷时段', field: 'valleyCnyPerKwh' }
]

/**
 * 从已人工复核的代理购电目录电价中选择参考单价。
 * 仅返回可追溯目录价；调用方必须显式填入测算参数，不能静默替代合同/结算电价。
 */
export function findTariffPrice(tariff, {
  usageType,
  voltageLevel,
  period = 'energy',
  highEnergy = false
} = {}) {
  if (!tariff || tariff.verified !== true) return null
  const field = TARIFF_PERIODS.find(x => x.id === period)?.field || 'energyPriceCnyPerKwh'
  const rows = highEnergy ? tariff.onePointFiveRows : tariff.rows
  const row = (rows || []).find(x => x.usageType === usageType && x.voltageLevel === voltageLevel)
  const value = Number(row?.[field])
  return Number.isFinite(value) && value >= 0 ? value : null
}

/** 选择器默认项：优先两部制常见大工业电压等级，否则取第一档。 */
export function defaultTariffSelection(tariff) {
  const usageType = tariff?.usageTypes?.find(x => x.includes('两部制')) || tariff?.usageTypes?.[0] || ''
  const preferredVoltage = tariff?.voltageLevels?.find(x => x.includes('110')) || tariff?.voltageLevels?.[0] || ''
  return { tariffId: tariff?.id || '', usageType, voltageLevel: preferredVoltage, period: 'energy', highEnergy: false }
}

/** Explainable daily dust-accumulation proxy; missing weather stays unknown. */
export function dailySoilingRate({ pm10, windSpeed, deposition = 0.04 } = {}) {
  if (![pm10, windSpeed, deposition].every(Number.isFinite) || pm10 < 0 || windSpeed < 0 || deposition < 0) return null
  return Math.max(0, deposition * pm10 / 50 * (1 + Math.min(windSpeed, 20) / 20))
}

export function cleaningMethodCosts(method, p) {
  const water = method === 'wet' ? (p.water ?? 0) : method === 'mechanical_wet' ? (p.mechanicalWater ?? p.water * 0.6) : 0
  const labor = method === 'robot_dry' ? (p.robotLabor ?? p.labor * 0.25) : p.labor
  const equipment = method === 'robot_dry' ? (p.robotDepreciation ?? p.equipment * 1.8) : method === 'mechanical_wet' ? (p.mechanicalEquipment ?? p.equipment * 1.35) : p.equipment
  return { water, cost: labor + equipment + water * p.waterPrice + p.power + (p.maintenance ?? 0) }
}

/**
 * 逐日雨量：以样例时钟为第 1 天起点，优先使用手动降雨日，
 * 其次累计完整落在当日内的预报窗口；跨日边界的累计量不做按比例拆分。
 */
export function rainDays(p, ctx) {
  const start = Date.parse(ctx?.asOf)
  const day = 86400000
  const f = ctx?.forecast
  const windows = (f?.windows || []).slice().sort((a, b) => Date.parse(a.start) - Date.parse(b.start))
  return Array.from({ length: p.days }, (_, i) => {
    if (p.rainDay === i + 1) return { mm: p.rain, source: '手动情景' }
    const from = start + i * day, to = from + day
    let mm = 0, covered = 0, last = from
    if (Date.parse(f?.fetchedAt) <= start) {
      for (const w of windows) {
        const a = w.rainMm === 0 ? Math.max(from, Date.parse(w.start)) : Date.parse(w.start)
        const b = w.rainMm === 0 ? Math.min(to, Date.parse(w.end)) : Date.parse(w.end)
        // 跨边界累计量不能安全地按比例拆分
        if (a < from || b > to || a < last || !(b > a) || !Number.isFinite(w.rainMm) || w.rainMm < 0) continue
        last = b
        covered += b - a
        mm += w.rainMm
      }
    }
    const env = windows.find(w => Date.parse(w.start) <= from && Date.parse(w.end) >= to)
    return { mm: covered ? mm : null, source: covered === day ? '完整预报' : covered ? '部分覆盖' : '未知',
      pm10: env?.pm10, pm2_5: env?.pm2_5, windSpeed: env?.windSpeed ?? env?.wind10mMs, rainProb: env?.rainProb }
  })
}

/**
 * @param s 全站状态（strings / arrays / workOrders / station / scenario / dustAreas）
 * @param p 清洗参数
 * @param ctx 场地上下文（/api/v1/context）
 * @param history 是否优先采用本区最近一次已闭环清洗工单的实际效果
 */
export function calculateCleaning(s, p, ctx, history = true) {
  const ratio = x => x.power * 1000 / (620 * x.baseCurrent)
  const good = x => Number.isFinite(x.power) && x.power >= 0 && Number.isFinite(x.baseCurrent) && x.baseCurrent > 0 && Number.isFinite(x.temperature)
  const sun = s.station.weather.irradiance
  const areas = s.dustAreas || []
  const median = xs => {
    const a = xs.slice().sort((a, b) => a - b), i = Math.floor(a.length / 2)
    return a.length % 2 ? a[i] : (a[i - 1] + a[i]) / 2
  }
  const refs = s.strings.filter(x => !areas.includes(x.arrayId) && x.status === 'normal' && good(x) && x.temperature < p.heat).map(ratio)
  const ref = refs.length >= 2 ? median(refs) : 0
  const records = s.workOrders
    .filter(o => o.kind === 'dust' && o.status === '已关闭' && o.verifyPassed && o.recoveryMetrics?.washSample)
    .sort((a, b) => b.closedAt.localeCompare(a.closedAt))
  const weather = rainDays(p, ctx)
  const previous=s.workOrders.filter(o=>o.zone && o.alarmId && o.alarmId===s.scenarioEvents?.dust && o.estimate && o.snapshot?.params)
  const reservedWater=previous.reduce((total,o)=>total+(o.actual?.water??o.estimate.water),0)
  const reservedMinutes=previous.reduce((total,o)=>total+o.snapshot.params.minutes,0)
  const methodCosts = Object.fromEntries(CLEANING_METHODS.map(m => [m.id, cleaningMethodCosts(m.id, p)]))
  const method = p.method || 'wet'
  const cost = methodCosts[method]?.cost ?? (p.labor + p.equipment + p.water * p.waterPrice + p.power)
  const rows = s.arrays.map(a => {
    const g = s.strings.filter(x => x.arrayId === a.id)
    const block = a.status === 'fault' || g.some(x => x.status === 'fault') ? '先排查故障'
      : !Number.isFinite(sun) || sun <= 0 || sun < p.minSun ? '辐照不足'
        : !g.length || g.length !== a.stringCount || !g.every(good) ? '采样不全'
          : g.some(x => x.temperature >= p.heat) ? '先复核高温' : !(ref > 0) ? '缺少对照' : ''
    if (block) return { id: a.id, block }
    const loss = Math.max(0, 1 - median(g.map(ratio)) / ref)
    const candidate = (s.scenario.dirty ?? areas).includes(a.id) && s.scenario.dust
    if (candidate && s.workOrders.some(o => o.kind === 'dust' && o.status !== '已关闭' && (!o.zone || o.zone === a.id))) return { id:a.id, block:'已有清洗工单' }
    const record = records.find(o => Number.isFinite(o.recoveryMetrics.washSample[a.id]?.efficiency))
    const eff = history && record ? record.recoveryMetrics.washSample[a.id].efficiency : p.eff / 100
    return { id: a.id, loss, candidate, eff, record: history ? record?.code : null }
  })
  const eligible = rows.filter(r => !r.block)

  function simulate(row, when) {
    let base = row.loss, washed = base
    return weather.map(({ mm }, i) => {
      if (i === when) washed *= 1 - row.eff
      const rain = mm > 0 && mm >= p.threshold ? 1 - p.rinse / 100 : 1
      base *= rain
      washed *= rain
      const kwh = p.energy * (base - washed)
      const rate = dailySoilingRate({ pm10: weather[i].pm10, windSpeed: weather[i].windSpeed, deposition: p.depositionRate }) ?? p.dust / 100
      base += (1 - base) * rate
      washed += (1 - washed) * rate
      return kwh
    })
  }

  const sum = xs => xs.reduce((a, b) => a + b, 0)
  function plan(day, all = false) {
    const options = eligible.map(r => {
      const daily = r.candidate && method !== 'rain' ? simulate(r, day) : weather.map(() => 0)
      const gain = sum(daily) * p.price
      return { ...r, daily, gain, margin: gain - cost }
    }).sort((a, b) => b.margin - a.margin)
    // Costs and resource requirements are identical per zone. Sorted prefix is optimal.
    const capacity = Math.min(p.crews ?? 1, p.machines ?? 1) * Math.floor((p.shift ?? 480) / (p.minutes ?? 60))
    const usedWaterPerArea = methodCosts[method]?.water ?? p.water
    const waterCapacity = usedWaterPerArea ? Math.floor(((p.waterLimit ?? Infinity)-reservedWater+1e-8)/usedWaterPerArea) : Infinity
    const limit = p.road===2 ? 0 : Math.max(0, Math.min(capacity-Math.ceil(reservedMinutes/(p.minutes??60)),waterCapacity))
    const selected = all ? options : options.filter(r => r.candidate && r.margin > 0).slice(0,limit)
    const daily = weather.map((_, i) => sum(selected.map(r => r.daily[i])))
    const spend = selected.length ? selected.length * cost + p.transport * (p.road === 1 ? 1.84 : 1) : 0
    return { feasible:selected.length<=limit, day, options, selected, daily, kwh: sum(daily), spend:method==='rain'?0:spend, net:sum(daily)*p.price-(method==='rain'?0:spend), water:method==='rain'?0:selected.length*(methodCosts[method]?.water||0), method }
  }

  const plans = weather.map((_, day) => plan(day))
  const full = plan(0, true)
  const none = { day: null, selected: [], daily: weather.map(() => 0), kwh: 0, spend: 0, water: 0, net: 0 }
  const best = plans.reduce((a, b) => (b.net > a.net + 0.005 ? b : a), none)
  const methods=CLEANING_METHODS.map(m=>({...m,...methodCosts[m.id],basis:m.id==='rain'?'等待期间发电损失需另评估':'模拟预算，需现场实绩核验'}))
  return { reservedWater, reservedMinutes, rows, eligible, weather, cost, full, none, best, plans, records, methods, method }
}
