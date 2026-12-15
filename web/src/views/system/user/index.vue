<template>
  <div class="app-container pv-page">
    <pv-page-header
      title="用户管理"
      description="运维平台账号与角色。环境变量账号（PVOM_ADMIN / PVOM_OPERATOR / PVOM_VIEWER）的密码以启动环境为准，其余账号保存在本地数据库。"
    />

    <el-form :model="queryParams" inline @submit.prevent>
      <el-form-item label="关键字" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          placeholder="用户名 / 姓名"
          clearable
          style="width: 200px"
          @keyup.enter="handleQuery"
          @clear="handleQuery"
        />
      </el-form-item>
      <el-form-item label="角色" prop="role">
        <el-select v-model="queryParams.role" placeholder="全部角色" clearable style="width: 160px">
          <el-option v-for="r in roleOptions" :key="r" :label="roleLabel(r)" :value="r" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">搜索</el-button>
        <el-button icon="Refresh" @click="resetQuery">重置</el-button>
      </el-form-item>
    </el-form>

    <el-row class="mb8">
      <el-button v-hasPermi="['system:manage']" type="primary" plain icon="Plus" @click="openDialog()">新增</el-button>
      <right-toolbar :columns="[]" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="pagedRows">
      <el-table-column label="用户名" prop="username" min-width="130" show-overflow-tooltip />
      <el-table-column label="姓名" prop="name" min-width="110" show-overflow-tooltip />
      <el-table-column label="角色" width="110">
        <template #default="{ row }">
          <el-tag :type="ROLE_META[row.role]?.type || 'info'" effect="light">{{ roleLabel(row.role) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-switch
            v-hasPermi="['system:manage']"
            :model-value="row.status === '0'"
            :before-change="() => toggleStatus(row)"
            :disabled="row.username === 'admin'"
          />
        </template>
      </el-table-column>
      <el-table-column label="来源" width="110">
        <template #default="{ row }">
          <el-tag :type="row.source === 'env' ? 'info' : 'success'" effect="plain">
            {{ row.source === 'env' ? '环境变量' : '本地账号' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="创建时间" prop="createdAt" width="165">
        <template #default="{ row }">{{ row.createdAt || '—' }}</template>
      </el-table-column>
      <el-table-column label="最近登录" prop="lastLoginAt" width="165">
        <template #default="{ row }">{{ row.lastLoginAt || '—' }}</template>
      </el-table-column>
      <el-table-column label="操作" width="220" fixed="right">
        <template #default="{ row }">
          <el-button v-hasPermi="['system:manage']" link type="primary" icon="Edit" @click="openDialog(row)">修改</el-button>
          <el-button v-hasPermi="['system:manage']" link type="warning" icon="Key" @click="resetPassword(row)">重置密码</el-button>
          <el-button
            v-hasPermi="['system:manage']"
            link
            type="danger"
            icon="Delete"
            :disabled="row.username === 'admin' || row.id === userStore.id"
            @click="handleDelete(row)"
          >删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <pagination v-model:page="pageNum" v-model:limit="pageSize" :total="filtered.length" @pagination="handlePage" />

    <!-- 新增 / 修改对话框 -->
    <el-dialog :title="dialogTitle" v-model="dialogOpen" width="520px" append-to-body>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="90px">
        <el-form-item label="用户名" prop="username">
          <el-input v-model="form.username" :disabled="isEdit" maxlength="20" placeholder="2–20 位字母、数字或下划线" />
        </el-form-item>
        <el-form-item label="姓名" prop="name">
          <el-input v-model="form.name" maxlength="30" placeholder="请输入姓名" />
        </el-form-item>
        <el-form-item label="角色" prop="role">
          <el-select v-model="form.role" style="width: 100%">
            <el-option v-for="r in roleOptions" :key="r" :label="roleLabel(r)" :value="r" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态" prop="status">
          <el-radio-group v-model="form.status">
            <el-radio value="0">正常</el-radio>
            <el-radio value="1">停用</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="!isEdit" label="密码" prop="password">
          <el-input v-model="form.password" type="password" show-password maxlength="32" placeholder="8–32 位，须同时包含字母和数字" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="User">
import { ElMessage, ElMessageBox } from 'element-plus'
import { listUsers, saveUser } from '@/api/system'
import { errorMessage } from '@/utils/request'
import { ROLE_META } from '@/utils/status'
import useUserStore from '@/store/modules/user'

const userStore = useUserStore()

/** 密码规则：8–32 位且同时包含字母和数字 */
const PASSWORD_PATTERN = /^(?=.*[A-Za-z])(?=.*\d).{8,32}$/
const roleOptions = ['admin', 'operator', 'viewer']

const loading = ref(false)
const rows = ref([])
const pageNum = ref(1)
const pageSize = ref(20)
const queryParams = reactive({ keyword: '', role: '' })

const roleLabel = (r) => ROLE_META[r]?.name || r

/** 接口一次性返回全部，前端做关键字 / 角色过滤后切片分页 */
const filtered = computed(() => {
  const keyword = queryParams.keyword.trim().toLowerCase()
  return rows.value.filter(u => {
    if (queryParams.role && u.role !== queryParams.role) return false
    if (keyword) {
      const hit = [u.username, u.name].some(v => (v || '').toLowerCase().includes(keyword))
      if (!hit) return false
    }
    return true
  })
})

const pagedRows = computed(() => {
  const start = (pageNum.value - 1) * pageSize.value
  return filtered.value.slice(start, start + pageSize.value)
})

// 过滤结果变少时把页码拉回有效范围，避免空页
watch(() => filtered.value.length, (len) => {
  const maxPage = Math.max(1, Math.ceil(len / pageSize.value))
  if (pageNum.value > maxPage) pageNum.value = maxPage
})

async function getList() {
  loading.value = true
  try {
    const res = await listUsers()
    rows.value = res.data?.rows || []
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

function handleQuery() {
  pageNum.value = 1
}

function resetQuery() {
  queryParams.keyword = ''
  queryParams.role = ''
  pageNum.value = 1
}

function handlePage() {
  // 页码与每页条数已双向绑定，切片为 computed 自动生效
}

/** 状态开关：确认后调接口，成功刷新列表，失败保持原状态（before-change 返回 false 不切换） */
async function toggleStatus(row) {
  const next = row.status === '0' ? '1' : '0'
  const text = next === '0' ? '启用' : '停用'
  try {
    await ElMessageBox.confirm(`确认${text}账号「${row.username}」？`, '状态变更提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return false
  }
  try {
    await saveUser('changeStatus', { userId: row.id, status: next })
    ElMessage.success(`${text}成功`)
    getList()
    return true
  } catch (err) {
    ElMessage.error(errorMessage(err))
    return false
  }
}

async function resetPassword(row) {
  let password
  try {
    ({ value: password } = await ElMessageBox.prompt('请输入新密码', `重置「${row.username}」的密码`, {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      inputType: 'password',
      inputPattern: PASSWORD_PATTERN,
      inputErrorMessage: '密码需 8–32 位且同时包含字母和数字'
    }))
  } catch {
    return
  }
  try {
    await saveUser('resetPassword', { userId: row.id, password })
    ElMessage.success('密码已重置')
  } catch (err) {
    ElMessage.error(errorMessage(err))
  }
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(`确认删除账号「${row.username}」？删除后不可恢复。`, '删除提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  try {
    await saveUser('delete', { userId: row.id })
    ElMessage.success('删除成功')
    getList()
  } catch (err) {
    ElMessage.error(errorMessage(err))
  }
}

/* ---------- 新增 / 修改 ---------- */
const dialogOpen = ref(false)
const isEdit = ref(false)
const submitting = ref(false)
const formRef = ref()
const form = reactive({ id: undefined, username: '', name: '', role: 'viewer', status: '0', password: '' })

const rules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    { pattern: /^[A-Za-z0-9_]{2,20}$/, message: '2–20 位字母、数字或下划线', trigger: 'blur' }
  ],
  name: [{ required: true, message: '请输入姓名', trigger: 'blur' }],
  role: [{ required: true, message: '请选择角色', trigger: 'change' }],
  password: [
    { required: true, message: '请输入初始密码', trigger: 'blur' },
    { pattern: PASSWORD_PATTERN, message: '8–32 位，须同时包含字母和数字', trigger: 'blur' }
  ]
}

const dialogTitle = computed(() => (isEdit.value ? '修改账号' : '新增账号'))

function openDialog(row) {
  isEdit.value = !!row
  Object.assign(form, {
    id: row?.id,
    username: row?.username || '',
    name: row?.name || '',
    role: row?.role || 'viewer',
    status: row?.status || '0',
    password: ''
  })
  dialogOpen.value = true
  nextTick(() => formRef.value?.clearValidate())
}

async function submitForm() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    const payload = { user: { ...form } }
    if (isEdit.value) {
      // 修改接口不负责改密，避免空密码被误校验
      delete payload.user.password
    } else {
      delete payload.user.id
    }
    await saveUser(isEdit.value ? 'update' : 'create', payload)
    ElMessage.success(isEdit.value ? '修改成功' : '新增成功')
    dialogOpen.value = false
    getList()
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

onMounted(getList)
</script>

<style lang="scss" scoped>
:deep(.el-switch.is-disabled) {
  opacity: 0.55;
}
</style>
