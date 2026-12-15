// 两份清洗模型的行为对齐回归：旧版前端 frontend/cleaning.js（CJS）与新版前端 web/src/utils/cleaning.js（ESM）。
// 运行：cd web && npm test。任一方单独修改后这里必须仍然通过；不一致就说明另一份要同步。
import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { CLEANING_FIELDS, CLEANING_DEFAULTS, calculateCleaning } from '../src/utils/cleaning.js'

const require = createRequire(import.meta.url)
const legacy = require('../../frontend/cleaning.js')

const state = () => {
  const s = {
    arrays: ['A01', 'A02', 'A05', 'A06'].map(id => ({ id, stringCount: 2 })),
    strings: [], dustAreas: ['A05', 'A06'],
    station: { weather: { irradiance: 800 } }, workOrders: [], scenario: { dust: true },
  }
  for (const a of s.arrays) for (let i = 0; i < 2; i++) {
    s.strings.push({
      arrayId: a.id, status: a.id === 'A05' ? 'warning' : 'normal',
      power: a.id === 'A05' ? 3 : a.id === 'A06' ? 4 : 5, baseCurrent: 8, temperature: 45,
    })
  }
  return s
}
const ctx = {
  asOf: '2026-12-16T00:00:00Z',
  forecast: { fetchedAt: '2026-12-15T23:00:00Z', windows: [{ start: '2026-12-16T00:00:00Z', end: '2026-12-16T18:00:00Z', rainMm: 0 }] },
}

const legacyRun = (extra = {}, history = true) => legacy.calculate(
  state(), { ...Object.fromEntries(legacy.fields.map(([k, , v]) => [k, v])), ...extra }, ctx, history)
const webRun = (extra = {}, history = true) => calculateCleaning(state(), { ...CLEANING_DEFAULTS, ...extra }, ctx, history)

const shape = r => ({
  day: r.best.day,
  selected: r.best.selected.map(x => x.id).join('+'),
  kwh: +r.best.kwh.toFixed(4), net: +r.best.net.toFixed(4), spend: r.best.spend, water: r.best.water,
  fullSpend: r.full.spend, fullWater: r.full.water,
  eligible: r.eligible.length, rows: r.rows.length,
  plans: r.plans.map(p => +p.net.toFixed(4)),
  weather: r.weather.map(w => [w.mm, w.source]),
})

test('cleaning parity: 字段表与默认值一致', () => {
  assert.deepEqual(legacy.fields.map(([k]) => k), CLEANING_FIELDS.map(([k]) => k))
  assert.deepEqual(Object.fromEntries(legacy.fields.map(([k, , v]) => [k, v])), CLEANING_DEFAULTS)
})

for (const [name, extra, history] of [
  ['默认参数', {}, true],
  ['长周期 10 天', { days: 10 }, true],
  ['第 1 天人工降雨 12mm', { rainDay: 1, rain: 12 }, true],
  ['运输费极高 → 暂缓', { transport: 1e6 }, true],
  ['再积灰 2%/天', { dust: 2 }, true],
  ['恢复率 60%', { eff: 60 }, true],
  ['电价 0.5', { price: 0.5 }, true],
  ['人工 2000 元/区', { labor: 2000 }, true],
  ['忽略历史清洗效果', {}, false],
]) {
  test(`cleaning parity: ${name}`, () => {
    assert.deepEqual(shape(webRun(extra, history)), shape(legacyRun(extra, history)))
  })
}

test('cleaning parity: 无积灰告警时都建议不洗', () => {
  const s = state()
  s.scenario.dust = false
  assert.deepEqual(
    shape(calculateCleaning(s, CLEANING_DEFAULTS, ctx, true)),
    shape(legacy.calculate(s, Object.fromEntries(legacy.fields.map(([k, , v]) => [k, v])), ctx, true)),
  )
})