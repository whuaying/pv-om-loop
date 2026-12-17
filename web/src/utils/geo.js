/**
 * 场地坐标换算与投影：局部东、北、上米制（ENU）↔ WGS84 经纬度。
 *
 * 等距小角度近似（场地约 1 km 尺度），与 teamkit/gis/provider.py 的正向换算同口径：
 * lon = lon0 + E / (111320 × cos(lat0))，lat = lat0 + N / 111320。
 * 场地坐标来自 teamkit/shared/site.json（公开参考区原点 109°E / 40°N，非企业授权位置）。
 * 纯函数模块，不依赖 Vue，可在 Node 中直接测试（web/test/geo.test.mjs）。
 */

const M_PER_DEG_LAT = 111320

/** ENU 米制 [E, N, (U)] → WGS84 [lon, lat] */
export function enuToLonLat(enu, originLonLat) {
  const [lon0, lat0] = originLonLat
  const [e, n] = enu
  return [
    lon0 + e / (M_PER_DEG_LAT * Math.cos((lat0 * Math.PI) / 180)),
    lat0 + n / M_PER_DEG_LAT
  ]
}

/** WGS84 [lon, lat] → ENU 米制 [E, N] */
export function lonLatToEnu([lon, lat], originLonLat) {
  const [lon0, lat0] = originLonLat
  const rad = (lat0 * Math.PI) / 180
  return [
    (lon - lon0) * M_PER_DEG_LAT * Math.cos(rad),
    (lat - lat0) * M_PER_DEG_LAT
  ]
}

/**
 * 场地米制投影：把 ENU 米制包围盒（方阵 + 机巢）等比例缩放到画布，北向上（Y 翻转）。
 * @returns {project, scale, minX, minY, maxX, maxY, offX, offY} | null
 *   project([E, N]) → [x, y]（画布像素）；scale 为像素/米。
 */
export function siteProjection(arrays = [], fleet = [], canvasW = 820, canvasH = 470, pad = 46) {
  const pts = [
    ...arrays.flatMap(a => {
      const [cx, cy] = a.center
      const [w, h] = a.sizeM
      return [[cx - w / 2, cy - h / 2], [cx + w / 2, cy + h / 2]]
    }),
    ...fleet.map(d => [d.dock[0], d.dock[1]])
  ]
  if (!pts.length || canvasW <= pad * 2 || canvasH <= pad * 2) return null
  const xs = pts.map(p => p[0])
  const ys = pts.map(p => p[1])
  const minX = Math.min(...xs)
  const maxX = Math.max(...xs)
  const minY = Math.min(...ys)
  const maxY = Math.max(...ys)
  const spanX = maxX - minX
  const spanY = maxY - minY
  const w = canvasW - pad * 2
  const h = canvasH - pad * 2
  const scale = Math.min(spanX > 0 ? w / spanX : Infinity, spanY > 0 ? h / spanY : Infinity)
  if (!Number.isFinite(scale)) return null
  const offX = pad + (w - spanX * scale) / 2
  const offY = pad + (h - spanY * scale) / 2
  const project = ([e, n]) => [offX + (e - minX) * scale, offY + (maxY - n) * scale]
  return { project, scale, minX, minY, maxX, maxY, offX, offY }
}

/** 投影逆变换：画布像素 [x, y] → ENU 米制 [E, N]（用于鼠标坐标读数） */
export function projectToEnu([x, y], proj) {
  if (!proj) return null
  return [
    proj.minX + (x - proj.offX) / proj.scale,
    proj.maxY - (y - proj.offY) / proj.scale
  ]
}

/**
 * 场区范围环：方阵与机巢包围盒外扩 padM 米的闭合 ENU 矩形环（5 点首尾相接）。
 * 用于导出 GeoJSON 或绘制测绘边界示意。
 */
export function siteExtentRing(arrays = [], fleet = [], padM = 30) {
  const pts = [
    ...arrays.flatMap(a => {
      const [cx, cy] = a.center
      const [w, h] = a.sizeM
      return [[cx - w / 2, cy - h / 2], [cx + w / 2, cy + h / 2]]
    }),
    ...fleet.map(d => [d.dock[0], d.dock[1]])
  ]
  if (!pts.length) return null
  const xs = pts.map(p => p[0])
  const ys = pts.map(p => p[1])
  const minX = Math.min(...xs) - padM
  const maxX = Math.max(...xs) + padM
  const minY = Math.min(...ys) - padM
  const maxY = Math.max(...ys) + padM
  return [[minX, minY], [maxX, minY], [maxX, maxY], [minX, maxY], [minX, minY]]
}

/** 场区范围环 → WGS84 GeoJSON Polygon（供导出） */
export function siteExtentGeoJson(arrays, fleet, originLonLat, padM = 30) {
  const ring = siteExtentRing(arrays, fleet, padM)
  if (!ring) return null
  return {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        properties: { name: '场区范围（示意，外扩 30 m）', source: 'site.json 公开参考区' },
        geometry: { type: 'Polygon', coordinates: [ring.map(p => enuToLonLat(p, originLonLat))] }
      }
    ]
  }
}
