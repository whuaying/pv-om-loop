<template>
  <div class="app-container pv-page">
    <FlightStrip />
    <pv-page-header title="工单中心" description="缺陷、备件、人员、处理记录与复飞验证全链路留痕">
      <template #actions>
        <el-select v-model="station.orderFilter" placeholder="全部状态" aria-label="筛选状态" class="pv-filter-select">
          <el-option label="全部状态" value="" />
          <el-option v-for="st in ORDER_STATUSES" :key="st" :label="st" :value="st" />
        </el-select>
        <el-button v-hasPermi="['order:transition']" type="primary" @click="openCreate">＋ 手工建单</el-button>
      </template>
      <template #more>
        <el-button @click="station.listMode = !station.listMode">{{ station.listMode ? '看板视图' : '列表视图' }}</el-button>
        <el-button @click="goMobile"><PvGlyph name="phone" />　移动运维</el-button>
      </template>
    </pv-page-header>

    <!-- 选中工单操作条 -->
    <div v-if="selected" class="pv-order-bar">
      <span class="pv-order-bar-left">
        <b>{{ selected.code }} · {{ selected.title }}</b>
        <pv-status-tag :status="selected.status" />
      </span>
      <pv-order-actions :order="selected" />
    </div>

    <!-- 看板 / 列表 -->
    <div class="pv-kanban" :class="{ 'is-list': station.listMode }">
      <template v-for="col in columns" :key="col.name">
        <div v-if="col.items.length || (!station.orderFilter && !station.listMode)" class="pv-column" :class="{ 'has-orders': col.items.length }">
          <h4><span>{{ col.name }}</span><span>{{ col.items.length }}</span></h4>
          <div
            v-for="o in col.items"
            :key="o.id"
            class="pv-order-card"
            :class="{ 'is-selected': o.id === selected?.id }"
            tabindex="0"
            role="button"
            @click="station.selectWO(o.id)"
            @keydown.enter="station.selectWO(o.id)" @keydown.space.prevent="station.selectWO(o.id)"
          >
            <div class="pv-order-title">{{ o.title }}</div>
            <div class="pv-order-meta">{{ o.code }}<br>{{ o.location }}<br>{{ o.assignee || '待分配责任人' }} · {{ o.status }}</div>
          </div>
          <div v-if="!col.items.length" class="pv-col-empty pv-note">暂无</div>
        </div>
      </template>
    </div>

    <!-- 详情 -->
    <app-empty-state v-if="!selected" text="没有匹配的工单" />
    <div v-else class="pv-grid">
      <pv-panel-card class="pv-col-7" title="工单详情">
        <pv-order-detail :order="selected" />
      </pv-panel-card>
      <pv-panel-card class="pv-col-5" title="流转时间线">
        <div class="pv-timeline">
          <div v-for="(e, i) in selected.events" :key="e.ts + i" class="pv-tl-item">
            <div class="pv-tl-time">{{ e.ts }}</div>
            <b>{{ e.action }}</b>
            <div v-if="e.note" class="pv-note">{{ e.note }}</div>
          </div>
        </div>
      </pv-panel-card>
    </div>

    <!-- 手工建单 -->
    <el-dialog v-model="createVisible" title="手工建单" width="min(520px, 94vw)">
      <el-form label-width="72px" @submit.prevent>
        <el-form-item label="标题">
          <el-input v-model="form.title" maxlength="60" placeholder="默认“现场巡检处理”" />
        </el-form-item>
        <el-form-item label="位置">
          <el-input v-model="form.location" maxlength="80" placeholder="默认取目标组串位置" />
        </el-form-item>
        <el-form-item label="优先级">
          <el-select v-model="form.priority">
            <el-option v-for="p in PRIORITIES" :key="p" :label="p" :value="p" />
          </el-select>
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="3" maxlength="300" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建工单</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="Orders">
import FlightStrip from '@/components/FlightStrip.vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'
import useStationStore from '@/store/modules/station'
import { ORDER_STATUSES, KANBAN_COLUMNS } from '@/utils/status'
import { post, errorMessage } from '@/utils/request'

const router = useRouter()
const station = useStationStore()

const PRIORITIES = ['紧急', '重要', '一般']

const filtered = computed(() => station.workOrders.filter(o => !station.orderFilter || o.status === station.orderFilter))
const selected = computed(() => filtered.value.find(o => o.id === station.selectedWO) || filtered.value[0])

// 看板列：已接单 / 已到达 归入“处理中”列展示（与旧版看板一致）
const columns = computed(() => KANBAN_COLUMNS.map(name => ({
  name,
  items: filtered.value.filter(o => o.status === name || (name === '处理中' && ['已接单', '已到达'].includes(o.status)))
})))

function goMobile() {
  station.selectWO(selected.value?.id)
  router.push('/diagnosis/mobile')
}

/* ---------- 手工建单 ---------- */
const createVisible = ref(false)
const creating = ref(false)
const form = reactive({ title: '', location: '', priority: '重要', description: '' })

function openCreate() {
  form.title = ''
  form.location = ''
  form.priority = '重要'
  form.description = ''
  createVisible.value = true
}

async function submitCreate() {
  creating.value = true
  try {
    const res = await post('/api/work-orders', {
      title: form.title.trim(),
      location: form.location.trim(),
      priority: form.priority,
      description: form.description.trim()
    })
    ElMessage.success('已创建工单 ' + res.code)
    station.selectedWO = res.id
    await station.refresh(true)
    createVisible.value = false
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}
</script>

<style lang="scss" scoped>
.pv-filter-select {
  width: 132px;
}

.pv-order-bar-left {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  min-width: 0;
}

/* 列表模式：卡片横向排布 */
.is-list .pv-order-card {
  display: flex;
  gap: var(--space-5);
  flex-wrap: wrap;
  align-items: baseline;
}

.is-list .pv-order-card .pv-order-meta {
  margin-top: 0;
}

.pv-col-empty {
  padding: var(--space-2) var(--space-1);
}
</style>
