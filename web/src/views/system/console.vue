<template>
  <div class="app-container pv-page">
    <pv-page-header title="展位 / 竞赛演示控制台" description="支持一键自动巡演、手动分支场景和数据重置" />

    <div class="pv-grid console-grid">
      <!-- 自动巡演 -->
      <pv-panel-card class="pv-col-6 tour-panel" title="自动巡演" :tag="tour.running ? (tour.paused ? '已暂停' : '巡演进行中') : '约 1–2 分钟'">
        <p class="pv-note">从故障注入到工单关闭，自动演示完整巡检流程。任务已加速，重复注入或确认不会生成重复工单。</p>
        <div v-if="tour.running" class="pv-proof tour-step">当前步骤：{{ tour.step }}</div>
        <div class="tour-actions">
          <el-button v-if="!tour.running" v-hasPermi="['sim:reset']" type="primary" @click="tour.start()">
            <PvGlyph name="guide" /> 启动自动闭环演示
          </el-button>
          <template v-else>
            <el-button type="primary" @click="tour.togglePause()">{{ tour.paused ? '继续' : '暂停' }}</el-button>
            <el-button @click="tour.requestSkip()">跳过等待</el-button>
            <el-button type="danger" plain @click="stopTour">终止</el-button>
          </template>
          <el-button v-hasPermi="['sim:reset']" text type="danger" @click="resetDemo">重置数据</el-button>
        </div>
      </pv-panel-card>

      <!-- 手动异常注入 -->
      <pv-panel-card class="pv-col-6" title="手动异常注入">
        <div class="inject-list">
          <button v-hasPermi="['sim:trigger']" type="button" @click="station.trigger('fuse')">
            <PvGlyph name="power" />组串熔断器/连接器故障<PvGlyph name="arrow" />
          </button>
          <button v-hasPermi="['sim:trigger']" type="button" @click="station.trigger('dust')">
            <PvGlyph name="sun" />沙尘暴后大面积积灰<PvGlyph name="arrow" />
          </button>
          <button v-hasPermi="['mission:create']" type="button" @click="station.createMission('inspect', station.targetArray)">
            <PvGlyph name="pv-drone" />手动创建巡检任务<PvGlyph name="arrow" />
          </button>
        </div>
        <p class="pv-note inject-note">所有异常、影像、IV 曲线、人员和工单均为模拟数据；接口按真实设备接入设计。</p>
      </pv-panel-card>

      <!-- 气象过程注入 -->
      <pv-panel-card class="pv-col-6" title="气象过程注入">
        <div class="inject-list">
          <el-button v-hasPermi="['sim:trigger']" type="warning" plain @click="injectWeather('sandstorm')">沙尘暴（能见度骤降）</el-button>
          <el-button v-hasPermi="['sim:trigger']" type="warning" plain @click="injectWeather('gale')">大风（无人机暂缓）</el-button>
          <el-button v-hasPermi="['sim:trigger']" type="warning" plain @click="injectWeather('rain')">降水（低温转降雪）</el-button>
          <el-button v-hasPermi="['sim:trigger']" type="warning" plain @click="injectWeather('heatwave')">高温热浪</el-button>
          <el-button v-hasPermi="['sim:trigger']" type="warning" plain @click="injectWeather('coldwave')">寒潮降温</el-button>
          <el-button v-hasPermi="['sim:trigger']" @click="clearWeather">恢复正常气象</el-button>
        </div>
        <p class="pv-note inject-note">气象过程持续 2 小时，前后 30 分钟过渡；会触发预警告警与作业暂缓。仅模拟气象站模式可用，EC 数据源下不可注入。</p>
      </pv-panel-card>

      <!-- 五分钟闭环演练入口 -->
      <pv-panel-card class="pv-col-6" title="五分钟闭环演练">
        <p class="pv-note">值班长视角：两类告警 → 作业窗口 → 排程派发 → 007 大场景实时跟踪与大风暂缓 → AI 诊断与移动处置 → 复飞核验 → 清洗经济决策。使用独立演练库与虚拟时钟，不改动当前演示数据。</p>
        <div class="tour-actions">
          <el-button type="primary" @click="startLoop(true)">一键自动演示</el-button>
          <el-button @click="startLoop(false)">手动实操</el-button>
        </div>
      </pv-panel-card>

      <!-- 演示脚本：点击跳到对应页面 -->
      <pv-panel-card class="pv-col-12">
        <details class="pv-fold">
          <summary>演示脚本 <small>{{ steps.length }} 步</small></summary>
          <div class="script-list">
            <button v-for="(s, i) in steps" :key="i" type="button" class="pv-script-item" title="打开对应页面" @click="goStep(i)">
              <span class="pv-script-idx">{{ i + 1 }}</span>
              <span>{{ s }}</span>
            </button>
          </div>
        </details>
        <details class="pv-fold">
          <summary>预留真实接入接口 <small>{{ apiTargets.length }} 项</small></summary>
          <div class="api-tags">
            <el-tag v-for="x in apiTargets" :key="x" type="info" effect="plain">{{ x }}</el-tag>
          </div>
        </details>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Console">
import { ElMessageBox } from 'element-plus'
import useStationStore from '@/store/modules/station'
import useTourStore from '@/store/modules/tour'
import useLoopStore from '@/store/modules/loop'

const router = useRouter()
const station = useStationStore()
const tour = useTourStore()
const loop = useLoopStore()

async function startLoop(auto) {
  if (loop.active) {
    if (auto) loop.setAuto(); else loop.toManual()
    loop.folded = false
    return
  }
  await loop.start({ auto })
}

/** 演示脚本步骤与旧版一致；第二步注入目标取自设备台账 */
const steps = computed(() => [
  '重置为干净演示数据',
  `注入 ${station.assetBook?.target || ''} 组串断路故障`,
  '自动创建无人机复核任务',
  '等待 AI 生成缺陷与组件定位',
  '确认缺陷并生成工单',
  '完成派发、接单、到达、处理',
  '自动复飞验证并恢复电流',
  '关闭工单并输出报告'
])

// 每个步骤对应的页面（与 useTourStore 的巡演动线一致）
const STEP_VIEWS = ['overview', 'monitor', 'missions', 'ai', 'ai', 'orders', 'missions', 'report']
const VIEW_ROUTES = {
  overview: '/index',
  monitor: '/inspection/monitor',
  missions: '/inspection/missions',
  ai: '/diagnosis/ai',
  orders: '/diagnosis/orders',
  report: '/analysis/report'
}

function goStep(i) {
  router.push(VIEW_ROUTES[STEP_VIEWS[i]])
}

async function stopTour() {
  try {
    await ElMessageBox.confirm('终止当前自动巡演？后台已创建的任务会继续执行。', '终止巡演', { type: 'warning' })
  } catch {
    return
  }
  tour.stop()
}

function injectWeather(kind) {
  station.injectWeather(kind, 2)
}

function clearWeather() {
  station.clearWeatherProcess()
}

async function resetDemo() {
  try {
    await ElMessageBox.confirm('重置共享演示数据？设备台账将保留。如需恢复样例，请进入设备台账。', '重置数据', { type: 'warning' })
  } catch {
    return
  }
  station.resetDemo()
}

/** 预留真实接入接口清单（文案照旧版） */
const apiTargets = ['MQTT 遥测网关', 'Modbus 逆变器/汇流箱', 'IEC 104 升压站', '无人机机巢云API', '机器人平台', '真实AI识别服务', '飞书/短信通知', '企业工单系统']
</script>

<style lang="scss" scoped>
.tour-panel {
  display: flex;
  flex-direction: column;
}

.tour-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: auto;
  padding-top: var(--space-4);

  .el-button + .el-button {
    margin-left: 0;
  }

  .pv-glyph {
    margin-right: var(--space-2);
  }
}

.tour-step {
  margin-top: var(--space-3);
}

.inject-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.inject-list > button:not(.el-button) {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: 10px var(--space-2);
  width: 100%;
  text-align: left;
  background: transparent;
  border: none;
  border-radius: var(--radius-md);
  color: var(--text-primary);
  font: inherit;
  font-size: var(--pv-size);
  cursor: pointer;

  .pv-glyph:first-child { color: var(--color-primary); }
  .pv-glyph:last-child { color: var(--text-secondary); margin-left: auto; }
  &:hover, &:focus-visible {
    background: var(--bg-surface-2);
    color: var(--color-primary);
    .pv-glyph:last-child { color: inherit; }
  }
}
.inject-list .el-button {
  width: 100%;
  margin-left: 0;
  justify-content: flex-start;
}

.inject-note {
  margin-top: var(--space-3);
}

.script-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
  padding-block: var(--space-2) var(--space-4);

  .pv-script-idx { flex: none; }
  .pv-script-item { overflow-wrap: anywhere; }
  @media (max-width: 800px) { grid-template-columns: minmax(0, 1fr); }
}

.api-tags {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding-top: var(--space-2);
}
</style>
