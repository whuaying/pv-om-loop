<template>
  <div class="app-container pv-page pv-mobile-page">
    <FlightStrip />
    <pv-page-header title="移动端运维视图" description="工单处理 · 拍照取证 · 申请复核">
      <template #actions>
        <el-button size="small" type="primary" plain @click="goDual">007 回放 ↗</el-button>
      </template>
    </pv-page-header>

    <div class="pv-grid">
      <!-- 左列：现场作业 -->
      <div class="pv-stack pv-col-5">
        <el-select
          v-model="selectedId"
          aria-label="选择工单"
          placeholder="选择工单"
          class="pv-mobile-select"
        >
          <el-option v-for="x in station.workOrders" :key="x.id" :label="`${x.code} · ${x.status}`" :value="x.id" />
        </el-select>

        <!-- 气象速览与作业状态：随 /api/state 轮询刷新 -->
        <div class="pv-strip wx-strip">
          <el-icon><sunny /></el-icon>
          <span class="wx-line">{{ weatherLine }}</span>
          <el-tag :type="work.flightOk ? 'success' : 'danger'" size="small" effect="light">
            {{ work.flightOk ? '无人机可飞' : '无人机暂缓' }}
          </el-tag>
          <el-tag :type="work.cleaningOk ? 'success' : 'warning'" size="small" effect="light">
            {{ work.cleaningOk ? '可清洁作业' : '清洁暂缓' }}
          </el-tag>
          <el-button link type="primary" class="wx-more" @click="router.push('/inspection/weather')">详情</el-button>
        </div>
        <el-alert
          v-if="work.worst"
          type="warning"
          :title="work.worst + '：无人机与户外作业受限，请注意安全'"
          show-icon
          :closable="false"
          role="alert"
        />
        <div v-if="holdNote" class="pv-strip wx-hold-strip">
          <b>{{ holdNote }}</b>
        </div>

        <!-- 离线待办 -->
        <div v-if="queueCount > 0" class="pv-strip mobile-sync-strip" role="status" aria-live="polite">
          <b><span aria-hidden="true">⟳</span> 此设备待同步 {{ queueCount }} 条</b>
          <span>
            <el-button link type="primary" @click="station.flushQueue()">同步待办</el-button>
            <el-button link @click="station.dropQueued()">放弃首条</el-button>
          </span>
        </div>

        <template v-if="o">
          <!-- 工单与导航 -->
          <pv-panel-card>
            <h3 class="pv-mobile-title">{{ o.title }}</h3>
            <div class="pv-mobile-meta">
              <span class="pv-mono">{{ o.code }}</span> · {{ o.priority }} ·
              <pv-status-tag :status="o.status" />
            </div>
            <div v-if="o.zone" class="pv-proof">仅限 {{ o.zone }} · 预算 {{ o.estimate.cost.toFixed(2) }} 元 · {{o.estimate.water}} m³ <field-record :order="o" :key="o.id" /></div>
            <div class="pv-nav-row mobile-nav-card">
              <div class="pv-nav-text">
                <b>{{ nav.distanceM ?? '—' }} 米 · 约 {{ nav.etaMin ?? '—' }} 分钟</b>
                <div class="pv-note">{{ nav.route }}</div>
              </div>
              <el-button size="small" @click="showNav">模拟路线 ↗</el-button>
            </div>
            <div class="pv-note">{{ o.location }}</div>
          </pv-panel-card>

          <!-- 处理步骤与拍照 -->
          <pv-panel-card>
            <el-collapse class="pv-safety" v-model="openSafety">
              <el-collapse-item title="现场安全与处置建议">
                <p class="pv-safety-text">按现场安全规程执行断电验电等必要确认。{{ o.recommendation }}</p>
              </el-collapse-item>
            </el-collapse>

            <h3 class="pv-section-title">处理步骤</h3>
            <div v-for="(label, i) in steps" :key="label + i" class="pv-step" :class="{ 'is-done': i < stepIndex, 'is-active': i === stepIndex }">
              <span class="pv-step-num">{{ i < stepIndex ? '✓' : i + 1 }}</span>
              <span>{{ label }}</span>
              <small>{{ i < stepIndex ? '已完成' : i === stepIndex ? '当前步骤' : '待开始' }}</small>
            </div>

            <label class="photo-btn" :class="{ 'is-busy': uploading }">
              <span aria-hidden="true">＋</span> {{ uploading ? '正在处理照片…' : '拍摄现场照片或从相册选择' }}
              <input hidden type="file" accept="image/*" capture="environment" @change="onPhoto">
            </label>
            <el-button v-if="o.hasPhoto" class="pv-photo-view" size="small" :loading="photoLoading" @click="viewPhoto">查看照片</el-button>
            <div class="pv-note photo-guidance">每单保留最新一张；断网时先存于本机，联网后同步</div>

            <div v-if="o.recoveryMetrics" class="pv-proof">{{ metricsText(o.recoveryMetrics) }}</div>

            <div class="pv-mobile-actions-bar">
              <pv-order-actions :order="o" class="pv-mobile-actions" />
            </div>
          </pv-panel-card>

          <!-- 通知中心 -->
          <pv-panel-card title="通知中心" flush>
            <el-collapse v-model="openNotifications">
              <el-collapse-item name="notifications" :title="`通知与同步消息 · ${notifications.length} 条`">
                <ul v-if="notifications.length" class="pv-msg-list">
                  <li v-for="(l, i) in notifications" :key="l.id + i" class="pv-msg-item">
                    <b>{{ l.action }}</b>
                    <span class="pv-note">{{ l.summary }}</span>
                  </li>
                </ul>
                <div v-else class="pv-note pv-msg-empty">暂无通知</div>
              </el-collapse-item>
            </el-collapse>
          </pv-panel-card>
        </template>

        <pv-panel-card v-else>
          <app-empty-state text="暂无工单，请先完成 AI 缺陷确认。" />
        </pv-panel-card>
      </div>

      <!-- 右列：演示说明与详情 -->
      <pv-panel-card class="pv-col-7" title="演示操作说明">
        <p class="pv-note">本页与工单中心同步。可按“派发 → 接单 → 到达 → 处理 → 复飞 → 关闭”逐步点击，也可在演示控制台启动自动巡演。</p>
        <template v-if="o">
          <el-collapse v-model="openHistory" class="mobile-secondary-details">
            <el-collapse-item name="history" title="工单详情与流转历史">
              <pv-order-detail :order="o" />
              <h3 class="pv-section-title">流转时间线</h3>
              <div class="pv-timeline">
                <div v-for="(e, i) in o.events" :key="e.ts + i" class="pv-tl-item">
                  <div class="pv-tl-time">{{ e.ts }}</div>
                  <b>{{ e.action }}</b>
                  <div v-if="e.note" class="pv-note">{{ e.note }}</div>
                </div>
              </div>
            </el-collapse-item>
          </el-collapse>
        </template>
      </pv-panel-card>
    </div>

    <!-- 照片查看 -->
    <el-dialog v-model="photoVisible" title="现场照片" width="min(720px, 92vw)" destroy-on-close>
      <el-image v-if="photoUrl" :src="photoUrl" fit="contain" class="pv-photo" hide-on-click-modal />
    </el-dialog>
  </div>
</template>

<script setup name="Mobile">
import FlightStrip from '@/components/FlightStrip.vue'
import { ElMessage } from 'element-plus'
import FieldRecord from '@/components/FieldRecord.vue'
import { Sunny } from '@element-plus/icons-vue'
import useStationStore from '@/store/modules/station'
import { queueLength } from '@/utils/offlineQueue'
import { labRoute } from '@/utils/lab'
import { metricsText } from '@/utils/status'
import { getPhoto } from '@/api/station'
import { errorMessage } from '@/utils/request'
import { mobileWeatherLine, mobileWorkStatus } from '@/utils/weather'

const router = useRouter()
const station = useStationStore()
const openSafety = ref([])
const openHistory = ref([])
const openNotifications = ref([])

const o = computed(() => station.workOrder(station.selectedWO) || station.workOrders[0])

/* ---------- 气象速览与作业状态（来自 /api/state，随轮询刷新） ---------- */
const weatherLine = computed(() => mobileWeatherLine(station.station.weather || {}))
const work = computed(() => mobileWorkStatus(station.station.weather || {}))
// 当前工单关联的复飞任务被气象暂缓时，向现场人员解释原因
const holdNote = computed(() => {
  const wo = o.value
  if (!wo) return ''
  const verify = station.missions.find(m => m.workOrderId === wo.id && m.type === 'verify' && m.weatherHold && m.status !== 'completed')
  return verify ? `复飞验证任务气象暂缓：${verify.weatherHold}；现场等待或先处理其他工单。` : ''
})

const stepIndex = computed(() => ({ 待派发: 0, 待接单: 1, 已接单: 2, 已到达: 3, 处理中: 4, 待复核: 5, 已关闭: 6 }[o.value?.status] ?? 0))

// 第 6 步文案随复飞状态变化，最后一步为关闭
const steps = computed(() => {
  const cur = o.value
  if (!cur) return []
  return [
    '派发工单',
    '人员接单',
    '到达现场',
    '开始处理',
    '现场处理与拍照提交',
    cur.status === '已关闭' ? '复飞验收完成' : cur.verifyPassed ? '复飞通过，等待验收' : '复飞验证',
    '关闭'
  ]
})

// 场内导航：随道路通行状态与 A05/A06 清洁通道变化
const nav = computed(() => {
 const info=labRoute(station.road, o.value?.kind==='dust')
 return o.value?.zone ? {...info,route:info.route.replace('A05/A06',o.value.zone)}:info
})

function showNav() {
  ElMessage.info('路线示意 · 待测绘　'+nav.value.route)
}

/** 入口：跳转 GIS 页并直接打开三维双光巡检视图 */
function goDual() {
  router.push({ path: '/inspection/gis', query: { view: 'dual' } })
}

/* ---------- 工单选择 ---------- */
const selectedId = computed({
  get: () => o.value?.id,
  set: v => station.selectWO(v)
})

/* ---------- 离线待办（localStorage 非响应式，借 store 状态触发重算） ---------- */
const queueCount = computed(() => {
  void station.loaded
  void station.offline
  return queueLength()
})

/* ---------- 拍照上传与查看 ---------- */
const uploading = ref(false)
const photoLoading = ref(false)
const photoVisible = ref(false)
const photoUrl = ref('')

async function onPhoto(e) {
  const file = e.target.files?.[0]
  e.target.value = ''
  if (!file) return
  uploading.value = true
  try {
    await station.uploadPhoto(file, o.value.id)
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    uploading.value = false
  }
}

async function viewPhoto() {
  if (!o.value) return
  photoLoading.value = true
  try {
    const res = await getPhoto(o.value.id)
    if (!res.data) {
      ElMessage.info('照片暂不可用')
      return
    }
    photoUrl.value = res.data
    photoVisible.value = true
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    photoLoading.value = false
  }
}

/* ---------- 通知中心 ---------- */
const notifications = computed(() => station.integrationLogs.filter(l => l.connector === 'message').slice(0, 4))
</script>

<style lang="scss" scoped>
.pv-mobile-select {
  width: 100%;
}

.pv-mobile-select :deep(.el-select__wrapper) {
  min-height: 48px;
  border: 1px solid var(--border-base);
}

/* 气象速览条与暂缓提示 */
.wx-strip {
  align-items: center;
  gap: var(--space-2);

  .wx-line {
    flex: 1;
    min-width: 0;
    font-size: var(--pv-small);
    color: var(--text-regular);
    overflow-wrap: anywhere;
  }

  .wx-more {
    flex-shrink: 0;
  }
}

.wx-hold-strip {
  b {
    color: var(--pv-warn, #d97706);
    font-size: var(--pv-small);
    line-height: 1.6;
  }
}

.pv-mobile-title {
  margin: 0;
  font-size: var(--pv-large);
  font-weight: 600;
  line-height: 1.35;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}

.pv-mobile-meta {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  flex-wrap: wrap;
  margin-top: 2px;
  font-size: var(--pv-small);
  color: var(--text-secondary);
}

.pv-nav-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin: var(--space-3) 0;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-surface-2);

  .pv-nav-text {
    min-width: 0;

    b {
      font-size: var(--pv-size);
      color: var(--text-primary);
    }
  }
}

.mobile-nav-card {
  border: 1px solid var(--border-base);
}

.mobile-nav-card .pv-nav-text b {
  display: inline-block;
  padding: 5px 8px;
  border-radius: var(--radius-sm);
  background: var(--pv-info-bg);
  color: var(--pv-info);
  font-size: var(--text-lg);
}

.pv-section-title {
  margin: var(--space-3) 0 var(--space-2);
  font-size: var(--pv-size);
  font-weight: 600;
  color: var(--text-primary);
}

.pv-safety {
  margin-bottom: var(--space-2);

  .pv-safety-text {
    margin: 0;
    font-size: var(--pv-size);
    line-height: 1.7;
    color: var(--text-regular);
    overflow-wrap: anywhere;
  }
}

/* 拍照：虚线边框通栏按钮 */
.photo-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  margin-top: var(--space-2);
  min-height: 56px;
  padding: var(--space-3);
  border: 2px dashed var(--pv-accent);
  border-radius: var(--radius-md);
  background: var(--pv-accent-bg);
  color: var(--text-primary);
  font-size: var(--text-md);
  font-weight: 700;
  cursor: pointer;
  user-select: none;
  transition: border-color var(--transition-fast) var(--ease-in-out), color var(--transition-fast) var(--ease-in-out), background-color var(--transition-fast) var(--ease-in-out);

  &:hover {
    border-color: var(--color-primary);
    color: var(--color-primary);
    background: var(--bg-hover);
  }

  &:focus-within {
    outline: 3px solid var(--color-primary);
    outline-offset: 2px;
  }

  span {
    margin-right: var(--space-2);
    font-size: 22px;
    line-height: 1;
  }

  &.is-busy {
    pointer-events: none;
    opacity: 0.6;
  }
}

.pv-photo-view {
  margin-top: var(--space-2);
  min-height: 44px;
}

.photo-guidance {
  margin-top: var(--space-1);
  line-height: 1.5;
}

/* 窄屏时操作区固定在底部，页面底部留出空间 */
.pv-mobile-actions-bar {
  position: sticky;
  bottom: 0;
  z-index: 5;
  margin: var(--space-3) calc(var(--space-5) * -1) calc(var(--space-4) * -1);
  padding: var(--space-3) var(--space-5) calc(var(--space-3) + env(safe-area-inset-bottom));
  border-top: 1px solid var(--border-base);
  background: var(--bg-surface);
  box-shadow: 0 -6px 18px rgba(15, 23, 42, 0.08);

  :deep(.el-button) {
    min-height: 48px;
    padding-inline: var(--space-4);
    font-size: var(--text-md);
    font-weight: 700;
  }
}

.mobile-sync-strip {
  border: 2px solid var(--pv-warn-edge);
  background: var(--pv-warn-bg);
  color: var(--text-primary);
}

.mobile-sync-strip b span {
  display: inline-grid;
  place-items: center;
  width: 22px;
  height: 22px;
  margin-right: 5px;
  border: 1px solid currentColor;
  border-radius: 50%;
  font-size: 16px;
}

@media screen and (max-width: 768px) {
  .pv-mobile-page {
    padding: var(--space-3) var(--space-3) calc(96px + env(safe-area-inset-bottom));
  }

  .pv-mobile-actions-bar {
    position:fixed; bottom:0; margin:0; z-index:30;
    padding-inline: var(--space-3);
  }

  .pv-mobile-actions-bar :deep(.pv-order-actions) {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  }
}

.pv-msg-list {
  margin: 0;
  padding: var(--space-1) 0 0;
  list-style: none;
}

.pv-msg-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-2) 0;

  + .pv-msg-item {
    border-top: 1px solid var(--border-lighter);
  }

  b {
    font-size: var(--pv-size);
    font-weight: 600;
    color: var(--text-primary);
  }
}

.pv-msg-empty {
  padding: var(--space-2) 0;
}
</style>
