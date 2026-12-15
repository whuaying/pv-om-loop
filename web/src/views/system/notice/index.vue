<template>
  <div class="app-container pv-page">
    <pv-page-header
      title="通知公告"
      description="发布到工作台与顶栏铃铛。通知用于临时提醒，公告用于较长期的站点事项。"
    />

    <el-row v-if="editable" class="mb8">
      <el-button v-hasPermi="['system:manage']" type="primary" plain icon="Plus" @click="openDialog()">新增</el-button>
      <right-toolbar :columns="[]" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="notices">
      <el-table-column label="标题" min-width="220">
        <template #default="{ row }">
          <el-button link type="primary" class="title-link" @click="preview(row)">{{ row.title }}</el-button>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="90">
        <template #default="{ row }">
          <el-tag :type="row.type === '公告' ? 'success' : 'warning'" effect="light">{{ row.type || '通知' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="row.status === '1' ? 'info' : 'success'" effect="light">
            {{ row.status === '1' ? '关闭' : '正常' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="发布人" prop="createdBy" width="130" show-overflow-tooltip />
      <el-table-column label="更新时间" width="165">
        <template #default="{ row }">{{ row.updatedAt || row.createdAt || '—' }}</template>
      </el-table-column>
      <el-table-column v-if="editable" label="操作" width="140" fixed="right">
        <template #default="{ row }">
          <el-button v-hasPermi="['system:manage']" link type="primary" icon="Edit" @click="openDialog(row)">修改</el-button>
          <el-button v-hasPermi="['system:manage']" link type="danger" icon="Delete" @click="handleDelete(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 预览 -->
    <el-dialog v-model="previewOpen" :title="current?.title || '公告预览'" width="640px" append-to-body>
      <div class="preview-meta">
        <el-tag :type="current?.type === '公告' ? 'success' : 'warning'" size="small" effect="light">
          {{ current?.type || '通知' }}
        </el-tag>
        <span v-if="current?.status === '1'" class="preview-closed">已关闭</span>
        <span class="pv-note">{{ current?.createdBy }}　{{ current?.updatedAt || current?.createdAt || '' }}</span>
      </div>
      <div class="preview-content">{{ current?.content }}</div>
    </el-dialog>

    <!-- 新增 / 修改 -->
    <el-dialog :title="isEdit ? '修改公告' : '新增公告'" v-model="dialogOpen" width="640px" append-to-body>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="80px">
        <el-form-item label="标题" prop="title">
          <el-input v-model="form.title" maxlength="80" show-word-limit placeholder="请输入标题" />
        </el-form-item>
        <el-form-item label="类型" prop="type">
          <el-radio-group v-model="form.type">
            <el-radio value="通知">通知</el-radio>
            <el-radio value="公告">公告</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="状态" prop="status">
          <el-radio-group v-model="form.status">
            <el-radio value="0">正常</el-radio>
            <el-radio value="1">关闭</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="内容" prop="content">
          <el-input v-model="form.content" type="textarea" :rows="6" maxlength="2000" show-word-limit placeholder="请输入内容" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="Notice">
import { ElMessage, ElMessageBox } from 'element-plus'
import { listNotices, saveNotice } from '@/api/system'
import { errorMessage } from '@/utils/request'
import useNoticeStore from '@/store/modules/notice'
import useUserStore from '@/store/modules/user'

const userStore = useUserStore()
const noticeStore = useNoticeStore()

/** 非管理员只读：不显示新增按钮与操作列 */
const editable = computed(() => userStore.can('system:manage'))

const loading = ref(false)
const notices = ref([])

async function getList() {
  loading.value = true
  try {
    const res = await listNotices()
    notices.value = Array.isArray(res.data) ? res.data : []
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

/* ---------- 预览 ---------- */
const previewOpen = ref(false)
const current = ref(null)

function preview(row) {
  current.value = row
  previewOpen.value = true
}

/* ---------- 删除 ---------- */
async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(`确认删除「${row.title}」？删除后工作台与铃铛不再展示。`, '删除提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  try {
    await saveNotice('delete', { id: row.id })
    ElMessage.success('删除成功')
    getList()
    noticeStore.load(true)
  } catch (err) {
    ElMessage.error(errorMessage(err))
  }
}

/* ---------- 新增 / 修改 ---------- */
const dialogOpen = ref(false)
const isEdit = ref(false)
const submitting = ref(false)
const formRef = ref()
const form = reactive({ id: undefined, title: '', type: '通知', status: '0', content: '' })

const rules = {
  title: [{ required: true, message: '请输入标题', trigger: 'blur' }],
  type: [{ required: true, message: '请选择类型', trigger: 'change' }],
  status: [{ required: true, message: '请选择状态', trigger: 'change' }],
  content: [{ required: true, message: '请输入内容', trigger: 'blur' }]
}

function openDialog(row) {
  isEdit.value = !!row
  Object.assign(form, {
    id: row?.id,
    title: row?.title || '',
    type: row?.type || '通知',
    status: row?.status || '0',
    content: row?.content || ''
  })
  dialogOpen.value = true
  nextTick(() => formRef.value?.clearValidate())
}

async function submitForm() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    const payload = { notice: { ...form } }
    if (!isEdit.value) delete payload.notice.id
    await saveNotice(isEdit.value ? 'update' : 'create', payload)
    ElMessage.success(isEdit.value ? '修改成功' : '新增成功')
    dialogOpen.value = false
    getList()
    noticeStore.load(true)
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

onMounted(getList)
</script>

<style lang="scss" scoped>
.title-link {
  max-width: 100%;

  :deep(span) {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.preview-meta {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-bottom: var(--space-3);
}

.preview-closed {
  font-size: var(--pv-small);
  color: var(--text-secondary);
}

.preview-content {
  padding: var(--space-3);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  background: var(--bg-surface-2);
  color: var(--text-primary);
  font-size: var(--pv-size);
  line-height: 1.8;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 46vh;
  overflow-y: auto;
}
</style>
