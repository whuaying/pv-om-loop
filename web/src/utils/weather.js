/**
 * 气象页共用纯函数；不依赖 Vue，可在 Node 中直接测试（web/test/weather.test.mjs）。
 */

export const PROCESS_KINDS = [
  { value: 'sandstorm', label: '沙尘暴', desc: '能见度骤降、辐照衰减，无人机与清洗暂停' },
  { value: 'gale', label: '大风', desc: '平均风与阵风增强，无人机任务暂缓' },
  { value: 'rain', label: '降水', desc: '气温低于 0℃ 时自动转为降雪' },
  { value: 'heatwave', label: '高温热浪', desc: '气温抬升，触发高温预警' },
  { value: 'coldwave', label: '寒潮降温', desc: '24 小时降幅可达寒潮标准' }
]

/** 蒲福风级；ms 非法时返回 '—' */
export function windLevel(ms) {
  const table = [
    [0.3, '0 级 无风'], [1.6, '1 级 软风'], [3.4, '2 级 轻风'], [5.5, '3 级 微风'],
    [8, '4 级 和风'], [10.8, '5 级 清劲风'], [13.9, '6 级 强风'], [17.2, '7 级 疾风'],
    [20.8, '8 级 大风'], [24.5, '9 级 烈风'], [28.5, '10 级 狂风'], [32.7, '11 级 暴风'],
    [Infinity, '12 级 飓风']
  ]
  if (!Number.isFinite(ms)) return '—'
  return (table.find(([t]) => ms < t) || table[table.length - 1])[1]
}

const WMO = {
  0: '晴', 1: '基本晴', 2: '局部多云', 3: '阴', 45: '雾', 48: '雾凇',
  51: '毛毛雨', 53: '毛毛雨', 55: '浓毛毛雨', 61: '小雨', 63: '中雨', 65: '大雨',
  66: '冻雨', 67: '冻雨', 71: '小雪', 73: '中雪', 75: '大雪', 77: '米雪',
  80: '阵雨', 81: '阵雨', 82: '强阵雨', 85: '阵雪', 86: '阵雪',
  95: '雷暴', 96: '雷暴伴冰雹', 99: '雷暴伴冰雹'
}

export function wmoText(code) {
  return WMO[code] ?? '—'
}

/** 作业窗口摘要：无人机 / 清洗的可作业状态与原因 */
export function holdSummary(op = {}) {
  const fmt = side => (side?.hold ? `暂缓 · ${(side.reasons || []).join('；')}` : '可作业')
  return { flight: fmt(op.flight), cleaning: fmt(op.cleaning) }
}

/** 逐日预报表格行 */
export function dailyRows(series = []) {
  return series.map(d => ({
    ...d,
    range: `${Math.round(d.tminC)} ~ ${Math.round(d.tmaxC)} ℃`,
    rain: d.rainMm > 0 ? `${d.rainMm} mm` : '—',
    wind: `${d.windMaxMs} m/s`
  }))
}

export function alertTag(color) {
  return { 蓝: 'info', 黄: 'warning', 橙: 'danger', 红: 'danger' }[color] || 'info'
}

/** 数据源说明行（含署名口径） */
export function sourceLine(series = {}) {
  if (series.source === 'ec') {
    const run = series.issuedAt ? `起报 ${String(series.issuedAt).slice(0, 16).replace('T', ' ')}Z` : ''
    return `ECMWF ${series.model || 'IFS'}（经 Open-Meteo 转发）· ${run}`
  }
  const suffix = series.status === 'fallback' ? '（EC 不可用，已显式回退）' : ' · 跟随真实时间'
  return `模拟气象站${suffix}`
}

/**
 * 移动端天气条一行文案：天气 · 气温 · 风级 · 辐照。
 * @param w station.weather（/api/state 的 station.station.weather）
 */
export function mobileWeatherLine(w = {}) {
  if (w.irradiance == null && !w.condition) return '气象数据加载中…'
  const bits = [
    w.condition || '—',
    Number.isFinite(Number(w.temperature)) ? `${Math.round(w.temperature)}℃` : null,
    Number.isFinite(Number(w.windSpeed)) ? `风 ${w.windSpeed} m/s（${windLevel(w.windSpeed)}）` : null,
    Number.isFinite(Number(w.irradiance)) ? `辐照 ${Math.round(w.irradiance)} W/m²` : null
  ].filter(Boolean)
  return bits.join('　')
}

/**
 * 移动端作业状态摘要：{ flightOk, cleaningOk, worst }。
 * worst 为最严预警标题（橙/红才提示），无预警为 ''。
 * @param w station.weather（含 operational / alerts）
 */
export function mobileWorkStatus(w = {}) {
  const op = w.operational || {}
  const rank = { 蓝: 1, 黄: 2, 橙: 3, 红: 4 }
  const worst = (w.alerts || [])
    .filter(a => (rank[a.color] || 0) >= 3)
    .sort((a, b) => (rank[b.color] || 0) - (rank[a.color] || 0))[0]
  return {
    flightOk: !op.flight?.hold,
    cleaningOk: !op.cleaning?.hold,
    worst: worst ? worst.title : ''
  }
}

/**
 * 规划摘要：从 /api/weather/series 提取调度测算 / 驾驶舱关心的气象口径。
 * 纯函数：{ flyableToday, cleanToday, avgFlyable, rainDays, rainMmTotal, dustDays, badStart, badHours, startTs }
 * @param series getWeatherSeries() 的 data
 */
export function planningSummary(series = {}) {
  const op = series.operational || {}
  const windows = op.windows24 || []
  const hours120 = op.hours120 || []
  const flyableToday = windows.filter(c => c.flightOk).length
  const cleanToday = windows.filter(c => c.cleaningOk).length
  let badStart = -1
  let badHours = 0
  hours120.forEach((ok, i) => {
    if (!ok) {
      if (badStart < 0) badStart = i
      badHours++
    }
  })
  const daily = series.daily || []
  const flyableDays = daily.map(d => d.flyableHours).filter(Number.isFinite)
  const avgFlyable = flyableDays.length ? flyableDays.reduce((a, b) => a + b, 0) / flyableDays.length : null
  const rainDays = daily.filter(d => d.rainMm > 0).length
  const rainMmTotal = daily.reduce((a, d) => a + (d.rainMm > 0 ? d.rainMm : 0), 0)
  const dustDays = daily.filter(d => (d.alertKinds || []).includes('sandstorm')).length
  return {
    flyableToday,
    cleanToday,
    avgFlyable,
    rainDays,
    rainMmTotal,
    dustDays,
    badStart: badHours ? badStart : null,
    badHours,
    startTs: windows[0]?.ts || series.asOf || ''
  }
}

/** 规划摘要一行文案（调度测算 / 驾驶舱共用） */
export function planningBadge(summary) {
  if (!summary || summary.avgFlyable == null) return '气象数据不可用，仍按手填假设测算'
  const bits = [`未来 5 天日均可飞 ${summary.avgFlyable.toFixed(1)} h`]
  if (summary.rainDays) bits.push(`${summary.rainDays} 天降雨（合计 ${summary.rainMmTotal} mm）`)
  if (summary.dustDays) bits.push(`${summary.dustDays} 天沙尘`)
  bits.push(summary.badHours ? `未来 ${summary.badHours} h 不可作业` : '预报期内全程可作业')
  return bits.join(' · ')
}
