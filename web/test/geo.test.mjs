import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  enuToLonLat,
  lonLatToEnu,
  siteProjection,
  projectToEnu,
  siteExtentRing,
  siteExtentGeoJson
} from '../src/utils/geo.js'

const ORIGIN = [109, 40]
const ARRAYS = [
  { center: [100, 100, 0], sizeM: [150, 100] },
  { center: [500, 260, 0], sizeM: [150, 100] }
]
const FLEET = [
  { dock: [0, 0, 0] },
  { dock: [600, 0, 0] }
]

test('ENU ↔ WGS84 往返一致', () => {
  const [lon, lat] = enuToLonLat([600, 310], ORIGIN)
  const [e, n] = lonLatToEnu([lon, lat], ORIGIN)
  assert.ok(Math.abs(e - 600) < 1e-6)
  assert.ok(Math.abs(n - 310) < 1e-6)
  // 600 m 向东 ≈ 0.007°（40°N 处 cos≈0.766）
  assert.ok(Math.abs(lon - 109 - 600 / (111320 * Math.cos((40 * Math.PI) / 180))) < 1e-9)
})

test('siteProjection 等比例、北向上', () => {
  const proj = siteProjection(ARRAYS, FLEET, 820, 470)
  assert.ok(proj)
  const pNE = proj.project([575, 310])   // 东北角
  const pSW = proj.project([-30, -30])   // 西南角（含机巢外框）
  const pNW = proj.project([-30, 310])
  // 等比例：米→像素系数两轴一致（包围盒两轴都未超限时按短轴缩放，但仍等比）
  const dx = pNE[0] - pSW[0]
  const dy = pSW[1] - pNE[1]
  // E 跨度 605 m、N 跨度 340 m；画布可用 728×378 → E 轴受限
  assert.ok(Math.abs(dx / 605 - dy / 340) < 1e-9, '等比例缩放')
  // 北向上：N 更大的点 y 更小
  assert.ok(pNW[1] < pSW[1])
  // 逆变换往返
  const [e, n] = projectToEnu(pNE, proj)
  assert.ok(Math.abs(e - 575) < 1e-6)
  assert.ok(Math.abs(n - 310) < 1e-6)
})

test('siteProjection 空数据与异常画布', () => {
  assert.equal(siteProjection([], [], 820, 470), null)
  assert.equal(siteProjection(ARRAYS, FLEET, 50, 470), null)
})

test('siteExtentRing 闭合且外扩', () => {
  const ring = siteExtentRing(ARRAYS, FLEET, 30)
  assert.equal(ring.length, 5)
  assert.deepEqual(ring[0], ring[ring.length - 1])
  // 环覆盖机巢 [0,0]（外扩后 min ≤ -30）
  assert.ok(ring[0][0] <= -30 && ring[0][1] <= -30)
})

test('siteExtentGeoJson 输出 WGS84 多边形', () => {
  const geo = siteExtentGeoJson(ARRAYS, FLEET, ORIGIN)
  assert.equal(geo.type, 'FeatureCollection')
  const poly = geo.features[0].geometry
  assert.equal(poly.type, 'Polygon')
  const ring = poly.coordinates[0]
  assert.equal(ring.length, 5)
  assert.deepEqual(ring[0], ring[ring.length - 1])
  for (const [lon, lat] of ring) {
    assert.ok(lon > 108.9 && lon < 109.1)
    assert.ok(lat > 39.9 && lat < 40.1)
  }
})
