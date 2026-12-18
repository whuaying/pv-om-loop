<template>
  <div class="app-container pv-page gis-page">
    <pv-page-header
      v-if="view==='gis'" title="六方阵 · 场区作业"
      :description="`工程位置：${station.station.project?.location || station.station.location} · 演示布局待测绘校准`"
    >
      <template v-if="view !== 'dual'" #actions>
        <el-button v-hasPermi="['sim:trigger']" type="warning" @click="station.trigger('fuse')">注入故障并上图</el-button>
        <el-button v-hasPermi="['mission:create']" type="primary" @click="dispatchRoute">派发复核航线</el-button>
      </template>
    </pv-page-header>

    <!-- 一级入口：GIS 场区态势 / 空地协同三维双光巡检 -->
    <div class="gis-switch" role="tablist" aria-label="GIS 视图切换">
      <button
        v-for="t in viewTabs"
        :key="t.id"
        type="button"
        role="tab"
        class="gis-tab"
        :class="{ 'is-active': view === t.id }"
        :aria-selected="view === t.id"
        @click="setView(t.id)"
      >
        <span class="gis-tab-label">{{ t.label }}</span>
        <span class="gis-tab-tag">{{ t.tag }}</span>
      </button>
      <div class="gis-switch-meta" v-if="view==='gis'">
        <el-button @click="router.push('/inspection/scene')">六方阵三维</el-button>
        <span><b>{{ station.kpi.capacityMw }}</b> MW 模拟容量</span>
        <span><b>{{ projected.length }}</b> 方阵</span>
        <span><b>{{ station.strings.length }}</b> 路组串</span>
      </div>
      <div v-else class="gis-switch-meta">
        <span v-if="view==='dual'">007 · 11 个估算分区 / 42 子簇</span>
        <span v-else>{{ southStatus }}</span>
        <el-button link @click="reloadDual">刷新</el-button>
        <el-button v-if="view==='dual'" link tag="a" :href="commandLink" target="_blank" rel="noopener">新窗口 ↗</el-button>
        <el-button v-else link tag="a" href="/sim/online-kubuqi-south" target="_blank" rel="noopener">单独打开 ↗</el-button>
      </div>
    </div>

    <FlightStrip v-if="view==='gis'" />
    <!-- 视图一：GIS 场区态势 + 移动导航 -->
    <div v-show="view === 'gis'" class="pv-grid gis-main">
      <!-- 场区 GIS 态势：与旧版 gisMap 相同的示意图层与坐标 -->
      <pv-panel-card class="pv-col-8 gis-map-card" :class="{ 'pv-map-expanded': station.bigMap }" title="场区 GIS 态势" tag="SVG 示意 · 待测绘">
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

            <!-- 方阵：按场地米制坐标等比投影；小板格仅用于纹理；点击选中方阵 -->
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
              <template v-for="r in Math.ceil(a.stringCount/3)" :key="a.id + '-r' + r">
                <rect
                  v-for="c in Math.min(3,a.stringCount-(r-1)*3)"
                  :key="a.id + '-r' + r + '-c' + c"
                  class="cell"
                  :x="a.x + 14 + (c - 1) * ((a.w - 28) / 3)"
                  :y="a.y + Math.min(52, a.h * 0.42) + (r - 1) * Math.max(7, (a.h - Math.min(52, a.h * 0.42) - 12) / Math.ceil(a.stringCount/3))"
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
                <circle fill="url(#pvHeat)" :cx="map.tx" :cy="map.ty" r="58" />
                <circle class="pv-gis-pulse pulse-dot" :cx="map.tx" :cy="map.ty" r="10" />
              </template>
              <g v-if="station.gisLayers.heat && map.defect">
                <rect class="heat-label-bg" :x="map.labelX" :y="map.labelY - 17" :width="map.labelW" height="24" rx="7" />
                <text class="heat-label" :x="map.labelX + 9" :y="map.labelY"><title>{{ map.heatLabel }}</title>{{ map.heatLabel }}</text>
              </g>

              <template v-if="station.gisLayers.route">
                <g v-for="flight in map.flights" :key="flight.id">
                  <polyline class="nav-drone-line" :points="flight.line"/>
                  <polyline class="nav-drone-line" style="stroke-dasharray:none" :points="flight.done"/>
                  <circle class="nav-drone-dot" :cx="flight.x" :cy="flight.y" r="6"/>
                  <text :text-anchor="flight.x>690?'end':'start'" :x="flight.x+(flight.x>690?-10:10)"  :y="flight.y-9" style="font-size:13px;fill:var(--text-primary);paint-order:stroke;stroke:var(--bg-surface);stroke-width:4px">{{ flight.id }} · {{ flight.phase }}</text>
                </g>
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
                <template v-if="layout.mode !== 'metric'">
                  <g>
                    <rect class="dev-sub" x="322" y="392" width="112" height="34" rx="8" />
                    <text class="dev-sub-text" x="338" y="414">升压站/机器人</text>
                  </g>
                  <g>
                    <rect class="dev-team" x="70" y="410" width="82" height="28" rx="8" />
                    <text class="dev-team-text" x="86" y="429">运维一班</text>
                  </g>
                </template>
              </template>
            </g>
          </svg>
          <div v-if="cursorLonLat" class="geo-cursor">
            {{ cursorLonLat[0].toFixed(5) }}°E · {{ cursorLonLat[1].toFixed(5) }}°N
          </div>
        </div>

        <div class="pv-legend gis-legend">
          <span class="legend-group-title">业务状态</span>
          <span class="normal">正常方阵</span>
          <span class="warning">积灰预警 · 模拟</span>
          <span class="fault">方阵疑点 · 模拟</span>
          <span class="route-key">导航路线</span>
          <template v-if="station.gisLayers.compare && station.inspectionChangeByArray.size">
            <span class="change-legend"><i class="change-key change-key-new">!</i>新增</span>
            <span class="change-legend"><i class="change-key change-key-relapse">↻</i>复发</span>
            <span class="change-legend"><i class="change-key change-key-shift">~</i>状态变化</span>
          </template>
          <span class="legend-group-title is-demo">演示图层</span>
          <span class="nest">机巢 / 机器人</span>
          <span class="soft">软基 / 围栏</span>
        </div>

        <div class="gis-map-foot">
          <p v-if="station.gisLayers.compare && station.inspectionChangeRows.length" class="pv-note">
            多期对比：{{ compareLabel }}
            <el-button link type="primary" size="small" @click="router.push('/analysis/report')">更改批次 ↗</el-button>
          </p>
          <p class="pv-note">
            <b>待测绘校准</b> · ENU {{ ctx?.site?.siteId || 'KQ-SIM' }} / {{ ctx?.site?.siteRevision || 'sim-01' }} 仅用于算法回放，不可用于现场导航或作业派发
            <template v-if="ctxError"> · {{ ctxError }}</template>
          </p>
          <p class="pv-note gis-terrain-note">
            <span class="gis-note-key">软基区</span>无人机覆盖 · 地面人员走硬化道路 · 轨道机器人与重型车禁入
          </p>
        </div>
      </pv-panel-card>

      <!-- 右侧：移动导航 / 作业范围 / 图层 / 遥感 -->
      <div class="pv-col-4 pv-stack gis-side">
        <pv-panel-card title="移动导航" tag="演示路线">
          <template #extra>
            <el-button link type="primary" size="small" @click="router.push('/diagnosis/mobile')">移动端 ↗</el-button>
          </template>
          <div class="nav-hero">
            <div class="nav-distance" :class="{ 'is-off': nav.distanceM == null }">
              {{ nav.distanceM ?? '—' }}<small v-if="nav.distanceM != null">m</small>
            </div>
            <div class="nav-meta">
              <b>{{ nav.etaMin != null ? `约 ${nav.etaMin} 分钟` : '路线中断' }}</b>
              <span>{{ nav.distanceM != null ? '车辆 + 步行' : '等待人工确认' }}</span>
            </div>
          </div>
          <div class="pv-kv nav-kv">
            <div class="pv-kv-key">路线</div>
            <div>{{ nav.route }}</div>
            <div class="pv-kv-key">坐标</div>
            <div v-if="navLonLat" class="pv-mono">{{ navLonLat[0].toFixed(5) }}°E · {{ navLonLat[1].toFixed(5) }}°N</div>
            <div v-else class="pv-note">{{ coordinateNote }}</div>
            <div class="pv-kv-key">设备/区域</div>
            <div>{{ deviceCode }}</div>
          </div>
          <div class="gis-actions">
            <el-button type="primary" :disabled="nav.distanceM == null" @click="pushNavigation">在沙盘查看</el-button>
            <el-button v-if="layout.mode === 'metric'" @click="exportExtent">导出范围 GeoJSON</el-button>
          </div>
          <p class="pv-note nav-boundary">演示路线，不可用于现场导航；真实路网待测绘接入。</p>
        </pv-panel-card>

        <pv-panel-card title="作业范围" :tag="`已选 ${selectedAreas.length} / ${projected.length}`">
          <template #extra>
            <el-button link type="primary" size="small" :disabled="!selectedAreas.length" @click="dispatchScope">生成巡检任务</el-button>
          </template>
          <div class="area-pills" role="group" aria-label="作业范围方阵">
            <button
              v-for="a in projected"
              :key="a.id"
              type="button"
              class="area-pill"
              :class="[`tone-${a.status || 'normal'}`, { 'is-on': selectedAreas.includes(a.id), 'is-active': selectedArea?.id === a.id }]"
              :aria-pressed="selectedAreas.includes(a.id)"
              @click="toggleArea(a.id)"
            >
              <i class="area-dot" aria-hidden="true"></i>{{ a.id }}
            </button>
          </div>

          <template v-if="selectedArea">
            <div class="zone-detail-status" :class="'status-' + selectedArea.status">
              <span class="zone-status-mark" aria-hidden="true">{{ selectedArea.status === 'fault' ? '!' : selectedArea.status === 'warning' ? '△' : '✓' }}</span>
              <b>{{ selectedArea.id }} · {{ statusName(selectedArea.status) }}</b>
              <span>{{ selectedArea.stringCount }} 路组串 · {{ faultCount }} 故障 · {{ warnCount }} 预警</span>
            </div>
            <div class="zone-detail-kv"><span>异常范围</span><b>{{ areaIssueText }}</b></div>
            <div class="zone-detail-kv"><span>巡检变化</span><b>{{ station.inspectionChangeByArray.get(selectedArea.id)?.change || '无可比变化记录' }}</b></div>
            <div class="zone-detail-foot">
              <span class="pv-note">模拟台账 · 坐标待测绘</span>
              <el-button link type="primary" size="small" @click="station.openZone(selectedArea.id)">查看组串监测 →</el-button>
            </div>
          </template>
        </pv-panel-card>

        <pv-panel-card title="图层控制">
          <div class="layer-grid">
            <div class="layer-group">
              <b class="layer-group-title">业务图层</b>
              <el-checkbox v-model="station.gisLayers.heat" label="缺陷热力" />
              <el-checkbox v-model="station.gisLayers.compare" label="多期变化角标" />
              <el-checkbox v-if="remoteNdvi?.overlayAllowed" v-model="station.gisLayers.ndvi" label="NDVI 提示（辅助）" />
            </div>
            <div class="layer-group">
              <b class="layer-group-title">演示图层</b>
              <el-checkbox v-model="station.gisLayers.terrain" label="地形/沙地纹理" />
              <el-checkbox v-model="station.gisLayers.roads" label="道路与线缆" />
              <el-checkbox v-model="station.gisLayers.route" label="巡检/导航航线" />
              <el-checkbox v-model="station.gisLayers.devices" label="机巢/机器人位置" />
              <el-checkbox v-model="station.gisLayers.fence" label="软基/围栏风险" />
            </div>
          </div>
          <div class="layer-foot">
            <el-upload
              v-hasPermi="['gis:import']"
              class="geo-upload"
              :auto-upload="false"
              :show-file-list="false"
              accept=".geojson,.json,application/geo+json"
              :on-change="onFile"
            >
              <el-button size="small">导入 GeoJSON</el-button>
            </el-upload>
            <span class="pv-note geo-note">
              <template v-if="station.gis.geoJsonName">已导入：{{ station.gis.geoJsonName }}（{{ station.gis.geoJson?.features?.length || 0 }} 个要素）</template>
              <template v-else>叠加显示，底图仍为演示布局</template>
            </span>
          </div>
        </pv-panel-card>

        <pv-panel-card v-if="remoteNdvi" title="遥感筛查" tag="NDVI 辅助">
          <p v-if="!remoteNdvi.overlayAllowed" class="pv-note">{{remoteNdvi.overlayReason}} · 仅供参考</p><div v-else class="remote-grid">
            <div v-for="a in remoteNdvi.arrays" :key="a.arrayId" class="remote-row" :class="{ warn: a.review }">
              <b>{{ a.arrayId }}</b>
              <span class="pv-mono">{{ a.ndvi == null ? '—' : Number(a.ndvi).toFixed(3) }}</span>
              <span class="remote-valid">{{ (a.validFraction * 100).toFixed(0) }}% 有效</span>
              <el-tag v-if="a.review" size="small" type="warning" effect="light">复核</el-tag>
            </div>
          </div>
          <p class="pv-note remote-line">
            {{ remoteNdvi.sceneId }} · 云量 {{ remoteNdvi.cloudCover }}% · {{ remoteNdvi.scaleM }}m
            <template v-if="remoteNdvi.stale"> · <b>影像过期 {{ remoteNdvi.ageDays }} 天</b></template>
          </p>
          <p class="pv-note remote-line">公开参考区，仅作植被遮挡辅助筛查，不判定积灰/熔断，非库布其实测。</p>
          <img v-if="remoteNdvi.overviewUrl" :src="remoteNdvi.overviewUrl" class="remote-thumb" alt="卫星真彩概览（伪彩示意）" />
          <p class="pv-note remote-attr">{{ remoteNdvi.attribution }}</p>
        </pv-panel-card>
      </div>
    </div>

    <!-- 仿真工作台按场景切换，007 稳定回放与南区 012 在线模拟共享同一总控显示区 -->
    <div v-show="view === 'dual' || view === 'south'" class="gis-dual-wrap">
      <pv-panel-card class="gis-dual-card" :class="{ 'is-full': dualFull }" title="巡检指挥">
        <div class="gis-dual-body">
          <div v-if="!dualLoaded" class="gis-dual-loading">正在加载{{ view==='south'?'南区空地协同仿真':'三维双光工作台' }}…</div>
          <iframe
            v-if="dualMounted"
            :key="dualKey"
            ref="dualFrame" allow="fullscreen"
            class="gis-dual-frame"
            :src="dualSrc"
            :title="view==='south'?'库布其南区空地协同仿真工作台':'库布其北区空地协同三维双光巡检工作台'"
            @load="onDualLoad"
          ></iframe>
        </div>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Gis">
import FlightStrip from '@/components/FlightStrip.vue'
import { ElMessage } from 'element-plus'
import useStationStore from '@/store/modules/station'
import { arrayCode } from '@/utils/format'
import { labRoute } from '@/utils/lab'
import { errorMessage } from '@/utils/request'
import { getContext } from '@/api/v1'
import { get } from '@/utils/request'
import { downloadJson } from '@/utils/download'
import { missionFlights } from '@/scene/mission'
import { lonLatToEnu, enuToLonLat, siteProjection, projectToEnu, siteExtentGeoJson } from '@/utils/geo'

const station = useStationStore()
const router = useRouter()
const route = useRoute()

/* ---------- 视图切换：GIS 场区态势 / 空地协同三维双光巡检 ---------- */
const viewTabs = [
  { id: 'gis', label: '六方阵作业', tag: 'GIS' },
  { id: 'dual', label: '北区巡检', tag: '007 · 仿真' },
  { id: 'south', label: '南区空地协同', tag: '012 · 在线仿真' }
]
const view = ref(['dual','south'].includes(route.query.view) ? route.query.view : 'gis')

/** 三维双光工作台按需挂载，切换视图后保持实例；?embed=1 让工作台隐藏重复标题与底部长说明 */
const commandLink=computed(()=>station.replay007?'/sim/command#resume='+encodeURIComponent(JSON.stringify(station.replay007)):'/sim/command')
const dualSrc = computed(() => view.value === 'south' ? '/sim/online-kubuqi-south?embed=1' : '/sim/command?embed=1')
const dualMounted = ref(['dual','south'].includes(view.value))
const dualLoaded = ref(false)
const dualKey = ref(0)
const dualFull = ref(route.query.full === '1')
const dualFrame = ref(null)
let dualObs = null
let dualRaf = 0
let dualLastH = 0
let dualFitTicks = 0
const southSync = ref(null)
const southStatus = computed(() => {
  const s=southSync.value
  if (!s) return '等待南区仿真状态'
  const vehicles=(s.vehicles||[]).filter(v=>v.state!=='未派车')
  const model=s.model_loaded?' · 履带机巢已加载':''
  return `${s.clock} · ${vehicles.length} 辆运维车 · ${s.airborne_count} 架无人机在飞 · ${s.completed_tasks}/${s.task_count} 项完成${model}`
})

function setView(next) {
  if (next === view.value) return
  view.value = next
  if (next === 'dual' || next === 'south') {
    dualMounted.value = true
    station.bigMap = false
    if (next === 'south') southSync.value=null
    nextTick(() => scheduleDualFit())
  }
  const query = { ...route.query }
  if (next === 'dual' || next === 'south') query.view = next
  else {delete query.view;delete query.full;dualFull.value=false}
  router.replace({ query }).catch(() => {})
}

watch(() => route.query.view, v => {
  const next = ['dual','south'].includes(v) ? v : 'gis'
  if (next === view.value) return
  view.value = next
  if (next === 'dual' || next === 'south') {
    dualMounted.value = true
    station.bigMap = false
    if (next === 'south') southSync.value=null
    nextTick(() => scheduleDualFit())
  }
})

function scheduleDualFit() {
  if (dualRaf) return
  dualRaf = requestAnimationFrame(() => {
    dualRaf = 0
    fitDualFrame()
  })
}

/** 内嵌高度随工作台内容自适应，避免出现双层纵向滚动条 */
function fitDualFrame() {
  if (dualFrame.value?.contentDocument?.getElementById("stage")) return
  const frame = dualFrame.value
  if (!frame || dualFull.value) return
  try {
    const doc = frame.contentDocument
    if (!doc?.body) return
    const h = Math.ceil(Math.max(doc.documentElement.scrollHeight, doc.body.scrollHeight))
    if (h < 320 || Math.abs(h - dualLastH) < 4 || dualFitTicks >= 12) return
    dualFitTicks += 1
    dualLastH = h
    frame.style.height = `${Math.max(780, h)}px`
  } catch {
    /* 仅同源页面可自适应高度；失败时保留默认高度 */
  }
}

function onDualLoad() {
  syncCommand()
  if (view.value === 'dual') sendEnvironment()
  dualLoaded.value = true
  dualLastH = 0
  dualFitTicks = 0
  setTimeout(pushLive, 260)
  const frame = dualFrame.value
  try {
    const doc = frame?.contentDocument
    if (doc) {
      doc.documentElement.classList.add('embed')
      if (dualObs) dualObs.disconnect()
      dualObs = new ResizeObserver(scheduleDualFit)
      dualObs.observe(doc.documentElement)
    }
  } catch {
    /* 忽略跨域场景 */
  }
  nextTick(() => scheduleDualFit())
}

function reloadDual() {
  dualLoaded.value = false
  dualLastH = 0
  dualFitTicks = 0
  dualKey.value += 1
}

function toggleDualFull() {
  dualFull.value = !dualFull.value
  const query={...route.query}
  if(dualFull.value)query.full='1'
  else delete query.full
  router.replace({query}).catch(()=>{})
  if (!dualFull.value) {
    dualLastH = 0
    dualFitTicks = 0
    nextTick(() => scheduleDualFit())
  }
}

const selectedAreas = ref([])
const selectedAreaId = ref('')
const ctx = ref(null)
const ctxError = ref('')
const compareLabel = computed(() => {
  const rows = station.inspectionHistoryRows
  const older = rows.find(x => x.id === station.inspectionCompare.olderId)
  const newer = rows.find(x => x.id === station.inspectionCompare.newerId)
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
  const proj = siteProjection(real, ctx.value.site.fleet || [], MAP_W, MAP_H, MAP_PAD)
  if(!proj) return base
  const scale = proj.scale
  const sizes = real.map(a => a.sizeM)
  return real.map((a, i) => {
    const [w, h] = sizes[i].map(v=>v*scale)
    const [cx,cy] = proj.project(a.center)
    const x = cx - w/2, y = cy - h/2
    const match = byId.get(a.id) || {}
    return { ...match, id: a.id, stringCount:match.stringCount ?? 0, code: match.code || a.id, x, y, w, h, enu: a.center }
  })
})

const selectedArea = computed(() => projected.value.find(a => a.id === selectedAreaId.value) || projected.value.find(a => a.id === station.zone) || projected.value[0] || null)
const stringsOf = arrayId => station.stringsOf(arrayId)
const selectedAreaStrings = computed(() => selectedArea.value ? stringsOf(selectedArea.value.id) : [])
const faultCount = computed(() => selectedAreaStrings.value.filter(s => s.status === 'fault').length)
const warnCount = computed(() => selectedAreaStrings.value.filter(s => s.status === 'warning').length)
const defectForArea = computed(() => station.defects.find(d => String(d.arrayId || '').split(/[/-]/).includes(selectedArea.value?.id) && !['已关闭', '已分区'].includes(d.status)))
const alarmForArea = computed(() => station.activeAlarms.find(a => {
  const location = String(a.location || a.stringId || a.zone || '')
  return location.includes(selectedArea.value?.id)
}))
const areaIssueText = computed(() => defectForArea.value?.type || alarmForArea.value?.title || '当前无关联缺陷或活动告警')

/** 场地坐标刷新后清理失效的作业范围；默认不预选方阵，保持“派发复核航线”沿用当前缺陷目标 */
watch(projected, list => {
  const ids = new Set(list.map(a => a.id))
  selectedAreas.value = selectedAreas.value.filter(id => ids.has(id))
  if (selectedAreaId.value && !ids.has(selectedAreaId.value)) selectedAreaId.value = ''
})

function selectArea(id) {
  selectedAreaId.value = id
  selectedAreas.value = selectedAreas.value.includes(id) ? selectedAreas.value : [...selectedAreas.value, id]
  station.zone = id
}

function toggleArea(id) {
  const has = selectedAreas.value.includes(id)
  selectedAreas.value = has ? selectedAreas.value.filter(x => x !== id) : [...selectedAreas.value, id]
  if (!has) {
    selectedAreaId.value = id
    station.zone = id
  } else if (selectedAreaId.value === id) {
    selectedAreaId.value = selectedAreas.value[0] || ''
    if (selectedAreaId.value) station.zone = selectedAreaId.value
  }
}

function dispatchRoute() {
  station.createMission('inspect', selectedAreas.value.join('-') || (isDust.value ? 'A05-A06' : station.targetArray))
}

function dispatchScope() {
  if (!selectedAreas.value.length) return
  station.createMission('inspect', selectedAreas.value.join('-'))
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
  const {proj,origin}=layout.value
  if(!proj || !origin) return []
  const project = c => proj.project(lonLatToEnu(c,origin))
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
  const open = station.defects.filter(d => !['已关闭', '已分区'].includes(d.status))
  const defect = open.find(d => d.id === station.selectedDefect) || open[0] || null
  const faultString = station.strings.find(s => s.status === 'fault') || null
  const warningString = station.strings.find(s => s.status === 'warning') || null
  const isDust = defect ? defect.thermalKind === 'dust' : station.scenario.dust && !station.scenario.fuse
  const targetId = String(defect?.arrayId || '').match(/A\d{2}/)?.[0] || faultString?.arrayId || warningString?.arrayId || station.targetArray
  const target = projected.value.find(a => a.id === targetId) || projected.value[2]
  if (!target) return null
  const tx=target.x+target.w/2,ty=target.y+target.h/2
  const proj=layout.value.proj
  const flights=proj ? missionFlights(station.displayMissions,ctx.value?.site).map(f=>{
    const xy=proj.project(f.enu)
    const line=f.route.points.map(p=>proj.project(p.enu)).join(' ')
    const done=[...f.route.points.filter(p=>p.tSec <= f.t-f.route.startSec).map(p=>proj.project(p.enu)),xy].join(' ')
    return {id:f.droneId,x:xy[0],y:xy[1],phase:f.phase,line,done}
  }):[]
  const heatLabel = isDust ? (station.scenario.dirty ?? station.dustAreas).join(' / ') + ' 积灰' : targetId + ' · 区域疑点'
  const labelTextWidth = [...heatLabel].reduce((width, ch) => width + (ch.charCodeAt(0) > 255 ? 11 : 6.4), 0)
  const labelW = Math.min(360, labelTextWidth * 1.32 + 20)
  const labelX = Math.max(10, Math.min(820 - labelW - 10, tx - labelW / 2))
  const labelY = Math.max(34, ty - 8)
  const routePoints = `110,425 ${station.road === 1 ? '28,408 28,55 532,55' : '288,370 532,370'} 532,${ty} ${tx},${ty}`
  const dustAreas = isDust
    ? (station.scenario.dirty ?? station.dustAreas)
        .map(code => projected.value.find(x => x.id === code))
        .filter(Boolean)
        .map(a => ({ cx: a.x + a.w / 2, cy: a.y + a.h / 2 }))
    : []
  return { defect, faultString, warningString, isDust, targetId, tx, ty, flights, heatLabel, labelW, labelX, labelY, routePoints, dustAreas, overlay: overlay.value }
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
  if (!remoteNdvi.value?.overlayAllowed || !s || s.ndvi == null || s.validFraction < 0.7 || remoteNdvi.value?.stale) return baseFill
  const arrs = remoteNdvi.value.arrays.filter(x => x.ndvi != null)
  if (arrs.length < 2) return baseFill
  const vals = arrs.map(x => x.ndvi).sort((a, b) => a - b)
  const median = vals[Math.floor(vals.length / 2)]
  const diff = median - s.ndvi // 比全场偏“低” → 偏黄提示
  if (diff > 0.02) return 'rgba(250, 204, 21, 0.55)'
  if (s.review) return 'rgba(148, 163, 184, 0.55)'
  return 'rgba(74, 222, 128, 0.45)'
}

/** 在沙盘查看：确保航线图层开启并放大到全屏地图，直接看到路线高亮 */
function pushNavigation() {
  if (nav.value.distanceM == null) return
  station.gisLayers.route = true
  station.bigMap = true
}

async function onFile(file) {
  if (!file?.raw) return
  try {
    await station.uploadGeoJson(file.raw)
  } catch (err) {
    ElMessage.error('GeoJSON 导入失败：' + errorMessage(err))
  }
}

// Esc 退出全屏（三维双光全屏优先，其次地图全屏）；keep-alive 切换页面时同步移除/恢复监听
function onKeydown(e) {
  if (e.key !== 'Escape') return
  if (dualFull.value) {
    toggleDualFull()
  } else if (station.bigMap) {
    station.bigMap = false
  }
}
let visiblePage=true, envTimer, sending=false
const commandMsg=(kind,payload={})=>dualFrame.value?.contentWindow?.postMessage({schema:1,sceneId:'007',kind,...payload},location.origin)
function syncCommand(){commandMsg('visibility',{visible:visiblePage && view.value==='dual'})}
async function sendEnvironment(refresh=false){
  if(sending||!visiblePage||view.value!=='dual')return
  sending=true
  try {
    const r=await get('/api/command/environment'+(refresh?'?refresh=1':''))
    commandMsg('environment',{data:r.data})
  }catch{commandMsg('environment',{data:null})}
  finally {sending=false}
}
/* ---------- 闭环演练：007 大场景实时联动（无人机位置、进度、大风暂缓与主站同源） ---------- */
let liveTimer = 0
let liveOn = false
function buildLive(){
  const w = station.station?.weather || {}
  const ms = (station.displayMissions || []).filter(m => m.planId)
  const holding = ms.find(m => m.weatherHold)
  const pick = (id, vid) => {
    const own = ms.filter(m => m.droneId === id)
    const cur = own.find(m => m.status !== 'completed') || own[own.length - 1]
    if (!cur) return { id, vid, active: false, status: '待派发', target: '', missionId: '', progress: 0, hold: false, holdReason: '' }
    return {
      id, vid,
      missionId: cur.id,
      target: cur.target,
      progress: Math.max(0, Math.min(100, Math.round((Number(cur.progress) || 0) * 10) / 10)),
      status: cur.status === 'completed' ? '已完成' : (cur.progress > 0 ? '飞行中' : '待起飞'),
      hold: !!cur.weatherHold,
      holdReason: cur.weatherHold || '',
      active: true,
      queued: own.filter(x => x.status !== 'completed').length
    }
  }
  return {
    schema: 1,
    enabled: true,
    clock: w.ts || station.station?.clock || '',
    weather: {
      condition: w.condition || w.weather || '',
      windSpeed: w.windSpeed,
      windDir: w.windDir,
      hold: !!holding,
      holdReason: holding?.weatherHold || ''
    },
    alarms: station.activeAlarms.length,
    openOrders: station.openOrders.length,
    missions: ms.length,
    drones: [pick('U01', 'V01-U01'), pick('U02', 'V02-U01')]
  }
}
function pushLive(){
  if (view.value !== 'dual' || !dualLoaded.value || !dualFrame.value?.contentWindow) return
  if (!station.station?.rehearsal) {
    if (liveOn) {
      commandMsg('live', { data: { schema: 1, enabled: false } })
      liveOn = false
    }
    return
  }
  commandMsg('live', { data: buildLive() })
  liveOn = true
}
function receiveCommand(e){
  if(e.origin!==location.origin||e.source!==dualFrame.value?.contentWindow||e.data?.schema!==1)return
  if(view.value==='south'){
    if(e.data.sceneId==='008'&&e.data.kind==='telemetry')southSync.value=e.data.data
    if(e.data.sceneId==='008'&&e.data.kind==='model'&&southSync.value)southSync.value={...southSync.value,model_loaded:true,vehicle_model:e.data.data?.name||'KUBUSH-PV-01_stageC'}
    if(e.data.sceneId==='008'&&e.data.kind==='fullscreen')toggleDualFull()
    return
  }
  if(e.data.sceneId!=='007')return
  if(e.data.kind==='refresh'){sendEnvironment(true);pushLive()}
  if(e.data.kind==='exit'&&dualFull.value)toggleDualFull()
  if(e.data.kind==='fullscreen')toggleDualFull()
  if(e.data.kind==='state')station.replay007=e.data.state
}
watch(view,()=>{syncCommand();if(view.value==='dual'){sendEnvironment();pushLive()}else if(view.value==='south'){southSync.value=null}else dualFull.value=false})
watch(()=>route.query.full,v=>{dualFull.value=v==='1'})
onMounted(()=>{window.addEventListener('message',receiveCommand);envTimer=setInterval(()=>sendEnvironment(),60000);liveTimer=setInterval(pushLive,120)})
onBeforeUnmount(()=>{window.removeEventListener('message',receiveCommand);clearInterval(envTimer);clearInterval(liveTimer)})
onMounted(() => window.addEventListener('keydown', onKeydown))
onActivated(() => {
  visiblePage=true;syncCommand();sendEnvironment()
  window.addEventListener('keydown', onKeydown)
  try {
    if (dualObs && dualFrame.value?.contentDocument) dualObs.observe(dualFrame.value.contentDocument.documentElement)
  } catch { /* 忽略 */ }
  if (view.value === 'dual') {
    dualLastH = 0
    dualFitTicks = 0
    nextTick(() => scheduleDualFit())
  }
})
onDeactivated(() => {
  visiblePage=false;syncCommand()
  window.removeEventListener('keydown', onKeydown)
  if (dualObs) dualObs.disconnect()
  if (dualRaf) { cancelAnimationFrame(dualRaf); dualRaf = 0 }
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  if (dualObs) dualObs.disconnect()
  if (dualRaf) cancelAnimationFrame(dualRaf)
})
</script>

<style lang="scss" scoped>
/* 页面字号层级：标题 18 / 正文数据 15 / 辅助 13 / 微注 12 / 指标数字 28，全部落到全局令牌 */
.gis-page {
  --gis-title: var(--pv-large);
  --gis-body: var(--pv-size);
  --gis-meta: var(--pv-small);
  --gis-micro: var(--text-xs);
  --gis-metric: var(--pv-number);
}

/* ---------- 一级入口：视图切换 ---------- */
.gis-switch {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-bottom: var(--space-4);
}

.gis-tab {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  height: 40px;
  padding: 0 var(--space-4);
  border: 1px solid var(--border-base);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--text-regular);
  font-family: inherit;
  cursor: pointer;
  transition: border-color var(--transition-fast) var(--ease-in-out), background-color var(--transition-fast) var(--ease-in-out), color var(--transition-fast) var(--ease-in-out);

  &:hover {
    border-color: var(--color-primary);
    color: var(--text-primary);
  }

  &.is-active {
    border-color: var(--color-primary);
    background: var(--color-primary);
    color: var(--swatch-light);

    .gis-tab-tag {
      background: color-mix(in srgb, var(--swatch-light) 20%, transparent);
      color: var(--swatch-light);
    }
  }
}

.gis-tab-label {
  font-size: var(--text-base);
  font-weight: 600;
  line-height: 1;
}

.gis-tab-tag {
  padding: 2px 7px;
  border-radius: var(--radius-full);
  background: var(--bg-muted);
  color: var(--text-secondary);
  font-size: var(--gis-micro);
  font-weight: 500;
  line-height: 1.2;
  white-space: nowrap;
}

.gis-switch-meta {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  flex-wrap: wrap;
  margin-left: auto;
  color: var(--text-secondary);
  font-size: var(--gis-meta);

  b {
    margin-right: 2px;
    color: var(--text-primary);
    font-size: var(--gis-body);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
}

.gis-main {
  align-items: start;
}

/* ---------- 地图 ---------- */
.geo-cursor {
  position: absolute;
  right: 10px;
  bottom: 8px;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface-2);
  font-family: var(--font-mono, monospace);
  font-size: var(--gis-micro);
  color: var(--text-secondary);
  pointer-events: none;
}

.pv-map-scroll {
  position: relative;
}

.gis-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-4);
  margin-top: var(--space-3);
  font-size: var(--gis-meta);

  .legend-group-title {
    display: inline-flex;
    align-items: center;
    color: var(--text-secondary);
    font-size: var(--gis-micro);
    font-weight: 600;
    letter-spacing: 0.04em;
  }

  .legend-group-title::before { display: none; }

  .legend-group-title.is-demo {
    margin-left: var(--space-3);
    padding-left: var(--space-3);
    border-left: 1px solid var(--border-base);
  }

  .nest::before { background: var(--pv-ok); }

  /* 软基风险用条纹示意禁入 */
  .soft::before {
    border: 1px solid var(--pv-warn);
    background: repeating-linear-gradient(45deg, var(--pv-warn) 0 3px, transparent 3px 6px);
  }

  /* 导航路线：黄色虚线（与 SVG 路线同色） */
  .route-key::before {
    width: 16px;
    height: 0;
    border-top: 2px dashed var(--pv-warn);
    border-radius: 0;
    background: none;
    vertical-align: 3px;
  }
}

.change-legend {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--text-secondary);
  font-size: var(--gis-meta);
}

.change-key {
  display: inline-grid;
  place-items: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  color: var(--swatch-light);
  font-size: var(--gis-micro);
  font-style: normal;
  font-weight: 700;
  line-height: 1;
}

.change-key-new { background: var(--pv-danger); }
.change-key-relapse { background: var(--pv-warn); }
.change-key-shift { background: var(--pv-info); }

.gis-map-foot {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-lighter);

  .pv-note {
    margin: 0;
    line-height: 1.6;
  }
}

.gis-note-key {
  display: inline-block;
  margin-right: var(--space-2);
  padding: 0 6px;
  border-radius: var(--radius-sm);
  background: var(--pv-warn-bg);
  color: var(--pv-warn-edge);
  font-size: var(--gis-micro);
  font-weight: 600;
}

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
    font-size: var(--gis-micro);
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

  .zone-selected { stroke: var(--pv-accent); stroke-width: 4; stroke-opacity: 1; }

  .zone-code {
    fill: var(--text-primary);
    font-size: var(--gis-body);
    font-weight: 600;
  }

  .zone-meta {
    fill: var(--text-secondary);
    font-size: var(--gis-micro);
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
    font-size: var(--gis-micro);
    font-weight: 600;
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
    font-size: var(--gis-micro);
    font-weight: 600;
  }

  .dev-sub {
    fill: var(--pv-info);
    fill-opacity: 0.12;
    stroke: var(--pv-info);
    stroke-opacity: 0.5;
  }

  .dev-sub-text {
    fill: var(--text-primary);
    font-size: var(--gis-micro);
  }

  .dev-team {
    fill: var(--pv-warn);
    fill-opacity: 0.12;
    stroke: var(--pv-warn);
    stroke-opacity: 0.45;
  }

  .dev-team-text {
    fill: var(--text-primary);
    font-size: var(--gis-micro);
  }

  .change-dot {
    stroke: var(--bg-surface);
    stroke-width: 2;
  }

  .change-new { fill: var(--pv-danger); }
  .change-relapse { fill: var(--pv-warn); }
  .change-shift { fill: var(--pv-info); }

  .change-icon {
    fill: var(--swatch-light);
    text-anchor: middle;
    font-size: var(--gis-micro);
    font-weight: 700;
    pointer-events: none;
  }
}

/* ---------- 右栏：移动导航 ---------- */
.nav-hero {
  display: flex;
  align-items: baseline;
  gap: var(--space-4);
  margin-bottom: var(--space-2);
}

.nav-distance {
  font-size: var(--gis-metric);
  font-weight: 700;
  line-height: 1;
  letter-spacing: -0.5px;
  color: var(--pv-accent);

  &.is-off { color: var(--text-secondary); }

  small {
    margin-left: 4px;
    font-size: var(--gis-meta);
    font-weight: 400;
    color: var(--text-secondary);
  }
}

.nav-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;

  b {
    color: var(--text-primary);
    font-size: var(--gis-body);
    font-weight: 600;
  }

  span {
    color: var(--text-secondary);
    font-size: var(--gis-meta);
  }
}

.nav-kv {
  margin-top: var(--space-1);
  font-size: var(--gis-meta);
  line-height: 1.6;
}

.nav-boundary {
  margin: var(--space-2) 0 0;
  font-size: var(--gis-micro);
}

.gis-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-top: var(--space-3);

  .el-button + .el-button { margin-left: 0; }
}

/* ---------- 右栏：作业范围与方阵详情 ---------- */
.area-pills {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

.area-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 34px;
  padding: 0;
  border: 1px solid var(--border-base);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--text-regular);
  font-family: inherit;
  font-size: var(--gis-meta);
  font-weight: 600;
  cursor: pointer;
  transition: border-color var(--transition-fast) var(--ease-in-out), background-color var(--transition-fast) var(--ease-in-out), color var(--transition-fast) var(--ease-in-out);

  &:hover { border-color: var(--color-primary); }

  &.is-on {
    border-color: var(--pv-info);
    background: var(--pv-info-bg);
    color: var(--pv-info);
  }

  &.is-active { box-shadow: var(--shadow-focus); }
}

.area-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--pv-info);
}

.area-pill.tone-warning .area-dot { background: var(--pv-warn); }
.area-pill.tone-fault .area-dot { background: var(--pv-danger); }

.zone-detail-status {
  display: grid;
  grid-template-columns: 28px auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid var(--border-base);
  border-radius: var(--radius-md);
  background: var(--bg-surface-2);
  color: var(--text-regular);
  font-size: var(--gis-meta);

  b {
    color: var(--text-primary);
    font-size: var(--gis-body);
    font-weight: 600;
  }

  &.status-warning { border-left: 4px dashed var(--pv-warn); }
  &.status-fault { border-left: 4px solid var(--pv-danger); background: var(--pv-danger-bg); }
  &.status-normal { border-left: 4px solid var(--pv-ok); }
}

.zone-status-mark {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 2px solid currentColor;
  border-radius: 50%;
  color: var(--pv-ok);
  font-size: var(--gis-meta);
  font-weight: 700;

  .zone-detail-status.status-warning & { color: var(--pv-warn); }
  .zone-detail-status.status-fault & { color: var(--pv-danger); }
}

.zone-detail-kv {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  gap: var(--space-2);
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border-lighter);
  font-size: var(--gis-meta);

  span { color: var(--text-secondary); }
  b { color: var(--text-primary); font-weight: 600; overflow-wrap: anywhere; }
}

.zone-detail-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-top: var(--space-2);

  .pv-note { font-size: var(--gis-micro); }
}

/* ---------- 右栏：图层控制 ---------- */
.layer-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.layer-group {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  min-width: 0;
}

.layer-group-title {
  margin-bottom: 2px;
  color: var(--text-secondary);
  font-size: var(--gis-micro);
  font-weight: 600;
  letter-spacing: 0.04em;
}

.layer-grid :deep(.el-checkbox) {
  height: 26px;
  margin-right: 0;
}

.layer-grid :deep(.el-checkbox__label) {
  color: var(--text-regular);
  font-size: var(--gis-meta);
}

.layer-foot {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-lighter);
}

.geo-upload { display: inline-block; }

.geo-note {
  flex: 1;
  min-width: 120px;
  margin: 0;
  font-size: var(--gis-micro);
}

/* ---------- 右栏：遥感筛查 ---------- */
.remote-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-1) var(--space-2);
  margin-bottom: var(--space-2);
}

.remote-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px var(--space-2);
  border: 1px solid var(--border-lighter);
  border-radius: var(--radius-sm);
  font-size: var(--gis-meta);

  b {
    color: var(--text-primary);
    font-weight: 600;
  }

  .pv-mono {
    color: var(--text-regular);
    font-size: var(--gis-meta);
  }

  &.warn {
    border-color: var(--pv-warn);
  }
}

.remote-valid {
  margin-left: auto;
  color: var(--text-secondary);
  font-size: var(--gis-micro);
  white-space: nowrap;
}

.remote-line {
  margin: 0 0 var(--space-1);
  line-height: 1.6;
}

.remote-attr {
  margin: var(--space-2) 0 0;
  font-size: var(--gis-micro);
  line-height: 1.5;
}

.remote-thumb {
  display: block;
  width: 100%;
  max-height: 180px;
  object-fit: cover;
  border-radius: var(--radius-md);
  margin: var(--space-2) 0;
  border: 1px solid var(--border-lighter);
}

/* ---------- 视图二：三维双光工作台 ---------- */
.gis-dual-card {
  padding: 0!important;
  :deep(.pv-card-head){display:none}
}

.gis-dual-body {
  position: relative;
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  background: #0b1118;
  overflow: hidden;
}

.gis-dual-frame {
  display: block;
  width: 100%;
  height: max(510px, calc(100dvh - 164px));
  border: 0;
  background: #0b1118;
}

.gis-dual-loading {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: #0b1118;
  color: #92a2b1;
  font-size: var(--gis-meta);
}

.gis-dual-card.is-full {
  :deep(.pv-card-head){display:none}
  :deep(.pv-card-body){height:100%}
  padding:0!important;
  position: fixed;
  inset: 0;
  z-index: 1800;
  display: flex;
  flex-direction: column;
  padding: var(--space-3) var(--space-5) var(--space-4);
  border: 0;
  border-radius: 0;
  background: var(--bg-page);
  overflow: hidden;

  :deep(.pv-card-head) { margin-bottom: var(--space-2); }

  .gis-dual-body {
    flex: 1;
    min-height: 0;
  }

  .gis-dual-frame { height: 100% !important; }
}

@media (max-width: 768px) {
  .gis-switch-meta { margin-left: 0; }
  .area-pills { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .remote-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
