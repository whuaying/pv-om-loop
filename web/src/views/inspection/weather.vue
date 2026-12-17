<template>
  <div class="app-container pv-page pv-weather">
    <pv-page-header title="气象监测" description="模拟气象站 · ECMWF(EC) 预报 · 预警与作业门槛">
      <template #actions>
        <el-dropdown
          v-if="userStore.can('sim:trigger')"
          trigger="click"
          @command="onInject"
        >
          <el-button type="warning" plain>
            注入气象过程<el-icon class="el-icon--right"><arrow-down /></el-icon>
          </el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item
                v-for="p in PROCESS_KINDS"
                :key="p.value"
                :command="p.value"
                :disabled="isEc"
              >
                {{ p.label }} · 2 小时
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-button
          v-if="userStore.can('sim:trigger')"
          :disabled="!hasProcess || isEc"
          @click="onClear"
        >恢复正常</el-button>
        <el-button type="primary" plain @click="router.push('/analysis/decision')">巡检决策 →</el-button>
      </template>
    </pv-page-header>

    <div class="pv-strip">
      <b>{{ sourceText }}</b>
      <span v-if="series?.note" class="pv-note">{{ series.note }}</span>
      <span v-if="series?.station" class="pv-note">
        站点坐标 {{ Number(series.station.lat).toFixed(4) }}°N / {{ Number(series.station.lon).toFixed(4) }}°E · {{ series.station.reference }}
      </span>
      <span class="pv-note attribution">{{ series?.attribution }}</span>
    </div>

    <el-alert v-if="error" type="error" :title="error" show-icon :closable="false" class="pv-alert-bar" />

    <div class="pv-grid">
      <!-- 当前实况 -->
      <pv-panel-card class="pv-col-4" title="当前实况" :tag="cur?.condition || '—'">
        <div class="wx-now">
          <div class="wx-main">
            <span class="wx-temp">{{ fmtNum(cur?.temperature, 1) }}<i>℃</i></span>
            <span class="wx-desc">{{ cur?.condition || '—' }} · {{ cur?.windDirText || '—' }} {{ fmtNum(cur?.windSpeed, 1) }} m/s</span>
          </div>
          <ul class="pv-kv">
            <li><span>辐照度</span><b>{{ fmtNum(cur?.irradiance, 0) }} W/m²</b></li>
            <li><span>法向直射 DNI</span><b>{{ fmtNum(cur?.dni, 0) }} W/m²</b></li>
            <li><span>散射 DHI</span><b>{{ fmtNum(cur?.dhi, 0) }} W/m²</b></li>
            <li><span>组件温度</span><b>{{ fmtNum(cur?.moduleTempC, 1) }} ℃</b></li>
            <li><span>阵风</span><b>{{ fmtNum(cur?.gustMs, 1) }} m/s（{{ windLevel(cur?.windSpeed) }}）</b></li>
            <li><span>湿度</span><b>{{ fmtNum(cur?.humidity, 0) }} %</b></li>
            <li><span>气压</span><b>{{ fmtNum(cur?.pressureHPa, 0) }} hPa</b></li>
            <li><span>能见度</span><b>{{ fmtNum(cur?.visibilityKm, 1) }} km</b></li>
            <li><span>小时降水</span><b>{{ fmtNum(cur?.precipRateMmH, 1) }} mm</b></li>
            <li><span>更新时刻</span><b>{{ cur?.ts || '—' }}</b></li>
          </ul>
        </div>
      </pv-panel-card>

      <!-- 作业窗口 -->
      <pv-panel-card class="pv-col-4" title="作业窗口" tag="限值可在参数设置调整">
        <div class="hold-row">
          <span>无人机巡检 / 复飞</span>
          <el-tag :type="op?.flight?.hold ? 'danger' : 'success'" size="small" effect="light">
            {{ op?.flight?.hold ? '暂缓' : '可飞' }}
          </el-tag>
        </div>
        <p v-if="op?.flight?.reasons?.length" class="pv-note">{{ op.flight.reasons.join('；') }}</p>
        <div class="hold-row">
          <span>地面清洗</span>
          <el-tag :type="op?.cleaning?.hold ? 'danger' : 'success'" size="small" effect="light">
            {{ op?.cleaning?.hold ? '暂缓' : '可作业' }}
          </el-tag>
        </div>
        <p v-if="op?.cleaning?.reasons?.length" class="pv-note">{{ op.cleaning.reasons.join('；') }}</p>
        <div class="wx-cells">
          <template v-if="cellMode === '24h'">
            <i
              v-for="(c, i) in op?.windows24 || []"
              :key="i"
              :class="{ ok: c.flightOk && c.cleaningOk, clean: c.flightOk && !c.cleaningOk, bad: !c.flightOk }"
              :title="`${c.local} ${!c.flightOk ? '无人机暂缓' : c.cleaningOk ? '均可作业' : '仅地面作业'}`"
            />
          </template>
          <template v-else>
            <i
              v-for="(ok, i) in op?.hours120 || []"
              :key="'h' + i"
              :class="{ ok }"
              :title="`未来第 ${i + 1} 小时 ${ok ? '可作业' : '暂缓'}`"
            />
          </template>
        </div>
        <div class="wx-cell-toggle">
          <el-radio-group v-model="cellMode" size="small">
            <el-radio-button value="24h">24 小时</el-radio-button>
            <el-radio-button value="120h">未来 5 天</el-radio-button>
          </el-radio-group>
        </div>
        <p class="pv-note">逐时可作业：绿 = 可作业，黄 = 仅地面，红 = 均不可；5 天视图只标可/不可。</p>
        <p v-if="op?.note" class="pv-note">{{ op.note }}</p>
      </pv-panel-card>

      <!-- 气象预警 -->
      <pv-panel-card class="pv-col-4" title="气象预警" tag="当前 + 未来 3 小时" flush>
        <template v-if="alerts.length">
          <div v-for="a in alerts" :key="a.key" class="wx-alert">
            <el-tag :type="alertTag(a.color)" size="small" effect="dark">{{ a.title }}</el-tag>
            <p class="pv-note">{{ a.detail }}</p>
          </div>
        </template>
        <app-empty-state v-else text="当前无气象预警" icon="Sunny" />
      </pv-panel-card>

      <!-- 未来 5 天预警展望 -->
      <pv-panel-card class="pv-col-12" title="未来 5 天预警展望" tag="逐小时评估 · 连续时段合并" flush>
        <template v-if="outlook.length">
          <div v-for="(e, i) in outlook" :key="e.key + e.start" class="wx-alert wx-outlook">
            <el-tag :type="alertTag(e.color)" size="small" effect="dark">{{ e.title }}</el-tag>
            <span class="wx-outlook-range">{{ e.startLocal }} ~ {{ e.endLocal }}（北京时间）</span>
            <span class="pv-note">持续约 {{ e.hours }} 小时 · {{ e.detail }}</span>
          </div>
        </template>
        <app-empty-state v-else text="未来 5 天无气象预警" icon="Sunny" />
        <p class="pv-note">展望按气象模型与预报逐时评估，仅作排程参考；作业前仍以实时预警与现场确认为准。</p>
      </pv-panel-card>

      <!-- 沙尘与空气质量辅助（Open-Meteo Air Quality） -->
      <pv-panel-card class="pv-col-12" title="沙尘与空气质量辅助" tag="区域模式 · 辅助参考">
        <template #extra>
          <el-button size="small" :loading="airLoading" @click="loadAir(true)">刷新</el-button>
        </template>
        <div v-if="airQuality" class="wx-air">
          <el-tag :type="airTagType(airQuality.risk?.level)" size="small" effect="light">
            {{ airQuality.risk?.label || '缺测' }}
          </el-tag>
          <span>PM10 <b>{{ fmtNum(airQuality.current?.pm10, 0) }}</b> µg/m³</span>
          <span>PM2.5 <b>{{ fmtNum(airQuality.current?.pm2_5, 0) }}</b> µg/m³</span>
          <span>沙尘 <b>{{ fmtNum(airQuality.current?.dust, 0) }}</b> µg/m³</span>
          <span>欧洲 AQI <b>{{ fmtNum(airQuality.current?.europeanAqi, 0) }}</b></span>
          <span class="pv-note">观测时刻 {{ airQuality.current?.ts || '—' }} · 来源 {{ airSourceText(airQuality.source) }}</span>
          <span v-if="airQuality.fetchedAt" class="pv-note">更新 {{ airQuality.fetchedAt }}<template v-if="airQuality.cache"> · 缓存</template><template v-if="airQuality.stale"> · 已过期</template></span>
        </div>
        <p v-else class="pv-note">空气质量数据正在加载，可按需刷新。</p>
        <p v-if="airQuality?.lastError" class="pv-note">最近在线请求错误：{{ airQuality.lastError }}（当前展示缓存或样例）</p>
        <p v-if="airQuality?.note" class="pv-note">{{ airQuality.note }}</p>
        <p v-if="airQuality?.risk?.reason" class="pv-note">判定提示：{{ airQuality.risk.reason }}（仅辅助，不触发设备缺陷或结算结论）。</p>
        <p class="pv-note">{{ airQuality?.boundary || '区域模式数据仅作沙尘/积灰辅助参考，不能替代站内传感器或 IV/电流证据。' }}</p>
        <p v-if="airQuality?.attribution" class="pv-note">{{ airQuality.attribution }}</p>
      </pv-panel-card>

      <!-- 国内 Key 服务（可选）：未配置 Key 自动回退内置样例 -->
      <pv-panel-card class="pv-col-12" title="国内 Key 服务 · 交叉校验（可选）" tag="未配置 Key 自动降级样例">
        <template #extra>
          <el-button size="small" :loading="cnLoading" @click="loadCn(true)">刷新</el-button>
        </template>
        <div v-if="cnServices" class="cn-grid">
          <div v-for="(p, key) in cnServices.providers" :key="key" class="cn-item">
            <div class="cn-head">
              <b>{{ p.providerName }}</b>
              <el-tag :type="cnTagType(p)" size="small" effect="light">{{ cnStatusText(p) }}</el-tag>
            </div>
            <p v-if="key === 'qweather'" class="pv-note">
              {{ p.condition || '—' }} · 温度 {{ p.temperatureC ?? '—' }} ℃ · 体感 {{ p.feelsLikeC ?? '—' }} ℃ ·
              {{ p.windDir || '—' }} {{ p.windSpeedMs ?? '—' }} m/s · 湿度 {{ p.humidityPct ?? '—' }}% ·
              能见度 {{ p.visibilityKm ?? '—' }} km
            </p>
            <p v-else-if="key === 'tianditu'" class="pv-note">
              {{ p.address || '—' }}（{{ p.level || '—' }}）
            </p>
            <p v-else-if="key === 'amap'" class="pv-note">
              {{ p.city || '—' }} · {{ p.condition || '—' }} · 温度 {{ p.temperatureC ?? '—' }} ℃ ·
              {{ p.windDir || '—' }} {{ p.windPower || '—' }} 级 · 湿度 {{ p.humidityPct ?? '—' }}%
            </p>
            <p class="pv-note">用途：{{ p.purpose }}</p>
            <p class="pv-note">{{ p.note }}</p>
            <p v-if="p.fetchedAt" class="pv-note">更新：{{ p.fetchedAt }}<template v-if="p.cache && p.cache !== 'none'"> · {{ p.cache === 'hit' ? '缓存' : p.cache === 'stale' ? '过期缓存' : p.cache }}</template></p>
          </div>
        </div>
        <p v-else class="pv-note">国内可选数据源加载中；未配置 Key 时不会联网，直接显示内置样例。</p>
        <p v-if="cnServices?.error" class="pv-note">最近在线请求错误：{{ cnServices.error }}（失败服务已降级，不影响主链路）</p>
        <p v-if="cnServices?.note" class="pv-note">{{ cnServices.note }}</p>
        <p class="pv-note">{{ cnServices?.boundary || '国内 Key 服务为可选辅助；样例非实时，城市/格点天气不替代站内气象站，行政区划地址不替代工程测绘坐标。' }}</p>
      </pv-panel-card>

      <pv-panel-card class="pv-col-12" title="Copernicus Data Space · 遥感通道（可选）" tag="未配置凭据自动降级公开链路">
        <template #extra>
          <el-button size="small" :loading="cdseLoading" @click="loadCdse(true)">校验令牌</el-button>
        </template>
        <div v-if="cdse" class="cn-grid">
          <div class="cn-item">
            <div class="cn-head">
              <b>CDSE 认证</b>
              <el-tag :type="cdseTagType()" size="small" effect="light">{{ cdseStatusText() }}</el-tag>
            </div>
            <p class="pv-note">OAuth 客户端：{{ cdse.oauthConfigured ? '已配置' : '未配置' }} · S3 凭据：{{ cdse.s3Configured ? '已配置' : '未配置' }}</p>
            <p class="pv-note">STAC：{{ cdse.stacUrl }}</p>
            <p class="pv-note">S3：{{ cdse.s3Endpoint }}（桶：{{ cdse.s3Bucket }}）</p>
            <p v-if="cdse.error" class="pv-note">最近校验错误：{{ cdse.error }}（当前仍使用公开 Element84/AWS COG 链路）</p>
            <p class="pv-note">{{ cdse.boundary }}</p>
          </div>
        </div>
        <p v-else class="pv-note">CDSE 通道加载中；未配置 OAuth/S3 凭据时不会发起匿名请求，现有遥感筛查链路不受影响。</p>
      </pv-panel-card>

      <!-- 曲线：过去 24h + 未来 120h -->
      <pv-panel-card class="pv-col-6" title="辐照度" tag="过去 24h + 未来 120h · W/m²" flush>
        <pv-e-chart :option="ghiOption" :height="230" />
        <div v-if="powerBaseline?.current" class="wx-power">
          <span>NASA POWER 历史基线（{{ powerBaseline.period?.start }}–{{ powerBaseline.period?.end }} · {{ powerBaseline.current.monthName }}）</span>
          <span>日均 GHI <b>{{ fmtNum(powerBaseline.current.ghiKwhM2Day, 2) }}</b> kWh/m²</span>
          <span>晴空 <b>{{ fmtNum(powerBaseline.current.clearSkyKwhM2Day, 2) }}</b> kWh/m²</span>
          <span>均温 <b>{{ fmtNum(powerBaseline.current.tempC, 1) }}</b> ℃</span>
          <span>风速 <b>{{ fmtNum(powerBaseline.current.windMs, 1) }}</b> m/s</span>
          <span class="wx-power-src">{{ powerStatusText(powerBaseline) }}</span>
        </div>
        <p v-if="powerBaseline?.note && powerBaseline.source !== 'nasa-power'" class="pv-note wx-power-note">{{ powerBaseline.note }}</p>
      </pv-panel-card>
      <pv-panel-card class="pv-col-6" title="温度" tag="环境 / 组件温度 · ℃" flush>
        <pv-e-chart :option="tempOption" :height="230" />
      </pv-panel-card>
      <pv-panel-card class="pv-col-6" title="风速与阵风" tag="m/s · 虚线为无人机门槛" flush>
        <pv-e-chart :option="windOption" :height="230" />
      </pv-panel-card>
      <pv-panel-card class="pv-col-6" title="降水与能见度" tag="mm/h · km" flush>
        <pv-e-chart :option="rainOption" :height="230" />
      </pv-panel-card>

      <!-- 逐日预报 -->
      <pv-panel-card class="pv-col-6" title="逐日预报" tag="北京时间" flush>
        <el-table :data="daily" size="small">
          <el-table-column prop="date" label="日期" width="90" />
          <el-table-column prop="weekday" label="星期" width="70" />
          <el-table-column prop="condition" label="天气" min-width="80" />
          <el-table-column label="气温" width="110">
            <template #default="{ row }">{{ row.tminC }} ~ {{ row.tmaxC }} ℃</template>
          </el-table-column>
          <el-table-column label="降水" width="80" align="right">
            <template #default="{ row }">{{ row.rainMm > 0 ? row.rainMm + ' mm' : '—' }}</template>
          </el-table-column>
          <el-table-column label="最大风" width="90" align="right">
            <template #default="{ row }">{{ row.windMaxMs }} m/s</template>
          </el-table-column>
          <el-table-column label="可飞" width="80" align="right">
            <template #default="{ row }">{{ row.flyableHours }} h</template>
          </el-table-column>
          <el-table-column label="日辐照" width="90" align="right">
            <template #default="{ row }">{{ row.ghiKwhM2 }} kWh/m²</template>
          </el-table-column>
          <el-table-column label="预警" min-width="80">
            <template #default="{ row }">
              <el-tag v-for="k in row.alertKinds" :key="k" size="small" type="warning" effect="plain" class="wx-day-alert">{{ alertName(k) }}</el-tag>
              <span v-if="!row.alertKinds.length">—</span>
            </template>
          </el-table-column>
        </el-table>
      </pv-panel-card>

      <!-- 气象过程 -->
      <pv-panel-card class="pv-col-6" title="气象过程" tag="演示注入 · 前后 30 分钟过渡">
        <template v-if="processes.length">
          <div v-for="p in processes" :key="p.id" class="wx-process">
            <el-tag size="small" type="warning" effect="light">{{ p.label }}</el-tag>
            <span class="pv-note">{{ p.startLocal }} ~ {{ p.endLocal }}（北京时间）</span>
          </div>
        </template>
        <p v-else class="pv-note">当前无注入过程，气象按气候基线跟随真实时间运行。</p>
        <p class="pv-note">注入仅影响模拟气象站；切换为 EC 数据源后不可注入。过程会同步影响组串电流、作业门槛与排程窗口。</p>
      </pv-panel-card>

      <!-- 气象修正诊断 -->
      <pv-panel-card class="pv-col-12" title="气象修正诊断" tag="按辐照与组件温度归一化到标准测试条件">
        <div class="wx-norm">
          <span>辐照 <b>{{ fmtNum(norm?.irradiance, 0) }}</b> W/m²</span>
          <span>组件温度 <b>{{ fmtNum(norm?.moduleTempC, 1) }}</b> ℃</span>
          <span>温度系数 <b>{{ fmtNum(norm?.tempFactor, 3) }}</b></span>
          <span>归一化系数 <b>{{ norm?.ok ? fmtNum(norm.factor, 3) : '—' }}</b></span>
          <el-tag v-if="norm && !norm.ok" type="warning" size="small">{{ norm.reason }}，比值暂不可比</el-tag>
          <el-tag v-else-if="kpi.livePr != null" type="success" size="small" effect="plain">实时 PR（归一）{{ kpi.livePr }}%</el-tag>
        </div>
        <el-table :data="arrayRows" size="small" class="wx-arrays">
          <el-table-column prop="id" label="方阵" width="80" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">{{ statusName(row.status) }}</template>
          </el-table-column>
          <el-table-column label="归一化电流比" width="120" align="right">
            <template #default="{ row }">{{ row.normRatio == null ? '—' : row.normRatio }}</template>
          </el-table-column>
          <el-table-column label="相对对照串损失" min-width="140">
            <template #default="{ row }">{{ row.lossText }}</template>
          </el-table-column>
        </el-table>
        <p class="pv-note">
          归一化电流比 = 归一化组串电流 ÷ 基准电流，再相对正常对照串中位数；已消除辐照与组件温度影响，低辐照时段仍可比较积灰程度。
          组串断路判据、积灰证据、复飞验证与「数据接入」回放均已按此口径修正。夜间与低辐照（&lt;200 W/m²）不做归一化比较，诊断给出“辐照不足”提示。
        </p>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Weather">
import { ArrowDown } from '@element-plus/icons-vue'
import useStationStore from '@/store/modules/station'
import useUserStore from '@/store/modules/user'
import { getWeatherSeries, getAirQuality, getPowerBaseline, getCnServices, getCdseHealth, injectWeather, clearWeatherProcess } from '@/api/weather'
import { errorMessage } from '@/utils/request'
import { PROCESS_KINDS, windLevel, alertTag, sourceLine, dailyRows } from '@/utils/weather'
import { useChartTheme } from '@/utils/chartTheme'

const router = useRouter()
const station = useStationStore()
const userStore = useUserStore()

const series = ref(null)
const airQuality = ref(null)
const airLoading = ref(false)
const powerBaseline = ref(null)
const cnServices = ref(null)
const cnLoading = ref(false)
const cdse = ref(null)
const cdseLoading = ref(false)
const error = ref('')
let timer = null

const AIR_SOURCE_TEXT = {
  'open-meteo-air-quality': 'Open-Meteo Air Quality（CAMS）',
  sample: '内置样例（非实时）',
  disabled: '已禁用'
}
function airSourceText(s) {
  return AIR_SOURCE_TEXT[s] || s || '未知'
}
function airTagType(level) {
  return { normal: 'success', elevated: 'warning', high: 'danger' }[level] || 'info'
}

async function loadAir(refresh = false) {
  airLoading.value = true
  try {
    const res = await getAirQuality(refresh)
    airQuality.value = res.data
  } catch {
    // 辅助数据不可用时不阻断主气象页
    if (refresh) airQuality.value = null
  } finally {
    airLoading.value = false
  }
}

function powerStatusText(p) {
  if (!p) return ''
  if (p.source === 'disabled') return '已禁用'
  if (p.status === 'fallback') return '上次缓存 · 非实时'
  if (p.source === 'nasa-power') return p.cache ? '在线基线 · 缓存' : '在线基线'
  return '离线快照（非实时）'
}

async function loadPower() {
  try {
    const res = await getPowerBaseline()
    powerBaseline.value = res.data
  } catch {
    // 历史基线不可用时不阻断主气象页
  }
}

function cnStatusText(p) {
  if (p.source === 'disabled') return '已禁用'
  if (p.status === 'config') return '缺少专属 API Host'
  if (p.status === 'sample') return p.configured ? '样例（非实时）' : '未配置 Key · 样例'
  if (p.status === 'fallback') return '获取失败 · 回退样例/缓存'
  if (p.status === 'stale') return '缓存（已过期）'
  if (p.source === p.provider) return p.cache === 'hit' ? '实时 · 缓存' : '实时'
  return p.source || '未知'
}
function cnTagType(p) {
  if (p.source === 'disabled') return 'info'
  if (p.status === 'config') return 'warning'
  if (p.source === p.provider && !p.stale) return 'success'
  return 'warning'
}

async function loadCn(refresh = false) {
  cnLoading.value = true
  try {
    const res = await getCnServices(refresh)
    cnServices.value = res.data
  } catch {
    if (refresh) cnServices.value = null
  } finally {
    cnLoading.value = false
  }
}

async function loadCdse(refresh = false) {
  cdseLoading.value = true
  try {
    const res = await getCdseHealth(refresh)
    cdse.value = res.data
  } catch {
    if (refresh) cdse.value = null
  } finally {
    cdseLoading.value = false
  }
}

function cdseStatusText() {
  if (!cdse.value) return '加载中'
  if (cdse.value.tokenReady) return cdse.value.tokenSource === 'online' ? '令牌在线可用' : '令牌缓存有效'
  if (cdse.value.tokenSource === 'error') return '令牌校验失败 · 已降级'
  return cdse.value.oauthConfigured ? '已配置 · 未校验令牌' : '未配置 OAuth 凭据'
}

function cdseTagType() {
  if (cdse.value?.tokenReady) return 'success'
  if (cdse.value?.tokenSource === 'error') return 'danger'
  return 'warning'
}

const cur = computed(() => series.value?.current || {})
const op = computed(() => series.value?.operational || {})
const alerts = computed(() => series.value?.alerts || [])
const outlook = computed(() => series.value?.outlook || [])
const norm = computed(() => series.value?.normalize || {})
const daily = computed(() => dailyRows(series.value?.daily || []))
const processes = computed(() => series.value?.processes || [])
const isEc = computed(() => series.value?.source === 'ec')
const hasProcess = computed(() => processes.value.length > 0)
const kpi = computed(() => station.kpi)
const cellMode = ref('24h')

const ALERT_KIND_NAMES = { sandstorm: '沙尘', gale: '大风', rain: '降水', heat: '高温', cold: '寒潮' }
function alertName(key) {
  return ALERT_KIND_NAMES[key] || key
}

const sourceText = computed(() => (series.value ? sourceLine(series.value) : '正在加载气象数据…'))
const arrayRows = computed(() => station.arrays.map(a => ({
  id: a.id,
  status: a.status,
  normRatio: a.normRatio,
  lossText: a.normRatio == null
    ? '—'
    : Math.max(0, (1 - a.normRatio) * 100) < 0.05
      ? '与对照一致'
      : `约 ${Math.round(Math.max(0, (1 - a.normRatio) * 100) * 10) / 10}%`
})))

function statusName(status) {
  return { normal: '正常', warning: '预警', fault: '故障' }[status] || status
}

function fmtNum(v, digits = 1) {
  return Number.isFinite(Number(v)) ? Number(v).toFixed(digits) : '—'
}

async function load() {
  try {
    const res = await getWeatherSeries()
    series.value = res.data
    error.value = ''
  } catch (err) {
    error.value = errorMessage(err)
  }
}

async function onInject(kind) {
  const data = await station.injectWeather(kind, 2)
  if (data !== null) load()
}

async function onClear() {
  const data = await station.clearWeatherProcess()
  if (data !== null) load()
}

onMounted(() => {
  load()
  loadAir()
  loadPower()
  loadCn()
  loadCdse()
  timer = setInterval(load, 60000)
})
onUnmounted(() => {
  if (timer) clearInterval(timer)
})
// keep-alive 页签切回时立即刷新
onActivated(() => {
  load()
  loadAir()
  loadPower()
  loadCn()
  loadCdse()
})

/* ---------- 图表 ---------- */
const chartTheme = useChartTheme()

const timeline = computed(() => {
  const hist = series.value?.history || []
  const fut = series.value?.hourly || []
  return {
    labels: [...hist.map(p => (p.ts || '').slice(11, 16)), ...fut.map(p => (p.ts || '').slice(11, 16))],
    histLen: hist.length,
    hist,
    fut
  }
})

function baseAxis() {
  const t = chartTheme.value
  const tl = timeline.value
  return {
    grid: { left: 42, right: 16, top: 22, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: t.tooltipBg,
      borderColor: t.axis,
      textStyle: { color: t.text, fontSize: 12 }
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: tl.labels,
      axisLabel: { color: t.text, fontSize: 11, interval: Math.max(1, Math.round(tl.labels.length / 12)) },
      axisLine: { lineStyle: { color: t.axis } },
      axisTick: { show: false }
    },
    yAxis: {
      type: 'value',
      nameTextStyle: { color: t.text },
      axisLabel: { color: t.text, fontSize: 11 },
      splitLine: { lineStyle: { color: t.line } }
    }
  }
}

function nowMark() {
  const t = chartTheme.value
  return {
    silent: true,
    symbol: 'none',
    data: [{ xAxis: timeline.value.histLen - 1 }],
    lineStyle: { color: t.axis, type: 'dashed', width: 1 },
    label: { color: t.text, formatter: '现在', fontSize: 11 }
  }
}

const ghiOption = computed(() => {
  const tl = timeline.value
  const opt = baseAxis()
  opt.yAxis.name = 'W/m²'
  opt.series = [{
    type: 'line',
    smooth: true,
    showSymbol: false,
    data: [...tl.hist.map(p => p.ghi), ...tl.fut.map(p => p.ghi)],
    lineStyle: { color: '#f59e0b', width: 2 },
    itemStyle: { color: '#f59e0b' },
    areaStyle: { color: 'rgba(245, 158, 11, 0.12)' },
    markLine: nowMark()
  }]
  return opt
})

const tempOption = computed(() => {
  const tl = timeline.value
  const t = chartTheme.value
  const opt = baseAxis()
  opt.legend = { data: ['环境温度', '组件温度'], textStyle: { color: t.text }, top: 0, right: 8, itemWidth: 14 }
  opt.yAxis.name = '℃'
  opt.series = [
    {
      name: '环境温度',
      type: 'line',
      smooth: true,
      showSymbol: false,
      data: [...tl.hist.map(p => p.tempC), ...tl.fut.map(p => p.tempC)],
      lineStyle: { color: t.series[0], width: 2 },
      itemStyle: { color: t.series[0] }
    },
    {
      name: '组件温度',
      type: 'line',
      smooth: true,
      showSymbol: false,
      data: [...tl.hist.map(p => p.moduleTempC), ...tl.fut.map(p => p.moduleTempC)],
      lineStyle: { color: '#ef4444', width: 1.5, type: 'dashed' },
      itemStyle: { color: '#ef4444' }
    }
  ]
  opt.series[0].markLine = nowMark()
  return opt
})

const windOption = computed(() => {
  const tl = timeline.value
  const t = chartTheme.value
  const opt = baseAxis()
  opt.legend = { data: ['平均风', '阵风'], textStyle: { color: t.text }, top: 0, right: 8, itemWidth: 14 }
  opt.yAxis.name = 'm/s'
  opt.series = [
    {
      name: '平均风',
      type: 'line',
      smooth: true,
      showSymbol: false,
      data: [...tl.hist.map(p => p.windMs), ...tl.fut.map(p => p.windMs)],
      lineStyle: { color: t.series[0], width: 2 },
      itemStyle: { color: t.series[0] },
      markLine: {
        silent: true,
        symbol: 'none',
        lineStyle: { color: '#ef4444', type: 'dashed', width: 1 },
        label: { color: '#ef4444', fontSize: 10, formatter: '{b} {c}' },
        data: [{ yAxis: 8, name: '平均风上限' }, { yAxis: 12, name: '阵风上限' }]
      }
    },
    {
      name: '阵风',
      type: 'line',
      smooth: true,
      showSymbol: false,
      data: [...tl.hist.map(p => p.gustMs), ...tl.fut.map(p => p.gustMs)],
      lineStyle: { color: '#a855f7', width: 1.5, type: 'dashed' },
      itemStyle: { color: '#a855f7' },
      markLine: nowMark()
    }
  ]
  return opt
})

const rainOption = computed(() => {
  const tl = timeline.value
  const t = chartTheme.value
  const opt = baseAxis()
  opt.legend = { data: ['降水', '能见度'], textStyle: { color: t.text }, top: 0, right: 8, itemWidth: 14 }
  opt.yAxis.name = 'mm/h'
  opt.yAxis.max = v => Math.max(2, Math.ceil(v.max + 1))
  opt.series = [
    {
      name: '降水',
      type: 'bar',
      data: [...tl.hist.map(p => p.precipMm), ...tl.fut.map(p => p.precipMm)],
      itemStyle: { color: '#38bdf8' },
      barMaxWidth: 6
    },
    {
      name: '能见度',
      type: 'line',
      yAxisIndex: 0,
      smooth: true,
      showSymbol: false,
      data: [...tl.hist.map(p => p.visKm), ...tl.fut.map(p => p.visKm)],
      lineStyle: { color: t.series[1], width: 1.5, type: 'dotted' },
      itemStyle: { color: t.series[1] }
    }
  ]
  opt.series[1].markLine = nowMark()
  return opt
})
</script>

<style lang="scss" scoped>
.pv-strip {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;

  .attribution {
    margin-inline-start: auto;
  }
}

.pv-alert-bar {
  margin-bottom: var(--space-4);
}

.wx-main {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
  margin-bottom: var(--space-3);

  .wx-temp {
    font-size: var(--text-3xl);
    font-weight: 600;
    color: var(--text-primary);

    i {
      margin-left: 2px;
      font-size: var(--pv-size);
      font-style: normal;
      color: var(--text-secondary);
    }
  }

  .wx-desc {
    font-size: var(--pv-small);
    color: var(--text-secondary);
  }
}

.wx-now .pv-kv {
  /* 全局 .pv-kv 是「键 值」两列栅格，这里每行是一个 li，改为单列避免标签被压成竖排 */
  grid-template-columns: minmax(0, 1fr);
  gap: 0;
}

.pv-kv li {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  padding: 4px 0;
  border-bottom: 1px dashed var(--border-lighter);
  font-size: var(--pv-small);

  &:last-child {
    border-bottom: 0;
  }

  span {
    color: var(--text-secondary);
  }

  b {
    font-weight: 600;
    color: var(--text-primary);
  }
}

.hold-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2) 0;
  font-size: var(--pv-size);
  font-weight: 600;
  color: var(--text-primary);
}

.wx-cells {
  display: grid;
  grid-template-columns: repeat(24, minmax(0, 1fr));
  gap: 2px;
  margin: var(--space-2) 0;

  i {
    height: 14px;
    border-radius: 3px;

    &.ok {
      background: var(--pv-ok, #22c55e);
    }

    &.clean {
      background: var(--pv-warn, #f59e0b);
    }

    &.bad {
      background: var(--pv-danger, #ef4444);
    }
  }
}

.wx-alert {
  padding: var(--space-2) 0;

  + .wx-alert {
    border-top: 1px solid var(--border-lighter);
  }

  .pv-note {
    margin: var(--space-1) 0 0;
  }
}

.wx-outlook {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;

  .wx-outlook-range {
    font-size: var(--pv-size);
    font-weight: 600;
    color: var(--text-primary);
  }

  .pv-note {
    margin: 0;
  }
}

.wx-cell-toggle {
  margin: var(--space-2) 0 var(--space-1);
}

.wx-day-alert {
  margin-right: 4px;
}

.wx-process {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1) 0;
}

.wx-norm {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  flex-wrap: wrap;
  margin-bottom: var(--space-3);
  font-size: var(--pv-size);
  color: var(--text-secondary);

  b {
    color: var(--text-primary);
    font-weight: 600;
  }
}

.wx-power {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px var(--space-3);
  padding-top: var(--space-2);
  border-top: 1px dashed var(--border-lighter);
  font-size: var(--pv-small);
  color: var(--text-secondary);

  b {
    color: var(--text-primary);
    font-weight: 600;
  }

  .wx-power-src {
    color: var(--text-secondary);
  }
}

.wx-power-note {
  margin: var(--space-1) 0 0;
}

.wx-air {
  display: flex;
  align-items: center;
  gap: var(--space-2) var(--space-4);
  flex-wrap: wrap;
  margin-bottom: var(--space-2);
  font-size: var(--pv-small);
  color: var(--text-secondary);

  b {
    color: var(--text-primary);
    font-weight: 600;
  }
}

.cn-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
  margin-bottom: var(--space-2);
}

.cn-item {
  padding: var(--space-3);
  border: 1px solid var(--border-light, rgba(128, 128, 128, 0.16));
  border-radius: var(--radius-md, 8px);
  background: var(--bg-elevated, transparent);
}

.cn-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
  font-size: var(--pv-size);
  color: var(--text-primary);
}

@media screen and (max-width: 900px) {
  .cn-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media screen and (max-width: 768px) {
  .wx-cells {
    grid-template-columns: repeat(12, minmax(0, 1fr));

    i {
      height: 10px;
    }
  }
}
</style>
