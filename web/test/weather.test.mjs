import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  PROCESS_KINDS,
  windLevel,
  wmoText,
  holdSummary,
  dailyRows,
  alertTag,
  sourceLine,
  mobileWeatherLine,
  mobileWorkStatus,
  planningSummary,
  planningBadge
} from '../src/utils/weather.js'

test('windLevel 蒲福风级边界', () => {
  assert.equal(windLevel(0), '0 级 无风')
  assert.equal(windLevel(7.9), '4 级 和风')
  assert.equal(windLevel(8.1), '5 级 清劲风')
  assert.equal(windLevel(13.0), '6 级 强风')
  assert.equal(windLevel(12), '6 级 强风') // 无人机阵风门槛附近
  assert.equal(windLevel(27), '10 级 狂风')
  assert.equal(windLevel(30), '11 级 暴风')
  assert.equal(windLevel(null), '—')
  assert.equal(windLevel(undefined), '—')
})

test('wmoText 天气码', () => {
  assert.equal(wmoText(0), '晴')
  assert.equal(wmoText(61), '小雨')
  assert.equal(wmoText(73), '中雪')
  assert.equal(wmoText(999), '—')
})

test('holdSummary 作业窗口摘要', () => {
  const ok = holdSummary({ flight: { hold: false }, cleaning: { hold: false } })
  assert.deepEqual(ok, { flight: '可作业', cleaning: '可作业' })
  const held = holdSummary({
    flight: { hold: true, reasons: ['阵风 15 m/s 超上限 12'] },
    cleaning: { hold: true, reasons: ['降水 2 mm/h，不宜清洁作业'] }
  })
  assert.match(held.flight, /暂缓 · 阵风/)
  assert.match(held.cleaning, /降水/)
})

test('dailyRows 逐日预报行', () => {
  const rows = dailyRows([
    { date: '12-16', weekday: '周三', tminC: -12.4, tmaxC: 3.6, rainMm: 0, windMaxMs: 4.2, condition: '晴' },
    { date: '12-17', weekday: '周四', tminC: -8, tmaxC: 2, rainMm: 5.2, windMaxMs: 6.1, condition: '小雨' }
  ])
  assert.equal(rows[0].rain, '—')
  assert.equal(rows[1].rain, '5.2 mm')
  assert.match(rows[0].range, /-12 ~ 4 ℃/)
})

test('alertTag 预警颜色映射', () => {
  assert.equal(alertTag('蓝'), 'info')
  assert.equal(alertTag('黄'), 'warning')
  assert.equal(alertTag('橙'), 'danger')
  assert.equal(alertTag('红'), 'danger')
  assert.equal(alertTag('未知'), 'info')
})

test('sourceLine 数据源署名', () => {
  assert.match(sourceLine({ source: 'ec', model: 'ecmwf_ifs', issuedAt: '2026-12-16T06:00:00Z' }), /ECMWF ecmwf_ifs.*Open-Meteo/)
  assert.match(sourceLine({ source: 'sim', status: 'ok' }), /模拟气象站/)
  assert.match(sourceLine({ source: 'sim', status: 'fallback' }), /显式回退/)
})

test('PROCESS_KINDS 覆盖五种注入过程', () => {
  const values = PROCESS_KINDS.map(p => p.value)
  assert.deepEqual(values, ['sandstorm', 'gale', 'rain', 'heatwave', 'coldwave'])
  for (const p of PROCESS_KINDS) {
    assert.ok(p.label)
    assert.ok(p.desc)
  }
})

test('mobileWeatherLine 移动端天气一行文案', () => {
  assert.equal(mobileWeatherLine({}), '气象数据加载中…')
  const line = mobileWeatherLine({ condition: '晴', temperature: -11.2, windSpeed: 3.2, irradiance: 0 })
  assert.match(line, /晴/)
  assert.match(line, /-11℃/)
  assert.match(line, /风 3\.2 m\/s/)
  assert.match(line, /辐照 0 W\/m²/)
})

test('mobileWorkStatus 作业状态与最严预警', () => {
  const clear = mobileWorkStatus({ operational: { flight: { hold: false }, cleaning: { hold: false } }, alerts: [] })
  assert.equal(clear.flightOk, true)
  assert.equal(clear.cleaningOk, true)
  assert.equal(clear.worst, '')
  const held = mobileWorkStatus({
    operational: { flight: { hold: true, reasons: ['x'] }, cleaning: { hold: true, reasons: ['y'] } },
    alerts: [{ color: '黄', title: '大风黄色预警' }, { color: '橙', title: '沙尘暴橙色预警' }]
  })
  assert.equal(held.flightOk, false)
  assert.equal(held.cleaningOk, false)
  assert.equal(held.worst, '沙尘暴橙色预警') // 黄色不提示，取最严的橙
})

test('planningSummary 规划口径汇总', () => {
  const series = {
    operational: {
      windows24: Array.from({ length: 24 }, (_, i) => ({ flightOk: i > 4 && i < 18, cleaningOk: i > 3 && i < 19 })),
      hours120: Array.from({ length: 120 }, (_, i) => i < 10 ? false : true)
    },
    daily: [
      { flyableHours: 12, rainMm: 5.2, alertKinds: ['rain'] },
      { flyableHours: 10, rainMm: 0, alertKinds: [] },
      { flyableHours: 8, rainMm: 3, alertKinds: ['sandstorm'] }
    ]
  }
  const s = planningSummary(series)
  assert.equal(s.flyableToday, 13) // 5..17 共 13 小时
  assert.equal(s.cleanToday, 15)
  assert.equal(s.avgFlyable, 10) // (12+10+8)/3
  assert.equal(s.rainDays, 2)
  assert.equal(s.rainMmTotal, 8.2)
  assert.equal(s.dustDays, 1)
  assert.equal(s.badStart, 0)
  assert.equal(s.badHours, 10)
  // fixture 未带 ts 字段时 startTs 允许为空串
  assert.equal(s.startTs, '')
})

test('planningSummary 空数据与全绿', () => {
  const empty = planningSummary({})
  assert.equal(empty.avgFlyable, null)
  assert.equal(empty.badHours, 0)
  const allOk = planningSummary({ operational: { windows24: Array.from({ length: 24 }, () => ({ flightOk: true, cleaningOk: true })), hours120: Array(120).fill(true) } })
  assert.equal(allOk.badStart, null)
  assert.equal(allOk.badHours, 0)
  assert.equal(allOk.flyableToday, 24)
})

test('planningBadge 文案', () => {
  assert.match(planningBadge(null), /不可用/)
  assert.match(planningBadge({ avgFlyable: 9.5, rainDays: 1, rainMmTotal: 5.2, dustDays: 0, badHours: 0 }), /9\.5 h/)
  assert.match(planningBadge({ avgFlyable: 9.5, rainDays: 1, rainMmTotal: 5.2, dustDays: 1, badHours: 6 }), /6 h 不可作业/)
})
