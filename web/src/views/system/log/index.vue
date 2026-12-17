<template>
  <div class="app-container pv-page">
    <pv-page-header
      title="操作日志"
      description="平台侧写操作与关键事件的留痕，仅本机保存，可用于回溯谁在何时改了什么。"
    />

    <el-form :model="queryParams" inline @submit.prevent>
      <el-form-item label="操作类型" prop="action">
        <el-select v-model="queryParams.action" placeholder="全部类型" clearable filterable style="width: 170px">
          <el-option v-for="opt in ACTION_OPTIONS" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
      </el-form-item>
      <el-form-item label="角色" prop="role">
        <el-select v-model="queryParams.role" placeholder="全部角色" clearable style="width: 150px">
          <el-option v-for="r in roleOptions" :key="r" :label="ROLE_META[r]?.name || r" :value="r" />
        </el-select>
      </el-form-item>
      <el-form-item label="关键词" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          placeholder="标题 / 操作人 / 请求"
          clearable
          style="width: 190px"
          @keyup.enter="handleQuery"
          @clear="handleQuery"
        />
      </el-form-item>
      <el-form-item label="时间范围">
        <el-date-picker
          v-model="dateRange"
          type="datetimerange"
          value-format="YYYY-MM-DD HH:mm:ss"
          range-separator="至"
          start-placeholder="开始时间"
          end-placeholder="结束时间"
          style="width: 360px; max-width:100%"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">搜索</el-button>
        <el-button icon="Refresh" @click="resetQuery">重置</el-button>
      </el-form-item>
    </el-form>

    <el-row class="mb8">
      <el-button v-hasPermi="['system:manage']" type="danger" plain icon="Delete" @click="handleClear">清空</el-button>
      <right-toolbar :columns="[]" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="logs">
      <el-table-column label="编号" prop="id" width="80" />
      <el-table-column label="操作时间" prop="ts" width="165">
        <template #default="{ row }">{{ row.ts || '—' }}</template>
      </el-table-column>
      <el-table-column label="操作类型" prop="title" min-width="150" show-overflow-tooltip />
      <el-table-column label="操作人" prop="user" width="110" show-overflow-tooltip />
      <el-table-column label="角色" width="100">
        <template #default="{ row }">
          <el-tag v-if="row.role" :type="ROLE_META[row.role]?.type || 'info'" effect="light">
            {{ ROLE_META[row.role]?.name || row.role }}
          </el-tag>
          <span v-else>—</span>
        </template>
      </el-table-column>
      <el-table-column label="IP" prop="ip" width="140">
        <template #default="{ row }"><span class="pv-mono">{{ row.ip || '—' }}</span></template>
      </el-table-column>
      <el-table-column label="请求" min-width="180" show-overflow-tooltip>
        <template #default="{ row }">
          <span class="pv-mono">{{ row.method }} {{ row.path }}</span>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="isSuccess(row) ? 'success' : 'danger'" effect="light">{{ row.status || '—' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="80" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="showDetail(row)">详情</el-button>
        </template>
      </el-table-column>
    </el-table>

    <pagination
      v-model:page="queryParams.pageNum"
      v-model:limit="queryParams.pageSize"
      :total="total"
      @pagination="getList"
    />

    <!-- 详情 -->
    <el-dialog v-model="detailOpen" title="日志详情" width="720px" append-to-body>
      <el-descriptions v-if="current" :column="1" border size="small">
        <el-descriptions-item label="编号">{{ current.id }}</el-descriptions-item>
        <el-descriptions-item label="操作时间">{{ current.ts || '—' }}</el-descriptions-item>
        <el-descriptions-item label="操作类型">{{ current.title || '—' }}</el-descriptions-item>
        <el-descriptions-item label="类型标识"><span class="pv-mono">{{ current.action || '—' }}</span></el-descriptions-item>
        <el-descriptions-item label="操作人">{{ current.user || '—' }}</el-descriptions-item>
        <el-descriptions-item label="角色">
          <el-tag v-if="current.role" :type="ROLE_META[current.role]?.type || 'info'" size="small" effect="light">
            {{ ROLE_META[current.role]?.name || current.role }}
          </el-tag>
          <span v-else>—</span>
        </el-descriptions-item>
        <el-descriptions-item label="IP"><span class="pv-mono">{{ current.ip || '—' }}</span></el-descriptions-item>
        <el-descriptions-item label="请求">
          <span class="pv-mono">{{ current.method }} {{ current.path }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag :type="isSuccess(current) ? 'success' : 'danger'" size="small" effect="light">
            {{ current.status || '—' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="详情">
          <pre class="pv-mono detail-pre">{{ current.detail || '—' }}</pre>
        </el-descriptions-item>
      </el-descriptions>
    </el-dialog>
  </div>
</template>

<script setup name="Log">
import { ElMessage, ElMessageBox } from 'element-plus'
import { listLogs, clearLogs } from '@/api/system'
import { errorMessage } from '@/utils/request'
import { ROLE_META } from '@/utils/status'

const ACTION_OPTIONS = [
  { value: 'request', label: '接口请求' },
  { value: 'trigger', label: '异常注入' },
  { value: 'reset', label: '演示重置' },
  { value: 'mission', label: '创建任务' },
  { value: 'defect_confirm', label: '缺陷确认' },
  { value: 'work_order_transition', label: '工单流转' },
  { value: 'integration_sync', label: '通道同步' },
  { value: 'integration_sync_all', label: '全部通道检查' },
  { value: 'gis_geojson_import', label: 'GIS 图层导入' },
  { value: 'asset_change', label: '台账变更' },
  { value: 'user', label: '用户管理' },
  { value: 'config', label: '参数修改' },
  { value: 'notice', label: '通知公告' },
  { value: 'login', label: '登录' },
  { value: 'logout', label: '退出' },
  { value: 'api_error', label: '接口异常' },
  { value: 'simulation_error', label: '模拟线程异常' },
  { value: 'webhook_unauthorized', label: 'Webhook 鉴权失败' }
]
const roleOptions = ['admin', 'operator', 'viewer', 'local']

const loading = ref(false)
const logs = ref([])
const total = ref(0)
const queryParams = reactive({ pageNum: 1, pageSize: 20, action: '', role: '', keyword: '' })
const dateRange = ref([])

const isSuccess = (row) => row.status === '成功' || row.status === 'ok'

async function getList() {
  loading.value = true
  try {
    const [beginTime, endTime] = dateRange.value || []
    const res = await listLogs({
      page: queryParams.pageNum,
      size: queryParams.pageSize,
      action: queryParams.action,
      role: queryParams.role,
      keyword: queryParams.keyword,
      beginTime: beginTime || '',
      endTime: endTime || ''
    })
    logs.value = res.data?.rows || []
    total.value = res.data?.total || 0
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

function handleQuery() {
  queryParams.pageNum = 1
  getList()
}

function resetQuery() {
  queryParams.action = ''
  queryParams.role = ''
  queryParams.keyword = ''
  dateRange.value = []
  queryParams.pageNum = 1
  getList()
}

async function handleClear() {
  try {
    await ElMessageBox.confirm('确认清空全部操作日志？清空后不可恢复。', '清空提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  try {
    await clearLogs()
    ElMessage.success('操作日志已清空')
    queryParams.pageNum = 1
    getList()
  } catch (err) {
    ElMessage.error(errorMessage(err))
  }
}

/* ---------- 详情 ---------- */
const detailOpen = ref(false)
const current = ref(null)

function showDetail(row) {
  current.value = row
  detailOpen.value = true
}

onMounted(getList)
</script>

<style lang="scss" scoped>
.detail-pre {
  margin: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: var(--text-xs);
  line-height: 1.7;
  color: var(--text-primary);
}
</style>
