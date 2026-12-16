<template>
  <div class="app-container pv-page">
    <pv-page-header
      title="GIS 数字孪生与移动导航"
      description="方阵按场地米制坐标等比投影（公开参考区，非测绘数据）；缺陷坐标、机巢航线、道路软基区和现场导航一张图，可替换天地图/Cesium。"
    >
      <template #actions>
        <el-button v-hasPermi="['sim:trigger']" type="warning" @click="station.trigger('fuse')">注入故障并上图</el-button>
        <el-button v-hasPermi="['mission:create']" type="primary" @click="station.createMission('inspect', isDust ? 'A05-A06' : station.targetArray)">
          派发复核航线
        </el-button>
      </template>
    </pv-page-header>

    <div class="pv-grid">
      <!-- 场区 GIS 态势：与旧版 gisMap 相同的示意图层与坐标 -->
      <pv-panel-card class="pv-col-8 gis-map-card" :class="{ 'pv-map-expanded': station.bigMap }" title="场区 GIS 态势" tag="GeoJSON/SVG 示意 · 支持 WMS/3D Tiles 替换">
        <template #extra>
          <el-button size="small" @click="station.bigMap = !station.bigMap">{{ station.bigMap ? '退出全屏' : '放大地图' }}</el-button>
        </template>

        <div class="pv-map-scroll">
          <svg
            v-if="map"
            class="pv-gis-svg"
            viewBox="0 0 820 470"
            preserveAspectRatio="xMidYMid meet"
            role="img"
            aria-label="场区 GIS 态势示意图"
            @mousemove="onMapMove"
            @mouseleave="onMapLeave"
          >
            <defs>
              <pattern id="pvSand" width="30" height="30" patternUnits="userSpaceOnUse">
                <circle cx="4" cy="5" r="1.1" fill="rgba(220,190,140,.18)" />
              </pattern>
              <radialGradient id="pvHeat">
                <stop offset="0%" stop-color="rgba(239,68,68,.72)" />
                <stop offset="55%" stop-color="rgba(249,115,22,.28)" />
                <stop offset="100%" stop-color="rgba(239,68,68,0)" />
              </radialGradient>
            </defs>

            <rect width="820" height="470" fill="url(#pvSand)" />

            <!-- 地形/沙地纹理 -->
            <template v-if="station.gisLayers.terrain">
              <path class="terrain-a" d="M-20,390 C120,330 210,430 360,372 S650,318 850,382" />
              <path class="terrain-b" d="M-10,92 C150,52 260,128 410,88 S675,42 835,96" />
            </template>

            <!-- 电子围栏/软基区 -->
            <template v-if="station.gisLayers.fence">
              <ellipse class="fence-danger" cx="170" cy="392" rx="118" ry="34" />
              <text class="fence-text" x="92" y="397">软基/禁入风险区</text>
              <ellipse class="fence-warn" cx="610" cy="410" rx="130" ry="28" />
            </template>

            <!-- 检修道路与线缆 -->
            <template v-if="station.gisLayers.roads">
              <path class="road-main" d="M30,430 C170,390 245,420 350,382 S575,330 790,350" />
              <path class="road-dash" d="M30,430 C170,390 245,420 350,382 S575,330 790,350" />
              <path class="road-cable" d="M382,70 L382,430" />
            </template>

            <!-- 方阵：按场地米制坐标等比投影（site.json），遥感 NDVI 可用时按偏差着色；点击跳转方阵监控 -->
            <g v-for="a in layout.cells" :key="a.id" style="cursor: pointer" @click="station.openZone(a.id)">
              <rect
                class="zone"
                :class="'zone-' + a.status"
                :x="a.x" :y="a.y" :width="a.w" :height="a.h"
                rx="10"
                :fill="station.gisLayers.ndvi ? ndviFill(a.id, undefined) : undefined"
              />
              <text class="zone-code" :x="a.x + 12" :y="a.y + 24">{{ a.code }}</text>
              <text class="zone-meta" :x="a.x + 12" :y="a.y + 42">{{ a.stringCount }} 串 · {{ statusName(a.status) }}</text>
              <template v-for="r in 5" :key="a.id + '-r' + r">
                <rect
                  v-for="c in 3"
                  :key="a.id + '-r' + r + '-c' + c"
                  class="cell"
                  :class="{ 'cell-hot': a.id === map.targetId && a.status === 'fault' && r === 3 && c === 2 }"
                  :x="a.x + a.w * 0.08 + (c - 1) * a.w * 0.28"
                  :y="a.y + a.h * 0.42 + (r - 1) * a.h * 0.1"
                  :width="a.w * 0.2"
                  :height="Math.max(5, a.h * 0.055)"
                  rx="1.5"
                />
              </template>
            </g>

            <!-- 导入的 GeoJSON 叠加层：点/线/面按经纬度包围盒投影 -->
            <g class="geojson-layer">
              <template v-for="(f, i) in map.overlay" :key="'geo-' + i">
                <circle v-if="f.type === 'Point'" class="geo-point" :cx="f.x" :cy="f.y" r="5" />
                <path v-else-if="f.type === 'LineString'" class="geo-line" :d="f.d" />
                <template v-else>
                  <path v-for="(d, j) in f.rings" :key="'geo-' + i + '-' + j" class="geo-ring" :d="d" />
                </template>
              </template>
            </g>

            <!-- 巡检/导航航线（黄线：地面路线随道路状态；青线：无人机航线与机器人位置） -->
            <polyline v-if="station.gisLayers.route && station.road !== 2" class="nav-route-line" :points="map.routePoints" />

            <!-- 缺陷热力 -->
            <template v-if="station.gisLayers.heat && map.isDust">
              <ellipse v-for="(e, i) in map.dustAreas" :key="'dust-' + i" fill="url(#pvHeat)" :cx="e.cx" :cy="e.cy" rx="92" ry="58" />
            </template>
            <template v-else-if="station.gisLayers.heat && (map.faultString || map.defect)">
              <circle fill="url(#pvHeat)" :cx="map.tx + 72" :cy="map.ty + 78" r="58" />
              <circle class="pv-gis-pulse pulse-dot" :cx="map.tx + 72" :cy="map.ty + 78" r="10" />
            </template>
            <g v-if="station.gisLayers.heat && map.defect">
              <rect class="heat-label-bg" :x="map.labelX" :y="map.labelY - 17" :width="map.labelW" height="24" rx="7" />
              <text class="heat-label" :x="map.labelX + 9" :y="map.labelY"><title>{{ map.heatLabel }}</title>{{ map.heatLabel }}</text>
            </g>

            <template v-if="station.gisLayers.route">
              <path class="nav-drone-line" :d="`M690,365 Q${(map.dx + map.tx) / 2},${Math.min(map.dy, map.ty) - 58} ${map.tx + 72},${map.ty + 78}`" />
              <circle class="nav-drone-dot" :cx="map.dx" :cy="map.dy" r="6" />
            </template>

            <!-- 机巢（米制模式取 site.json 真实位置）/ 升压站 / 班组 -->
            <template v-if="station.gisLayers.devices">
              <template v-if="layout.mode === 'metric' && layout.docks?.length">
                <g v-for="d in layout.docks" :key="d.id">
                  <rect class="dev-nest" :x="d.xy[0] - 28" :y="d.xy[1] - 14" width="56" height="30" rx="8" />
                  <text class="dev-nest-text" :x="d.xy[0] - 20" :y="d.xy[1] + 6">{{ d.id }} 机巢</text>
                </g>
              </template>
              <template v-else>
                <g>
                  <rect class="dev-nest" x="650" y="330" width="76" height="46" rx="10" />
                  <text class="dev-nest-text" x="664" y="358">机巢02</text>
                </g>
              </template>
              <g>
                <rect class="dev-sub" x="322" y="392" width="112" height="34" rx="8" />
                <text class="dev-sub-text" x="338" y="414">升压站/机器人</text>
              </g>
              <g>
                <rect class="dev-team" x="70" y="410" width="82" height="28" rx="8" />
                <text class="dev-team-text" x="86" y="429">运维一班</text>
              </g>
            </template>
          </svg>
          <div v-if="cursorLonLat" class="geo-cursor">
            {{ cursorLonLat[0].toFixed(5) }}°E · {{ cursorLonLat[1].toFixed(5) }}°N
          </div>
        </div>

        <div class="pv-legend gis-legend">
          <span>正常方阵</span>
          <span class="warning">积灰·预警</span>
          <span class="fault">断路·热斑</span>
          <span class="nest">机巢·机器人</span>
          <span class="soft">软基·围栏风险</span>
        </div>
      </pv-panel-card>

      <!-- 右侧：移动导航 / 图层控制 / 复杂地形提示 -->
      <div class="pv-col-4 pv-stack">
        <pv-panel-card title="移动导航终点">
          <div class="asset-notice pv-note">{{ station.assetBook?.notice }}</div>
          <div class="nav-distance">{{ nav.distanceM ?? 1260 }}<small>m</small></div>
          <div class="pv-note nav-eta">预计 {{ nav.etaMin ?? 18 }} 分钟 · 车辆+步行</div>
          <div class="pv-kv nav-kv">
            <div class="pv-kv-key">路线</div>
            <div>{{ nav.route }}</div>
            <div class="pv-kv-key">坐标</div>
            <div v-if="navLonLat" class="pv-mono">{{ navLonLat[0].toFixed(5) }}°E · {{ navLonLat[1].toFixed(5) }}°N</div>
            <div v-else class="pv-note">{{ coordinateNote }}</div>
            <div class="pv-kv-key">设备/区域</div>
            <div>{{ deviceCode }}</div>
          </div>
          <el-button type="primary" class="nav-btn" @click="pushNavigation">推送至移动端导航</el-button>
          <el-button v-if="layout.mode === 'metric'" class="nav-btn" @click="exportExtent">导出场区范围 GeoJSON</el-button>
          <p class="pv-note">{{ coordinateNote }}</p>
        </pv-panel-card>

        <pv-panel-card v-if="remoteNdvi" title="遥感筛查 · NDVI" :tag="remoteNdvi.datetime?.slice(0, 10)">
          <div class="remote-grid">
            <div v-for="a in remoteNdvi.arrays" :key="a.arrayId" class="remote-row" :class="{ warn: a.review }">
              <b>{{ a.arrayId }}</b>
              <span class="pv-mono">{{ a.ndvi == null ? '—' : a.ndvi }}</span>
              <span class="pv-note">{{ (a.validFraction * 100).toFixed(0) }}% 有效</span>
              <el-tag v-if="a.review" size="small" type="warning" effect="light">复核</el-tag>
            </div>
          </div>
          <p class="pv-note">
            {{ remoteNdvi.sceneId }} · 云量 {{ remoteNdvi.cloudCover }}% · {{ remoteNdvi.scaleM }}m
            <template v-if="remoteNdvi.stale">· <b>影像已过期（{{ remoteNdvi.ageDays }} 天），仅保留底图</b></template>
          </p>
          <p class="pv-note">{{ remoteNdvi.reference }}。NDVI 仅作植被遮挡区域筛查，不能单独判定积灰或熔断。</p>
          <img v-if="remoteNdvi.overviewUrl" :src="remoteNdvi.overviewUrl" class="remote-thumb" alt="卫星真彩概览（伪彩示意）" />
          <p class="pv-note">{{ remoteNdvi.attribution }}</p>
        </pv-panel-card>

        <pv-panel-card title="图层控制">
          <div class="layer-list">
            <el-checkbox v-model="station.gisLayers.terrain" label="地形/沙地纹理" />
            <el-checkbox v-model="station.gisLayers.roads" label="检修道路与线缆" />
            <el-checkbox v-if="remoteNdvi" v-model="station.gisLayers.ndvi" label="遥感 NDVI 提示" />
            <el-checkbox v-model="station.gisLayers.heat" label="缺陷热力" />
            <el-checkbox v-model="station.gisLayers.route" label="巡检/导航航线" />
            <el-checkbox v-model="station.gisLayers.devices" label="机巢/机器人/升压站" />
            <el-checkbox v-model="station.gisLayers.fence" label="电子围栏/软基区" />
          </div>
          <el-upload
            v-hasPermi="['gis:import']"
            class="geo-upload"
            :auto-upload="false"
            :show-file-list="false"
            accept=".geojson,.json,application/geo+json"
            :on-change="onFile"
          >
            <el-button>导入 GeoJSON</el-button>
          </el-upload>
          <div class="pv-note geo-note">
            <template v-if="station.gis.geoJsonName">已导入：{{ station.gis.geoJsonName }}（{{ station.gis.geoJson?.features?.length || 0 }} 个要素）</template>
            <template v-else>支持点、线、面要素，按经纬度包围盒叠加到示意图。</template>
          </div>
        </pv-panel-card>

        <pv-panel-card title="复杂地形提示">
          <p class="pv-note">
            沙漠软基区不建议轨道机器人和重型巡检车直接进入；系统优先使用无人机面覆盖，地面人员按推荐硬化道路到达检修点，清洁机器人仅进入已确认承载通道。
          </p>
        </pv-panel-card>
      </div>
    </div>
  </div>
</template>

<script setup name="Gis">
import { ElMessage } from 'element-plus'
import useStationStore from '@/store/modules/station'
import { arrayCode } from '@/utils/format'
import { labRoute } from '@/utils/lab'
import { errorMessage } from '@/utils/request'
import { getContext } from '@/api/v1'
import { get } from '@/utils/request'
import { downloadJson } from '@/utils/download'
import { enuToLonLat, siteProjection, projectToEnu, siteExtentGeoJson } from '@/utils/geo'

const station = useStationStore()

const STATUS_NAMES = { normal: '正常', warning: '预警', fault: '故障' }
function statusName(status) {
  return STATUS_NAMES[status] || status
}

/* ---------- 场地米制投影：读取 /api/v1/context，不可用时回退像素网格 ---------- */
const siteCtx = ref(null)

async function loadSite() {
  try {
    const res = await getContext()
    siteCtx.value = res.data
  } catch {
    siteCtx.value = null
  }
}
onMounted(loadSite)
onActivated(loadSite)

// 统一布局：米制模式（真实等比）或像素模式（站点种子网格）；两组字段名一致（x/y/w/h）
const layout = computed(() => {
  const site = siteCtx.value?.site
  const proj = site ? siteProjection(site.arrays || [], site.fleet || [], 820, 470) : null
  if (proj && site?.arrays?.length) {
    const byId = new Map(site.arrays.map(a => [a.id, a]))
    const cells = station.arrays
      .map(a => {
        const s = byId.get(a.id)
        if (!s) return null
        const [x, y] = proj.project([s.center[0] - s.sizeM[0] / 2, s.center[1] + s.sizeM[1] / 2])
        const [x2, y2] = proj.project([s.center[0] + s.sizeM[0] / 2, s.center[1] - s.sizeM[1] / 2])
        return { ...a, x, y, w: x2 - x, h: y2 - y, enu: s.center }
      })
      .filter(Boolean)
    const docks = (site.fleet || []).map(d => ({ id: d.id, name: d.name || d.id, xy: proj.project([d.dock[0], d.dock[1]]), enu: d.dock }))
    return { mode: 'metric', cells, docks, proj, origin: site.originLonLat }
  }
  return { mode: 'pixel', cells: station.arrays, docks: null, proj: null, origin: null }
})

/** GeoJSON geometry 里展开全部 [x, y] 坐标（Point/LineString/Polygon/MultiPolygon 通用） */
function geoJsonCoords(geometry, out = []) {
  if (!geometry) return out
  const walk = v => {
    if (typeof v?.[0] === 'number' && typeof v?.[1] === 'number') out.push(v)
    else if (Array.isArray(v)) v.forEach(walk)
  }
  walk(geometry.coordinates)
  return out
}

/** GeoJSON 叠加层：按经纬度包围盒等比投影到 820×470，输出可直接渲染的图形描述（不做 HTML 拼接） */
const overlay = computed(() => {
  const features = station.gis?.geoJson?.features
  if (!Array.isArray(features) || !features.length) return []
  const coords = features.flatMap(f => geoJsonCoords(f.geometry))
  if (!coords.length) return []
  const xs = coords.map(c => c[0])
  const ys = coords.map(c => c[1])
  const minX = Math.min(...xs)
  const maxX = Math.max(...xs)
  const minY = Math.min(...ys)
  const maxY = Math.max(...ys)
  const pad = 46
  const w = 820 - pad * 2
  const h = 470 - pad * 2
  const sx = maxX === minX ? 1 : w / (maxX - minX)
  const sy = maxY === minY ? 1 : h / (maxY - minY)
  const scale = Math.min(sx, sy)
  const project = ([x, y]) => [
    pad + (x - minX) * scale + (w - (maxX - minX) * scale) / 2,
    470 - pad - (y - minY) * scale - (h - (maxY - minY) * scale) / 2
  ]
  const ringPath = ring => ring.map((c, i) => `${i ? 'L' : 'M'}${project(c)[0].toFixed(1)},${project(c)[1].toFixed(1)}`).join(' ') + 'Z'
  return features
    .map(f => {
      const g = f.geometry
      if (!g) return null
      if (g.type === 'Point') {
        const [x, y] = project(g.coordinates)
        return { type: 'Point', x, y }
      }
      if (g.type === 'LineString') return { type: 'LineString', d: ringPath(g.coordinates).replace(/Z$/, '') }
      if (g.type === 'Polygon') return { type: 'Polygon', rings: g.coordinates.map(ringPath) }
      if (g.type === 'MultiPolygon') return { type: 'MultiPolygon', rings: g.coordinates.flat().map(ringPath) }
      return null
    })
    .filter(Boolean)
})

/** 与旧版 gisMap 一致的目标解算：缺陷 → 方阵 → 在飞任务进度 → 航线坐标与热力标签 */
const map = computed(() => {
  const open = station.defects.filter(d => d.status !== '已关闭')
  const defect = open.find(d => d.id === station.selectedDefect) || open[0] || null
  const faultString = station.strings.find(s => s.status === 'fault') || null
  const warningString = station.strings.find(s => s.status === 'warning') || null
  const isDust = defect ? defect.thermalKind === 'dust' : station.scenario.dust && !station.scenario.fuse
  const targetId = String(defect?.arrayId || '').match(/A\d{2}/)?.[0] || faultString?.arrayId || warningString?.arrayId || station.targetArray
  const cells = layout.value.cells
  const target = cells.find(a => a.id === targetId) || cells[2]
  if (!target) return null
  const activeMission = station.missions.find(
    m => ['飞行中', '执行中'].includes(m.status) && arrayCode(m.target, station.targetArray) === targetId
  )
  const p = activeMission ? Math.min(1, activeMission.progress / 100) : 1
  // 起飞点：米制模式取 U01 机巢真实位置；像素模式沿用示意机巢02
  const docks = layout.value.docks
  const sx = docks?.length ? docks[0].xy[0] : 690
  const sy = docks?.length ? docks[0].xy[1] : 365
  const tx = target.x + target.w / 2
  const ty = target.y + target.h / 2
  const dx = sx + (tx - sx) * p
  const dy = sy + (ty - sy) * p
  const heatLabel = isDust ? 'A05 / A06 积灰' : station.target?.moduleLocation || '未映射'
  const labelTextWidth = [...heatLabel].reduce((width, ch) => width + (ch.charCodeAt(0) > 255 ? 11 : 6.4), 0)
  const labelW = Math.min(360, labelTextWidth * 1.32 + 20)
  const labelX = Math.max(10, Math.min(820 - labelW - 10, tx + 72 - labelW / 2))
  const labelY = Math.max(34, ty - 8)
  const routePoints = `110,425 ${station.road === 1 ? '28,408 28,55 532,55' : '288,370 532,370'} 532,${ty} ${tx},${ty}`
  const dustAreas = isDust
    ? ['A05', 'A06']
        .map(code => cells.find(x => x.id === code))
        .filter(Boolean)
        .map(a => ({ cx: a.x + a.w / 2, cy: a.y + a.h / 2 }))
    : []
  return { defect, faultString, warningString, isDust, targetId, tx, ty, dx, dy, heatLabel, labelW, labelX, labelY, routePoints, dustAreas, overlay: overlay.value }
})

const isDust = computed(() => map.value?.isDust || false)

/** 移动导航路线：随道路通行状态与积灰场景变化（调度测算页共用同一状态） */
const nav = computed(() => labRoute(station.road, isDust.value))
const deviceCode = computed(() => (isDust.value ? 'A05-A06 清洁通道 / 组串区' : station.target?.deviceCode || '未映射'))

/* ---------- 真实坐标：导航终点经纬度、鼠标读数与场区范围导出 ---------- */
const navLonLat = computed(() => {
  const t = map.value && layout.value.cells.find(a => a.id === map.value.targetId)
  if (!t?.enu || !layout.value.origin) return null
  return enuToLonLat([t.enu[0], t.enu[1]], layout.value.origin)
})

const cursorLonLat = ref(null)

function onMapMove(evt) {
  const proj = layout.value.proj
  if (!proj) return
  const svg = evt.currentTarget
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const vx = (evt.clientX - rect.left) * (820 / rect.width)
  const vy = (evt.clientY - rect.top) * (470 / rect.height)
  const enu = projectToEnu([vx, vy], proj)
  if (enu) cursorLonLat.value = enuToLonLat(enu, layout.value.origin)
}

function onMapLeave() {
  cursorLonLat.value = null
}

function exportExtent() {
  const site = siteCtx.value?.site
  if (!site) return
  const geo = siteExtentGeoJson(site.arrays || [], site.fleet || [], site.originLonLat)
  if (!geo) return
  downloadJson(geo, '场区范围.geojson')
  ElMessage.success('场区范围 GeoJSON 已导出（WGS84，示意边界）')
}

const coordinateNote = computed(() => (layout.value.mode === 'metric'
  ? '由公开参考区原点 109°E / 40°N 推算（site.json 示意坐标），非企业授权位置'
  : '场地坐标不可用，按示意网格显示'))

/* ---------- 卫星遥感 NDVI（离线缓存，随 /api/remote/ndvi 提供） ---------- */
const remoteNdvi = ref(null)
const remoteById = computed(() => new Map((remoteNdvi.value?.arrays || []).map(a => [a.id ?? a.arrayId, a])))

async function loadRemote() {
  try {
    const res = await get('/api/remote/ndvi')
    remoteNdvi.value = res.data
  } catch {
    remoteNdvi.value = null
  }
}
onMounted(loadRemote)
onActivated(loadRemote)

/** 方阵 NDVI 底色：按与全场中位数的偏差从正常到偏黄（区域筛查提示，非判定） */
function ndviFill(id, baseFill) {
  const s = remoteById.value.get(id)
  if (!s || s.ndvi == null || remoteNdvi.value?.stale) return baseFill
  const arrs = remoteNdvi.value.arrays.filter(x => x.ndvi != null)
  if (arrs.length < 2) return baseFill
  const vals = arrs.map(x => x.ndvi).sort((a, b) => a - b)
  const median = vals[Math.floor(vals.length / 2)]
  const diff = median - s.ndvi // 比全场偏“低” → 偏黄提示
  if (diff > 0.02) return 'rgba(250, 204, 21, 0.55)'
  if (s.review) return 'rgba(148, 163, 184, 0.55)'
  return 'rgba(74, 222, 128, 0.45)'
}

function pushNavigation() {
  ElMessage.info(nav.value.route)
}

async function onFile(file) {
  if (!file?.raw) return
  try {
    await station.uploadGeoJson(file.raw)
  } catch (err) {
    ElMessage.error('GeoJSON 导入失败：' + errorMessage(err))
  }
}

// Esc 退出地图全屏；keep-alive 切换页面时同步移除/恢复监听
function onKeydown(e) {
  if (e.key === 'Escape' && station.bigMap) station.bigMap = false
}
onMounted(() => window.addEventListener('keydown', onKeydown))
onActivated(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
onDeactivated(() => window.removeEventListener('keydown', onKeydown))
</script>

<style lang="scss" scoped>
/* 鼠标经纬度读数：悬浮在地图右下角 */
.geo-cursor {
  position: absolute;
  right: 10px;
  bottom: 8px;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface-2);
  font-family: var(--font-mono, monospace);
  font-size: var(--text-xs);
  color: var(--text-secondary);
  pointer-events: none;
}

/* 地图容器需为定位父级 */
.pv-map-scroll {
  position: relative;
}

/* 遥感筛查面板 */
.remote-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}

.remote-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border: 1px solid var(--border-lighter);
  border-radius: var(--radius-sm);
  font-size: var(--pv-small);

  b {
    color: var(--text-primary);
  }

  .pv-note {
    margin: 0;
  }

  &.warn {
    border-color: var(--pv-warn, #f59e0b);
  }
}

.remote-thumb {
  display: block;
  width: 100%;
  max-height: 180px;
  object-fit: cover;
  border-radius: var(--radius-md);
  margin-bottom: var(--space-2);
  border: 1px solid var(--border-lighter);
}

/* ---------- 图例 ---------- */
.gis-legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  margin-top: var(--space-2);

  .nest::before {
    background: var(--pv-ok);
  }

  /* 软基风险用条纹示意禁入 */
  .soft::before {
    border: 1px solid var(--pv-warn);
    background: repeating-linear-gradient(45deg, var(--pv-warn) 0 3px, transparent 3px 6px);
  }
}

/* ---------- SVG 图层配色：全部走主题变量，亮暗主题均可读 ---------- */
.pv-gis-svg {
  .terrain-a {
    fill: none;
    stroke: var(--pv-warn);
    stroke-opacity: 0.16;
    stroke-width: 24;
  }

  .terrain-b {
    fill: none;
    stroke: var(--pv-warn);
    stroke-opacity: 0.1;
    stroke-width: 18;
  }

  .fence-danger {
    fill: var(--pv-danger);
    fill-opacity: 0.07;
    stroke: var(--pv-danger);
    stroke-opacity: 0.55;
    stroke-dasharray: 8 7;
  }

  .fence-warn {
    fill: var(--pv-warn);
    fill-opacity: 0.06;
    stroke: var(--pv-warn);
    stroke-opacity: 0.4;
    stroke-dasharray: 7 7;
  }

  .fence-text {
    fill: var(--pv-danger);
    font-size: 11px;
  }

  .road-main {
    fill: none;
    stroke: var(--text-disabled);
    stroke-opacity: 0.42;
    stroke-width: 7;
    stroke-linecap: round;
  }

  .road-dash {
    fill: none;
    stroke: var(--bg-surface-2);
    stroke-opacity: 0.85;
    stroke-width: 2;
    stroke-dasharray: 10 10;
  }

  .road-cable {
    fill: none;
    stroke: var(--pv-accent);
    stroke-opacity: 0.3;
    stroke-width: 2;
    stroke-dasharray: 5 8;
  }

  .zone-normal {
    fill: var(--pv-info-bg);
    fill-opacity: 0.55;
    stroke: var(--pv-info);
    stroke-opacity: 0.45;
  }

  .zone-warning {
    fill: var(--pv-warn-bg);
    fill-opacity: 0.5;
    stroke: var(--pv-warn);
    stroke-opacity: 0.6;
  }

  .zone-fault {
    fill: var(--pv-danger-bg);
    fill-opacity: 0.5;
    stroke: var(--pv-danger);
    stroke-opacity: 0.7;
  }

  .zone-code {
    fill: var(--text-primary);
    font-size: 15px;
    font-weight: 800;
  }

  .zone-meta {
    fill: var(--text-secondary);
    font-size: 14px;
  }

  .cell {
    fill: var(--pv-info);
    fill-opacity: 0.16;
  }

  .cell-hot {
    fill: var(--pv-danger);
    fill-opacity: 0.92;
  }

  .geo-point {
    fill: var(--pv-accent);
    stroke: var(--bg-surface);
    stroke-width: 1.5;
  }

  .geo-line {
    fill: none;
    stroke: var(--pv-accent);
    stroke-width: 3;
    stroke-dasharray: 8 5;
  }

  .geo-ring {
    fill: var(--pv-accent);
    fill-opacity: 0.08;
    stroke: var(--pv-accent);
    stroke-width: 2;
  }

  .nav-route-line {
    fill: none;
    stroke: var(--pv-warn);
    stroke-dasharray: 7 5;
    stroke-width: 3;
  }

  .pulse-dot {
    fill: var(--pv-danger);
  }

  .heat-label-bg {
    fill: var(--bg-surface-2);
    fill-opacity: 0.95;
    stroke: var(--pv-danger);
    stroke-opacity: 0.45;
  }

  .heat-label {
    fill: var(--pv-danger);
    font-size: 11px;
    font-weight: 700;
  }

  .nav-drone-line {
    fill: none;
    stroke: var(--pv-accent);
    stroke-width: 2.5;
    stroke-dasharray: 8 7;
  }

  .nav-drone-dot {
    fill: var(--pv-accent);
  }

  .dev-nest {
    fill: var(--pv-ok);
    fill-opacity: 0.14;
    stroke: var(--pv-ok);
    stroke-opacity: 0.6;
  }

  .dev-nest-text {
    fill: var(--pv-ok);
    font-size: 12px;
    font-weight: 700;
  }

  .dev-sub {
    fill: var(--pv-info);
    fill-opacity: 0.12;
    stroke: var(--pv-info);
    stroke-opacity: 0.5;
  }

  .dev-sub-text {
    fill: var(--text-primary);
    font-size: 12px;
  }

  .dev-team {
    fill: var(--pv-warn);
    fill-opacity: 0.12;
    stroke: var(--pv-warn);
    stroke-opacity: 0.45;
  }

  .dev-team-text {
    fill: var(--text-primary);
    font-size: 11px;
  }
}

/* ---------- 移动导航 ---------- */
.asset-notice {
  margin-bottom: var(--space-2);
}

.nav-distance {
  margin: var(--space-2) 0 var(--space-1);
  font-size: 34px;
  font-weight: 700;
  line-height: 1;
  color: var(--pv-accent);

  small {
    margin-left: 5px;
    font-size: var(--pv-small);
    font-weight: 400;
    color: var(--text-secondary);
  }
}

.nav-kv {
  margin-top: var(--space-3);
}

.nav-btn {
  margin-top: var(--space-3);
}

/* ---------- 图层控制 ---------- */
.layer-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  align-items: flex-start;
}

.geo-upload {
  display: block;
  margin-top: var(--space-3);
}

.geo-note {
  margin-top: var(--space-3);
}
</style>
