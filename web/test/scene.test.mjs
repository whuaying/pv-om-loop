import { test } from 'node:test'
import assert from 'node:assert/strict'
import { pose, droneStates, makespan } from '../src/scene/geometry.js'

// 与 teamkit/examples/plan.json 的 J01 航线同构（60 秒往返，悬停 30 m）
const route = {
  jobId: 'J01',
  droneId: 'U01',
  arrayId: 'A03',
  startSec: 0,
  endSec: 60,
  points: [
    { tSec: 0, enu: [0, 0, 0] },
    { tSec: 5, enu: [0, 0, 30] },
    { tSec: 25, enu: [500, 100, 30] },
    { tSec: 35, enu: [500, 100, 30] },
    { tSec: 55, enu: [0, 0, 30] },
    { tSec: 60, enu: [0, 0, 0] }
  ]
}

test('pose 与 teamkit 合同一致：中点插值、终点点位、xyz=[E,U,−N]', () => {
  const mid = pose(route, 15) // t=15：5→25 线段中点
  assert.deepEqual(mid.enu, [250, 50, 30])
  assert.deepEqual(mid.xyz, [250, 30, -50])
  const end = pose(route, 60)
  assert.deepEqual(end.enu, [0, 0, 0], '返航点与起飞点一致')
  const before = pose(route, -5)
  assert.deepEqual(before.enu, [0, 0, 0])
  assert.ok(Number.isFinite(pose(route, 100).enu[0]))
})

test('droneStates 起飞窗口与待命', () => {
  const states = droneStates([route], 20)
  assert.equal(states[0].active, true)
  assert.equal(states[0].droneId, 'U01')
  const done = droneStates([route], 70)
  assert.equal(done[0].active, false)
  assert.deepEqual(done[0].enu, [0, 0, 0]) // 完成后停在起点
})

test('makespan 取最晚结束时刻', () => {
  assert.equal(makespan([route, { ...route, endSec: 90 }]), 90)
  assert.equal(makespan([]), 0)
})
