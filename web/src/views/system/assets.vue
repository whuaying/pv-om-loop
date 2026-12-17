<template>
  <div class="app-container pv-page pv-assets">
    <pv-page-header title="设备台账" :description="bookDesc">
      <template #actions>
        <el-upload
          v-if="book"
          v-hasPermi="['assets:edit']"
          class="import-upload"
          accept=".csv,.json"
          :auto-upload="false"
          :show-file-list="false"
          :on-change="e => file(e.raw)"
        >
          <el-button type="primary">导入 CSV / JSON</el-button>
        </el-upload>
      </template>
      <template #more>
        <el-button @click="exportCsv">导出 CSV 模板</el-button>
        <el-button @click="start">重新加载</el-button>
        <el-button v-if="book" v-hasPermi="['assets:edit']" @click="preview({ restoreSample: true })">预览恢复全部样例</el-button>
      </template>
    </pv-page-header>

    <!-- 离线快照或旧版服务没有台账 -->
    <pv-panel-card v-if="!book">
      <app-empty-state text="当前服务或离线快照未提供台账，请连接新版服务。" />
    </pv-panel-card>

    <template v-else>
      <div class="pv-strip">
        <b>{{ book.corrected.length ? '已同步 ' + book.corrected.length + ' 条关联记录' : '编号一致性检查通过' }}</b>
        <span>断路演示目标　{{ station.target?.deviceCode }}</span>
      </div>

      <el-alert v-if="error" type="error" :title="error" show-icon :closable="false" role="alert" class="pv-alert-bar" />
      <el-alert v-if="info" type="success" :title="info" show-icon closable role="status" class="pv-alert-bar" @close="info = ''" />

      <div class="pv-stack">
        <!-- 待确认变更 -->
        <pv-panel-card v-if="pending" :title="`${pending.body.restoreSample ? '恢复样例映射' : '确认变更'} · ${pending.changes.length} 路`">
          <div class="change-list">
            <div v-for="(c, i) in pending.changes" :key="i" class="change-row">
              {{ c.before }}　→　<b>{{ c.after }}</b>
            </div>
          </div>
          <p class="pv-note">未关闭的关联记录将同步更新。已关闭记录与历史消息保留原编号。演示重置保留台账。</p>
          <div class="row-actions">
            <el-button @click="pick(selected)">取消</el-button>
            <el-button type="primary" :loading="busy" @click="save">确认保存</el-button>
          </div>
        </pv-panel-card>

        <!-- 组串映射 -->
        <pv-panel-card title="组串映射">
          <template #extra>
            <el-select :model-value="selectedOption" aria-label="台账方阵" class="array-select" @update:model-value="pick">
              <el-option v-for="a in station.arrays" :key="a.id" :label="a.id" :value="firstStringId(a.id)" />
            </el-select>
          </template>
          <template v-if="item">
            <el-form label-position="top" class="pv-params mapping-form" @submit.prevent>
              <el-form-item label="组串"><el-input v-model="form.id" readonly /></el-form-item>
              <el-form-item label="逆变器"><el-input v-model="form.inverter" /></el-form-item>
              <el-form-item label="MPPT 通道"><el-input v-model="form.mppt" /></el-form-item>
              <el-form-item label="示例组件"><el-input v-model="form.module" /></el-form-item>
            </el-form>
            <div class="row-actions">
              <el-button v-hasPermi="['assets:edit']" type="primary" @click="preview({ rows: [{ ...form }] })">预览修改</el-button>
              <el-button v-hasPermi="['assets:edit']" @click="preview({ restoreSample: true, sampleId: selected })">仅恢复本串样例</el-button>
            </div>
            <p class="pv-note">演示重置保留台账。恢复样例会覆盖所选范围的自定义映射，确认前可先导出 CSV 备份。</p>
            <p class="pv-note">同一逆变器与 MPPT 共 {{ peers.length }} 路　{{ peers.map(x => x.code).join(' · ') }}{{ peers.length < 2 ? ' · 无同组对照，需人工复核' : '' }}</p>
            <el-collapse class="pv-more">
              <el-collapse-item title="导入说明" name="guide">
                <p class="pv-note">导出模板后编辑，可只保留要修改的行。UTF-8 CSV 首行或 JSON 数组的字段为 id、inverter、mppt、module。组串 ID 必须已存在，逆变器、通道和组件沿用模板的编号格式。整个批次校验通过后才可确认。</p>
              </el-collapse-item>
            </el-collapse>
          </template>
        </pv-panel-card>

        <!-- 台账表 -->
        <pv-panel-card flush>
          <el-table :data="group" :row-class-name="rowClass">
            <el-table-column prop="id" label="组串" min-width="100" />
            <el-table-column prop="inverter" label="逆变器" min-width="90" />
            <el-table-column prop="mppt" label="MPPT" min-width="80" />
            <el-table-column prop="module" label="组件" min-width="120" />
            <el-table-column label="设备编码" min-width="170">
              <template #default="{ row }">
                <span class="pv-mono">{{ row.deviceCode }}</span>
              </template>
            </el-table-column>
            <!-- 只读用户不显示台账编辑入口（服务端同样拒绝写操作） -->
            <el-table-column v-if="canEdit" label="操作" min-width="80">
              <template #default="{ row }">
                <el-button v-hasPermi="['assets:edit']" size="small" @click="editRow(row.id)">编辑</el-button>
              </template>
            </el-table-column>
          </el-table>
        </pv-panel-card>
      </div>
    </template>
  </div>
</template>

<script setup name="Assets">
import useStationStore from '@/store/modules/station'
import useUserStore from '@/store/modules/user'
import { post, errorMessage } from '@/utils/request'
import { downloadCsv } from '@/utils/download'

const station = useStationStore()
const userStore = useUserStore()
const canEdit = computed(() => userStore.can('assets:edit'))

// 台账编辑按服务端版本号做乐观校验：预览与提交共用同一 revision
const revision = ref('')
const selected = ref('')
const pending = ref(null)
const error = ref('')
const info = ref('')
const busy = ref(false)

const book = computed(() => station.assetBook)

const bookDesc = computed(() => {
  const b = book.value
  return b ? `${b.notice} · ${b.count} 路组串 · 版本 ${b.revision.slice(0, 8)}` : ''
})

const item = computed(() => station.strings.find(x => x.id === selected.value) || station.target)
const group = computed(() => (item.value ? station.stringsOf(item.value.arrayId) : []))
const peers = computed(() => group.value.filter(x => x.inverter === item.value?.inverter && x.mppt === item.value?.mppt))

const selectedOption = computed(() => {
  const first = item.value ? station.stringsOf(item.value.arrayId)[0] : null
  return first?.id || ''
})

const form = reactive({ id: '', inverter: '', mppt: '', module: '' })

function fillForm() {
  form.id = item.value?.id ?? ''
  form.inverter = item.value?.inverter ?? ''
  form.mppt = item.value?.mppt ?? ''
  form.module = item.value?.module ?? ''
}

// 只在切换组串时重置表单，轮询刷新不打断正在编辑的内容
watch(() => item.value?.id, fillForm, { immediate: true })

function start() {
  revision.value = book.value?.revision
  selected.value = station.target?.id || ''
  pending.value = null
  error.value = ''
  info.value = ''
}

function pick(id) {
  selected.value = id
  pending.value = null
  error.value = ''
  info.value = ''
}

function firstStringId(arrayId) {
  return station.stringsOf(arrayId)[0]?.id || ''
}

async function preview(payload) {
  pending.value = null
  error.value = ''
  info.value = ''
  try {
    const res = await post('/api/assets', { ...payload, revision: revision.value, preview: true })
    if (res.changes.length) {
      pending.value = { body: { ...payload, revision: revision.value }, changes: res.changes }
    } else {
      info.value = '当前台账与预览内容一致'
    }
  } catch (err) {
    error.value = errorMessage(err)
  }
}

async function save() {
  if (!pending.value || busy.value) return
  busy.value = true
  try {
    const res = await post('/api/assets', pending.value.body)
    pending.value = null
    revision.value = res.book.revision
    info.value = `已保存 ${res.changes.length} 路映射，未关闭记录已核对`
    error.value = ''
    station.refresh(true)
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}

async function file(f) {
  if (!f) return
  try {
    if (f.size > 2000000) throw Error('文件请控制在 2 MB 内')
    const text = await f.text()
    if (f.name.toLowerCase().endsWith('.json')) {
      const data = JSON.parse(text)
      await preview({ rows: Array.isArray(data) ? data : data.rows })
    } else {
      await preview({ csv: text })
    }
  } catch (err) {
    pending.value = null
    error.value = err.message
  }
}

function exportCsv() {
  const fields = ['id', 'inverter', 'mppt', 'module']
  downloadCsv([fields, ...station.strings.map(x => fields.map(k => x[k]))], '光伏组串台账.csv')
}

function editRow(id) {
  pick(id)
  document.querySelector('.fixed-header + .app-main')?.scrollTo({ top: 0 })
}

function rowClass({ row }) {
  return row.id === item.value?.id ? 'is-chosen' : ''
}

// 服务端台账晚于页面挂载到达时初始化一次
watch(() => book.value?.revision, rev => {
  if (rev && !revision.value) start()
})

onMounted(start)
// keep-alive 页签切回时重新对齐台账版本
onActivated(start)
</script>

<style lang="scss" scoped>
.pv-alert-bar {
  margin-bottom: var(--space-4);
}

.array-select {
  min-width: 120px;
}

.row-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-top: var(--space-3);
}

.change-list {
  margin-bottom: var(--space-1);

  .change-row {
    padding: var(--space-2) 0;
    font-size: var(--pv-size);
    line-height: 1.7;
    color: var(--text-regular);
    overflow-wrap: anywhere;

    + .change-row {
      border-top: 1px solid var(--border-lighter);
    }

    b {
      color: var(--text-primary);
    }
  }
}

.mapping-form {
  margin-top: var(--space-1);
}

.pv-more {
  margin-top: var(--space-4);
}

/* 当前编辑组串高亮 */
:deep(.el-table__row.is-chosen) {
  background-color: var(--pv-info-bg);

  td.el-table__cell {
    color: var(--pv-info);
  }
}
</style>
