<template>
  <div class="app-container pv-page">
    <pv-page-header
      title="GIS 数字孪生与移动导航"
:description="`工程位置：${station.station.project?.location || station.station.location}。当前方阵坐标、道路、机巢和软基层均为演示布局，待导入工程测绘数据后校准；遥感 NDVI 仅作辅助筛查。`"
    >
      <template #actions>
        <el-button tag="a" href="/sim/real-station" target="_blank" rel="noopener" title="基于公开遥感估算布局的离线三维双光仿真工作台，热红外为模拟着色">真实电站 3D 双光工作台（仿真）↗</el-button>
        <el-button v-hasPermi="['sim:trigger']" type="warning" @click="station.trigger('fuse')">注入故障并上图</el-button>
        <el-button v-hasPermi="['mission:create']" type="primary" @click="station.createMission('inspect', selectedAreas.join('-') || (isDust ? 'A05-A06' : station.targetArray))">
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
              <pattern id="pvGrid" width="41" height="41" patternUnits="userSpaceOnUse">
                <path d="M41,0 L0,0 0,41" fill="none" class="grid-line" />
              </pattern>
              <radialGradient id="pvHeat">
                <stop offset="0%" stop-color="rgba(239,68,68,.72)" />
                <stop offset="55%" stop-color="rgba(249,115,22,.28)" />
                <stop offset="100%" stop-color="rgba(239,68,68,0)" />
              </radialGradient>
              <radialGradient id="pvDust">
                <stop offset="0%" stop-color="rgba(217,160,61,.62)" />
                <stop offset="45%" stop-color="rgba(217,160,61,.26)" />
                <stop offset="100%" stop-color="rgba(217,160,61,0)" />
              </radialGradient>
            </defs>

            <rect width="820" height="470" fill="url(#pvSand)" />
            <rect width="820" height="470" fill="url(#pvGrid)" />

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

<!-- 方阵：按场地米制坐标等比投影；5×3 小板格，断路目标板行 3 列 2 标红；点击选中方阵 -->
            <g v-for="a in projected" :key="a.id" style="cursor: pointer" @click="selectArea(a.id)">
              <rect class="zone-shadow" :x="a.x + 3" :y="a.y + 5" :width="a.w" :height="a.h" rx="10" />
              <rect
                class="zone"
                :class="['zone-' + a.status, { 'zone-selected': selectedAreas.includes(a.id) }]"
                :x="a.x" :y="a.y" :width="a.w" :height="a.h" rx="10"
                :fill="station.gisLayers.ndvi ? ndviFill(a.id, undefined) : undefined"
              />
              <text class="zone-code" :x="a.x + 12" :y="a.y + 22">{{ a.code }}</text>
              <text class="zone-meta" :x="a.x + 12" :y="a.y + 40">{{ a.stringCount }} 串 · {{ statusName(a.status) }}</text>
              <template v-for="r in 5" :key="a.id + '-r' + r">
                <rect
                  v-for="c in 3"
                  :key="a.id + '-r' + r + '-c' + c"
                  class="cell"
                  :class="{ 'cell-hot': a.id === map.targetId && a.status === 'fault' && r === 3 && c === 2 }"
:x="a.x + 14 + (c - 1) * ((a.w - 28) / 3)"
                  :y="a.y + Math.min(52, a.h * 0.42) + (r - 1) * Math.max(7, (a.h - Math.min(52, a.h * 0.42) - 12) / 5)"
                  :width="(a.w - 28) / 3 - 6"
                  height="7"
                  rx="1.5"
                />
              </template>
            </g>

            <!-- 方阵上方的展示图层不参与命中，避免装饰元素挡住方阵点击 -->
            <g class="map-overlay">
            <!-- 多期巡检变化：新增/复发/状态变化角标，与分析报告页的基准/本期选择联动 -->
            <template v-if="station.gisLayers.compare">
              <g v-for="a in projected" :key="'chg-' + a.id" class="change-badge">
                <template v-if="changeOf(a.id)">
                  <circle class="change-dot" :class="'change-' + changeKind(a.id)" :cx="a.x + a.w - 11" :cy="a.y + 11" r="9" />
                  <text class="change-icon" :x="a.x + a.w - 11" :y="a.y + 15">{{ changeIcon(a.id) }}</text>
                </template>
              </g>
            </template>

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
              <ellipse v-for="(e, i) in map.dustAreas" :key="'dust-' + i" fill="url(#pvDust)" :cx="e.cx" :cy="e.cy" rx="92" ry="58" />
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
            </g>
          </svg>
          <div v-if="cursorLonLat" class="geo-cursor">
            {{ cursorLonLat[0].toFixed(5) }}°E · {{ cursorLonLat[1].toFixed(5) }}°N
          </div>
        </div>

        <div class="pv-legend gis-legend">
          <span class="legend-group-title">业务状态</span>
          <span class="normal">正常方阵 · 模型状态</span>
          <span class="warning">积灰预警 · 模拟</span>
          <span class="fault">故障热斑 · 模拟</span>
          <template v-if="station.gisLayers.compare && station.inspectionChangeByArray.size">
            <span class="change-legend"><i class="change-key change-key-new">!</i>新增</span>
            <span class="change-legend"><i class="change-key change-key-relapse">↻</i>复发</span>
            <span class="change-legend"><i class="change-key change-key-shift">~</i>状态变化</span>
          </template>
          <span class="legend-group-title is-demo">演示示意图层</span>
          <span class="nest">机巢 / 机器人示意</span>
          <span class="soft">软基 / 围栏示意</span>
        </div>
        <p v-if="station.gisLayers.compare && station.inspectionChangeRows.length" class="pv-note coord-note">
          多期对比：{{ compareLabel }}　<el-button link type="primary" @click="router.push('/analysis/report')">更改批次 ↗</el-button>
        </p>
        <p class="pv-note coord-note">
          <b>场区布局待测绘校准。</b> 当前 ENU 坐标 {{ ctx?.site?.siteId || 'KQ-SIM' }} / {{ ctx?.site?.siteRevision || 'sim-01' }} 仅用于巡检算法回放，不能用于现场导航或作业派发。工程总装机 {{ station.station.project?.totalCapacityMw || '—' }} MW。
          <template v-if="ctxError">场地上下文状态：{{ ctxError }}。</template>
        </p>
      </pv-panel-card>

      <!-- 右侧：移动导航 / 图层控制 / 复杂地形提示 -->
      <div class="pv-col-4 pv-stack">
        <pv-panel-card title="异常与作业范围">
          <el-checkbox-group v-model="selectedAreas" class="area-select" @change="onAreasChange"><el-checkbox v-for="a in projected" :key="a.id" :value="a.id">{{a.id}}</el-checkbox></el-checkbox-group>
          <el-button size="small" type="primary" @click="station.createMission('inspect',selectedAreas.join('-')||station.targetArray)">按选定范围生成巡检任务</el-button>
          <p class="pv-note">已选 {{selectedAreas.length}} 个方阵；地图高亮与当前作业范围联动。</p>
        </pv-panel-card>
        <pv-panel-card v-if="selectedArea" title="方阵详情" :tag="selectedArea.id">
          <div class="zone-detail-status" :class="'status-' + selectedArea.status">
            <span class="zone-status-mark" aria-hidden="true">{{ selectedArea.status === 'fault' ? '!' : selectedArea.status === 'warning' ? '△' : '✓' }}</span>
            <b>{{ statusName(selectedArea.status) }}</b>
            <span>{{ selectedArea.stringCount }} 路组串 · {{ stringsOf(selectedArea.id).filter(s => s.status === 'fault').length }} 路故障 · {{ stringsOf(selectedArea.id).filter(s => s.status === 'warning').length }} 路预警</span>
          </div>
          <div class="zone-detail-kv"><span>异常范围</span><b>{{ areaIssueText }}</b></div>
          <div class="zone-detail-kv"><span>巡检变化</span><b>{{ station.inspectionChangeByArray.get(selectedArea.id)?.change || '无可比变化记录' }}</b></div>
          <p class="pv-note">当前状态来自模拟运行台账；方阵坐标为待测绘校准的演示布局。</p>
          <el-button size="small" type="primary" plain @click="station.openZone(selectedArea.id)">查看组串监测 →</el-button>
        </pv-panel-card>
        <pv-panel-card title="演示导航路线" tag="非现场导航">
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
<el-button type="primary" class="nav-btn" @click="pushNavigation">查看沙盘路线</el-button>
          <el-button v-if="layout.mode === 'metric'" class="nav-btn" @click="exportExtent">导出场区范围 GeoJSON</el-button>
          <p class="pv-note nav-boundary">真实工程道路、机巢和方阵经纬度待测绘接入；此路线仅用于交互演示，不可用于现场导航。</p>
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
          <p class="pv-note">{{ remoteNdvi.reference }}。NDVI 仅作植被遮挡区域筛查，不能单独判定积灰或熔断，也不代表库布其工程实测。</p>
          <img v-if="remoteNdvi.overviewUrl" :src="remoteNdvi.overviewUrl" class="remote-thumb" alt="卫星真彩概览（伪彩示意）" />
          <p class="pv-note">{{ remoteNdvi.attribution }}</p>
        </pv-panel-card>

        <pv-panel-card title="图层控制">
          <div class="layer-list">
<b class="layer-group-title">业务数据</b>
            <el-checkbox v-model="station.gisLayers.heat" label="模拟缺陷热力" />
            <el-checkbox v-model="station.gisLayers.compare" label="多期档案变化角标" />
            <el-checkbox v-if="remoteNdvi" v-model="station.gisLayers.ndvi" label="遥感 NDVI 提示（辅助）" />
            <b class="layer-group-title is-demo">演示示意（非测绘数据）</b>
            <el-checkbox v-model="station.gisLayers.terrain" label="地形/沙地纹理示意" />
            <el-checkbox v-model="station.gisLayers.roads" label="道路与线缆示意" />
            <el-checkbox v-model="station.gisLayers.route" label="模拟巡检/导航航线" />
            <el-checkbox v-model="station.gisLayers.devices" label="机巢/机器人位置示意" />
            <el-checkbox v-model="station.gisLayers.fence" label="软基/围栏风险示意" />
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
            <template v-else>导入的 GeoJSON 作为独立空间图层叠加显示；当前底图仍是演示布局。</template>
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
const router = useRouter()
const selectedAreas=ref([])
const selectedAreaId=ref('')
const ctx = ref(null)
const ctxError = ref('')
const compareLabel = computed(() => {
  const rows=station.inspectionHistoryRows
  const older=rows.find(x=>x.id===station.inspectionCompare.olderId)
  const newer=rows.find(x=>x.id===station.inspectionCompare.newerId)
  return older && newer ? `${older.ts} → ${newer.ts}` : '未选择可比较批次'
})

/** 加载配置中的 ENU 布局坐标；当前库布其工程坐标尚待测绘核实。 */
async function loadContext() {
  try {
    ctx.value = (await getContext()).data
    ctxError.value = ''
  } catch (e) {
    ctxError.value = errorMessage(e)
  }
}
onMounted(loadContext)
watch(() => station.assetBook?.revision, loadContext)

const MAP_W = 820, MAP_H = 470, MAP_PAD = 56

/**
 * 方阵配置布局：以 context.site.arrays[].center/sizeM（米制 ENU，与调度测算、地形轴测同一坐标系）
 * 等比例投影到画布。当前坐标属于 KQ-SIM 演示场地配置，不能代表库布其工程实测位置。
 * 场地坐标不可用时（context 未加载/站点未配置）回退到 station.arrays 自带的网格坐标，保证地图始终可渲染。
 */
const projected = computed(() => {
  const real = ctx.value?.site?.arrays
  const base = station.arrays
  if (!Array.isArray(real) || !real.length) return base
  const byId = new Map(base.map(a => [a.id, a]))
  const sizes = real.map(a => a.sizeM || [160, 100])
  const minX = Math.min(...real.map((a, i) => a.center[0] - sizes[i][0] / 2))
  const maxX = Math.max(...real.map((a, i) => a.center[0] + sizes[i][0] / 2))
  const minY = Math.min(...real.map((a, i) => a.center[1] - sizes[i][1] / 2))
  const maxY = Math.max(...real.map((a, i) => a.center[1] + sizes[i][1] / 2))
  const spanX = Math.max(1, maxX - minX), spanY = Math.max(1, maxY - minY)
  const scale = Math.min((MAP_W - MAP_PAD * 2) / spanX, (MAP_H - MAP_PAD * 2) / spanY)
  const offX = MAP_PAD + ((MAP_W - MAP_PAD * 2) - spanX * scale) / 2
  const offY = MAP_PAD + ((MAP_H - MAP_PAD * 2) - spanY * scale) / 2
  // Y 轴在真实坐标中朝北为正，画布 Y 轴朝下，南北方向需要翻转
  return real.map((a, i) => {
    const [w, h] = [Math.max(60, sizes[i][0] * scale), Math.max(40, sizes[i][1] * scale)]
    const x = offX + (a.center[0] - sizes[i][0] / 2 - minX) * scale
    const y = offY + (maxY - (a.center[1] + sizes[i][1] / 2)) * scale
    const match = byId.get(a.id) || {}
    return { ...match, id: a.id, code: match.code || a.id, x, y, w, h, enu: a.center }
  })
})

const selectedArea = computed(() => projected.value.find(a => a.id === selectedAreaId.value) || projected.value.find(a => a.id === station.zone) || projected.value[0] || null)
const stringsOf = arrayId => station.stringsOf(arrayId)
const defectForArea = computed(() => station.defects.find(d => String(d.arrayId || '').split(/[/-]/).includes(selectedArea.value?.id) && !['已关闭','已分区'].includes(d.status)))
const alarmForArea = computed(() => station.activeAlarms.find(a => {
  const location = String(a.location || a.stringId || a.zone || '')
  return location.includes(selectedArea.value?.id)
}))
const areaIssueText = computed(() => defectForArea.value?.type || alarmForArea.value?.title || '当前无关联缺陷或活动告警')
function selectArea(id) {
  selectedAreaId.value = id
  selectedAreas.value = selectedAreas.value.includes(id) ? selectedAreas.value : [...selectedAreas.value, id]
  station.zone = id
}
function onAreasChange(ids) {
  if (!ids.includes(selectedAreaId.value)) selectedAreaId.value = ids[0] || ''
  if (selectedAreaId.value) station.zone = selectedAreaId.value
}

const STATUS_NAMES = { normal: '正常', warning: '预警', fault: '故障' }
function statusName(status) {
  return STATUS_NAMES[status] || status
}

// 多期巡检变化角标：按方阵归并自 station.inspectionChangeByArray（变化含义以分析报告页说明为准）
const CHANGE_ICON = { 新增: '!', 复发: '⟲', 状态变化: '~' }
const CHANGE_KIND = { 新增: 'new', 复发: 'relapse', 状态变化: 'shift' }
function changeOf(arrayId) {
  const row = station.inspectionChangeByArray.get(arrayId)
  return row && CHANGE_ICON[row.change] ? row : null
}
function changeKind(arrayId) {
  return CHANGE_KIND[changeOf(arrayId)?.change] || ''
}
function changeIcon(arrayId) {
  return CHANGE_ICON[changeOf(arrayId)?.change] || ''
}

/* ---------- 场地米制投影与画布坐标互换（复用 ctx.site，与上方 projected 同画布尺寸） ---------- */
const layout = computed(() => {
  const site = ctx.value?.site
  const proj = site?.arrays?.length
    ? siteProjection(site.arrays || [], site.fleet || [], MAP_W, MAP_H, MAP_PAD)
    : null
  const docks = proj && site?.fleet?.length
    ? site.fleet.map(d => ({ id: d.id, name: d.name || d.id, xy: proj.project([d.dock[0], d.dock[1]]), enu: d.dock }))
    : []
  return {
    mode: proj ? 'metric' : 'pixel',
    cells: projected.value,
    docks,
    proj,
    origin: site?.originLonLat || null
  }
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
  const open = station.defects.filter(d => !['已关闭','已分区'].includes(d.status))
  const defect = open.find(d => d.id === station.selectedDefect) || open[0] || null
  const faultString = station.strings.find(s => s.status === 'fault') || null
  const warningString = station.strings.find(s => s.status === 'warning') || null
  const isDust = defect ? defect.thermalKind === 'dust' : station.scenario.dust && !station.scenario.fuse
  const targetId = String(defect?.arrayId || '').match(/A\d{2}/)?.[0] || faultString?.arrayId || warningString?.arrayId || station.targetArray
const target = projected.value.find(a => a.id === targetId) || projected.value[2]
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
  const heatLabel = isDust ? (station.scenario.dirty ?? station.dustAreas).join(' / ')+' 积灰' : station.target?.moduleLocation || '未映射'
  const labelTextWidth = [...heatLabel].reduce((width, ch) => width + (ch.charCodeAt(0) > 255 ? 11 : 6.4), 0)
  const labelW = Math.min(360, labelTextWidth * 1.32 + 20)
  const labelX = Math.max(10, Math.min(820 - labelW - 10, tx + 72 - labelW / 2))
  const labelY = Math.max(34, ty - 8)
  const routePoints = `110,425 ${station.road === 1 ? '28,408 28,55 532,55' : '288,370 532,370'} 532,${ty} ${tx},${ty}`
  const dustAreas = isDust
    ? (station.scenario.dirty ?? station.dustAreas)
        .map(code => projected.value.find(x => x.id === code))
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
  const site = ctx.value?.site
  if (!site) return
  const geo = siteExtentGeoJson(site.arrays || [], site.fleet || [], site.originLonLat)
  if (!geo) return
  downloadJson(geo, '场区范围.geojson')
  ElMessage.success('场区范围 GeoJSON 已导出（WGS84，示意边界）')
}

const coordinateNote = computed(() => {
  if (layout.value.mode !== 'metric') return '场地坐标不可用，按示意网格显示'
  const origin = ctx.value?.site?.originLonLat
  const src = ctx.value?.site?.originSource
    || (origin ? `site.json 演示原点 ${origin[0]}°E/${origin[1]}°N` : 'site.json 演示原点')
  return `画布坐标由 ${src} 换算，仅用于演示与算法回放，非企业授权测绘坐标`
})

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

  .nest::before { background: var(--pv-ok); }

  /* 软基风险用条纹示意禁入 */
  .soft::before {
    border: 1px solid var(--pv-warn);
    background: repeating-linear-gradient(45deg, var(--pv-warn) 0 3px, transparent 3px 6px);
  }
}

.change-legend {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--text-secondary);
  font-size: var(--pv-small);
}

.change-key {
  display: inline-grid;
  place-items: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  color: #fff;
  font-size: 11px;
  font-style: normal;
  font-weight: 800;
  line-height: 1;
}

.change-key-new { background: #dc2626; }
.change-key-relapse { background: #d97706; }
.change-key-shift { background: #2563eb; }

/* ---------- SVG 图层配色：全部走主题变量，亮暗主题均可读 ---------- */
.pv-gis-svg {
  .map-overlay {
    pointer-events: none;
  }

  .grid-line {
    stroke: var(--text-disabled);
    stroke-opacity: 0.08;
    stroke-width: 1;
  }

  .zone-shadow {
    fill: var(--overlay-veil);
    fill-opacity: 0.05;
  }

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
  }  .zone-warning {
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

  .zone-selected { stroke:var(--pv-accent); stroke-width:4; stroke-opacity:1; }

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

  .change-dot {
    stroke: var(--bg-surface);
    stroke-width: 2;
  }
  .change-new { fill: #dc2626; }
  .change-relapse { fill: #d97706; }
  .change-shift { fill: #2563eb; }
  .change-icon {
    fill: #fff;
    text-anchor: middle;
    font-size: 12px;
    font-weight: 800;
    pointer-events: none;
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

.zone-detail-status {
  display: grid;
  grid-template-columns: 32px auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid var(--border-base);
  border-radius: var(--radius-md);
  background: var(--bg-surface-2);
  color: var(--text-regular);

  &.status-warning { border-left: 4px dashed var(--pv-warn); }
  &.status-fault { border-left: 4px solid var(--pv-danger); background: var(--pv-danger-bg); }
  &.status-normal { border-left: 4px solid var(--pv-ok); }
}

.zone-status-mark {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border: 2px solid currentColor;
  border-radius: 50%;
  color: var(--pv-ok);
  font-weight: 800;

  .zone-detail-status.status-warning & { color: var(--pv-warn); }
  .zone-detail-status.status-fault & { color: var(--pv-danger); }
}

.zone-detail-kv {
  display: grid;
  grid-template-columns: 92px minmax(0, 1fr);
  gap: var(--space-2);
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border-lighter);
  font-size: var(--pv-small);

  span { color: var(--text-secondary); }
  b { color: var(--text-primary); overflow-wrap: anywhere; }
}

/* ---------- 图层控制 ---------- */
.layer-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  align-items: flex-start;
}

.area-select { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); margin-bottom:12px; }

.geo-upload {
  display: block;
  margin-top: var(--space-3);
}

.geo-note {
  margin-top: var(--space-3);
}
</style>
