// 运行：node --test web/test/
// 纯计算模块回归：清洗决策、调度测算、降本增效。算法与旧版 frontend/*.js 逐位一致。
import test from 'node:test'
import assert from 'node:assert/strict'
import { calculateCleaning, CLEANING_DEFAULTS, CLEANING_FIELDS, findTariffPrice, defaultTariffSelection } from '../src/utils/cleaning.js'
import { calculateLab, labParams, labRoute, summarizeLab } from '../src/utils/lab.js'
import { computeValue, VALUE_PARAMS } from '../src/utils/valueLab.js'

function cleaningState() {
  const s = { arrays: ['A01', 'A05', 'A06'].map(id => ({ id, stringCount: 2 })), strings: [], dustAreas: ['A05', 'A06'], station: { weather: { irradiance: 800 } }, workOrders: [], scenario: { dust: true } }
  for (const a of s.arrays) for (let i = 0; i < 2; i++) s.strings.push({ arrayId: a.id, status: a.id === 'A01' ? 'normal' : 'warning', power: a.id === 'A01' ? 5 : a.id === 'A05' ? 3 : 4, baseCurrent: 8, temperature: 45 })
  return s
}
const calc = (s, extra = {}, ctx = null) => calculateCleaning(s, { ...CLEANING_DEFAULTS, ...extra }, ctx)

test('cleaning: defaults derive from field table', () => {
  assert.deepEqual(Object.keys(CLEANING_DEFAULTS), CLEANING_FIELDS.map(([k]) => k))
  assert.equal(CLEANING_DEFAULTS.days, 5)
})

test('cleaning: verified tariff selector reads standard, TOU and 1.5x rows only', () => {
  const tariff = {
    verified: true,
    usageTypes: ['工商业用电（单一制）', '工商业用电（两部制）'],
    voltageLevels: ['1~10(20)千伏', '110千伏'],
    rows: [
      { usageType: '工商业用电（两部制）', voltageLevel: '110千伏', energyPriceCnyPerKwh: 0.409225, peakCnyPerKwh: 0.615265, valleyCnyPerKwh: 0.251665 }
    ],
    onePointFiveRows: [
      { usageType: '工商业用电（两部制）', voltageLevel: '110千伏', energyPriceCnyPerKwh: 0.560725, peakCnyPerKwh: 0.869785, valleyCnyPerKwh: 0.324385 }
    ]
  }
  const sel = { usageType: tariff.usageTypes[1], voltageLevel: '110千伏' }
  assert.equal(findTariffPrice(tariff, { ...sel, period: 'energy' }), 0.409225)
  assert.equal(findTariffPrice(tariff, { ...sel, period: 'peak' }), 0.615265)
  assert.equal(findTariffPrice(tariff, { ...sel, period: 'valley', highEnergy: true }), 0.324385)
  assert.equal(findTariffPrice({ ...tariff, verified: false }, sel), null)
  assert.equal(findTariffPrice(tariff, { ...sel, voltageLevel: '35千伏' }), null)
  assert.deepEqual(defaultTariffSelection(tariff), {
    tariffId: '', usageType: tariff.usageTypes[1], voltageLevel: '110千伏', period: 'energy', highEnergy: false
  })
})

test('cleaning: picks positive-margin dust areas and saves water versus washing everything', () => {
  const s = cleaningState()
  assert.equal(calc(s, { days: 1 }).best.selected.length, 1)
  const sample = calc(s, { days: 2 })
  assert.equal(sample.best.selected.length, 2)
  assert.equal(sample.best.spend, 2 * (280 + 200 + 5 * 6 + 70) + 120)
  assert.equal(sample.best.water, 10)
  assert.equal(sample.full.water - sample.best.water, 5)
  assert.equal(sample.best.selected[0].id, 'A05')
})

test('cleaning: defers when cost, price or free rain removes the benefit', () => {
  const s = cleaningState()
  assert.equal(calc(s, { transport: 1e6 }).best.day, null)
  assert.equal(calc(s, { price: 0 }).best.day, null)
  assert.equal(calc(s, { rainDay: 1, rinse: 100 }).best.day, null)
  assert.equal(calc(s, { rainDay: 1, rinse: 100, dust: 10 }).best.day, 2)
  assert.ok(calc(s, { dust: 0 }).best.kwh > calc(s, { dust: 1 }).best.kwh)
})

test('cleaning: never assumes sunny weather for uncovered or boundary-crossing windows', () => {
  const s = cleaningState()
  const ctx = { asOf: '2026-12-16T00:00Z', forecast: { fetchedAt: '2026-12-15T23:00Z', windows: [{ start: '2026-12-16T00:00Z', end: '2026-12-16T12:00Z', rainMm: 10 }] } }
  assert.equal(calc(s, { rinse: 100 }, ctx).best.day, null)
  assert.equal(calc(s, {}, ctx).weather[0].source, '部分覆盖')
  assert.equal(calc(s, {}, ctx).weather[1].mm, null)
})

test('cleaning: uses verified wash efficiency and blocks on faults or missing irradiance', () => {
  const s = cleaningState()
  s.workOrders.push({ kind: 'dust', status: '已关闭', verifyPassed: true, code: 'W1', closedAt: '2026-12-15', recoveryMetrics: { washSample: { A05: { efficiency: 0 } } } })
  assert.deepEqual(calc(s).best.selected.map(x => x.id), ['A06'])
  s.arrays[2].status = 'fault'
  assert.equal(calc(s).best.day, null)
  s.station.weather.irradiance = 0
  assert.equal(calc(s).eligible.length, 0)
})

test('lab: default assumptions reproduce the legacy capacity study', () => {
  const p = labParams({}, 120)
  const rows = calculateLab(p, 0, { fuse: false, dust: false })
  assert.deepEqual(rows.map(r => r.name), ['全人工', '无人机普查', '普查 + 定点复核'])
  const round = v => Math.round(v * 100) / 100
  assert.deepEqual(rows.map(r => round(r.cost)), [17560, 5095.75, 4789.75])
  assert.deepEqual(rows.map(r => r.days), [9, 3, 3])
  assert.deepEqual(rows.map(r => r.sorties), [0, 60, 60])
  assert.deepEqual(rows.map(r => r.flightMinutes), [0, 1125, 819])
  assert.ok(rows.every(r => r.done === 60 && r.missed.length === 0))
  const summary = summarizeLab(rows, p)
  assert.equal(summary.best.name, '普查 + 定点复核')
  assert.equal(round(summary.saving), 72.72)
  assert.equal(round(summary.payback), 0.36)
})

test('lab: blocked roads leave uncovered areas and no comparable plan', () => {
  const p = labParams({}, 120)
  const rows = calculateLab(p, 2, {})
  assert.ok(rows.every(r => r.missed.length > 0))
  assert.equal(summarizeLab(rows, p).comparable, false)
  assert.equal(summarizeLab(rows, p).best, undefined)
  const detour = calculateLab(labParams({ offline: 1 }, 120), 1, {})[2]
  assert.equal(detour.days, 5)
})

test('lab: route text follows the road state', () => {
  assert.deepEqual(labRoute(0), { distanceM: 1260, etaMin: 18, route: '运维营地 → 砂石主路 → A03 检修通道' })
  assert.deepEqual(labRoute(1, true), { distanceM: 2780, etaMin: 40, route: '运维营地 → 北侧硬化绕行道 → A05/A06 清洁通道' })
  assert.equal(labRoute(2).route, '道路中断 · 等待人工确认')
})

test('value: annual net saving and payback', () => {
  const r = computeValue(VALUE_PARAMS)
  assert.equal(r.base, 24 * 50 + 100 * 2)
  assert.equal(r.cost, 8 * 50 + 40 * 2 + 4 * 30 + 80 * 1)
  assert.equal(r.annual, (r.base - r.cost) * 24 - 6000)
  assert.equal(r.payback, 60000 / r.annual)
  assert.deepEqual(r.rows.map(x => x.label), ['保守 +20%', '基准', '乐观 −20%'])
  const zero = computeValue(VALUE_PARAMS.map(([n, v], i) => [n, (i === 2 || i === 5) ? 0 : v]))
  assert.equal(zero.payback, null)
})

test('zone resource bounds and shared trip cost',()=>{
  const s=cleaningState()
  for(const settings of [{waterLimit:5},{minutes:50,shift:90,crews:1,machines:3},{minutes:60,shift:60,crews:3,machines:1}]){
    const r=calc(s,settings)
    assert.deepEqual(r.best.selected.map(x=>x.id),['A05'])
    assert.equal(r.full.feasible,false)
  }
  assert.equal(calc(s,{waterLimit:0}).best.day,null)
  assert.equal(calc(s,{road:2}).best.day,null)
  assert.equal(calc(s,{machines:0}).best.day,null)
  assert.equal(calc(s,{road:1}).best.spend,1160+120*1.84)
  s.scenario.dirty=['A06']
  assert.deepEqual(calc(s).best.selected.map(x=>x.id),['A06'])
  s.workOrders.push({zone:'A06',kind:'dust',status:'处理中'})
  assert.equal(calc(s).best.day,null)
})
