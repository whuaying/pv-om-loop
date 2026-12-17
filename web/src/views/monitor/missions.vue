<template>
  <div class="app-container pv-page">
    <FlightStrip />
    <pv-page-header more-permission="mission:create" more-label="新建巡检" more-primary title="无人机 / 机器人任务中心" description="自动机巢、航线规划、巡检进度、复飞验证">
      <template #more>
        <el-button v-hasPermi="['mission:create']" type="primary" @click="station.createMission('inspect', station.targetArray)">
          {{ station.targetArray }} 故障复核飞行
        </el-button>
        <el-button v-hasPermi="['mission:create']" @click="station.createMission('inspect', 'A05-A06')">积灰普查飞行</el-button>
      </template>
    </pv-page-header>

    <div class="pv-grid">
      <pv-panel-card class="pv-col-7" title="任务列表">
        <app-empty-state v-if="!station.missions.length" text="暂无任务" />
        <div v-for="m in station.displayMissions" :key="m.id" class="mission">
          <div class="mission-title">
            <span>{{ m.id }} · {{ m.target }}</span>
            <span class="mission-tags">
              <el-tag v-if="m.weatherHold" type="warning" size="small" effect="light">气象暂缓</el-tag>
              <pv-status-tag :status="m.status === 'completed' ? '已完成' : m.status" />
            </span>
          </div>
          <div class="pv-note">{{ m.drone }} · {{ m.ts }}</div>
          <el-progress class="mission-progress" :percentage="Math.round(m.progress)" :stroke-width="8" :show-text="false" />
          <div class="pv-note">{{ m.weatherHold ? '气象暂缓 · ' + m.weatherHold : m.result || '按服务端进度模拟执行' }}</div>
          <div v-if="m.workOrderId && station.workOrder(m.workOrderId)" class="related">
            <span>{{ station.workOrder(m.workOrderId).code }} · {{ station.workOrder(m.workOrderId).status }}</span>
            <el-button type="primary" plain size="small" @click="openWork(m.workOrderId)">返回关联工单 <PvGlyph name="right" /></el-button>
          </div>
          <div v-else-if="findings.get(m.id)" class="related">
            <span>{{ findings.get(m.id).status }}</span>
            <el-button type="primary" plain size="small" @click="openFinding(m.id)">查看本次诊断 <PvGlyph name="right" /></el-button>
          </div>
        </div>
      </pv-panel-card>

      <pv-panel-card class="pv-col-5" title="装备编组">
        <div v-for="u in units" :key="u.name" class="mission">
          <div class="mission-title">
            <span>{{ u.name }}</span>
            <el-tag :type="u.type" size="small" effect="light">{{ u.state }}</el-tag>
          </div>
          <div class="pv-note">{{ u.site }}</div>
        </div>
        <div class="pv-note mission-note">
          轨道机器人仅用于升压站、GIS室等固定设备区；光伏大场区以无人机广覆盖和地面装备定点复核为主，避免全场铺轨和软沙区通过性风险。
        </div>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Missions">
import FlightStrip from '@/components/FlightStrip.vue'
import useStationStore from '@/store/modules/station'

import useAppStore from '@/store/modules/app'
const station = useStationStore()
const router = useRouter()
const app = useAppStore()
const findings = computed(() => new Map(station.defects.filter(d => d.sourceMissionId).map(d => [d.sourceMissionId, d])))

function openFinding(id) {
  const finding = findings.value.get(id)
  if (!finding) return
  station.selectDefect(finding.id)
  router.push('/diagnosis/ai')
}

function openWork(id) {
  station.orderFilter = ''
  station.selectWO(id)
  router.push(app.device === 'mobile' ? '/diagnosis/mobile' : '/diagnosis/orders')
}

// 自动机巢：有飞行中任务时显示目标与进度，否则待命
const units = computed(() => [
  ...[1, 2].map(n => {
    const tasks=station.displayMissions.filter(m=>m.drone.startsWith(n+'号机巢')&&m.status!=='completed')
    const task=tasks.find(m=>m.status==='飞行中')||tasks.at(-1)
    return {
      name: 'U0' + n + ' · ' + n + ' 号机巢',
      site: task ? task.id : '六方阵演示机巢',
      state: task?.weatherHold ? '气象暂缓' : task?.status==='排队中' ? '排队中' : task ? `${task.target} · ${Math.round(task.progress)}%` : '待命',
      type: task ? 'info' : 'success'
    }
  }),
  { name: '履带式清洁机器人', site: 'A05 清洁通道', state: '按清洁工单调度', type: 'warning' },
  { name: '升压站巡检机器人', site: '330kV 汇集站', state: '定点值守', type: 'success' }
])
</script>

<style lang="scss" scoped>
.mission {
  padding: var(--space-3) 0;

  + .mission {
    border-top: 1px solid var(--border-lighter);
  }
}

.mission-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-bottom: var(--space-1);
  font-size: var(--pv-size);
  font-weight: 600;
  color: var(--text-primary);
}

.mission-tags {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}

.mission-progress {
  margin: var(--space-2) 0;
}

.mission-note {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-lighter);
}
.related {
  display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between;
  padding:9px 12px; margin-top:var(--space-3); gap:var(--space-2); border-radius:var(--radius-md);
  background:var(--bg-surface-2); color:var(--text-regular); font-size:var(--pv-small)
}
</style>
