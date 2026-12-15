<template>
  <div class="app-container pv-page">
    <pv-page-header
      title="角色权限"
      description="角色决定了可执行的写操作；服务端对每个接口做最终校验，前端按钮的权限控制只是体验层。"
    />

    <div v-loading="loading" class="pv-grid">
      <pv-panel-card
        v-for="role in roles"
        :key="role.key"
        class="pv-col-6"
        :title="role.name"
        :tag="role.builtin ? '内置' : ''"
      >
        <template #extra>
          <span class="role-users">{{ role.users ?? 0 }} 个账号</span>
        </template>
        <p v-if="role.desc" class="pv-note role-desc">{{ role.desc }}</p>
        <el-table :data="role.scopes || []" size="small">
          <el-table-column label="功能模块" prop="name" min-width="140" />
          <el-table-column label="权限" width="120">
            <template #default="{ row }">
              <template v-if="row.allowed">
                <el-icon color="var(--color-success)"><Check /></el-icon>
                <span class="scope-text scope-allow">允许</span>
              </template>
              <template v-else>
                <el-icon color="var(--text-disabled)"><Close /></el-icon>
                <span class="scope-text scope-deny">禁止</span>
              </template>
            </template>
          </el-table-column>
        </el-table>
      </pv-panel-card>

      <pv-panel-card v-if="!loading && !roles.length" class="pv-col-12" title="角色权限">
        <app-empty-state text="暂无角色数据" icon="Lock" />
      </pv-panel-card>
    </div>

    <p class="pv-note role-footnote">
      本机免登录演示（local）与管理员权限相同；只读用户只能查看，不能执行任何写操作。
    </p>
  </div>
</template>

<script setup name="Role">
import { Check, Close } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { listRoles } from '@/api/system'
import { errorMessage } from '@/utils/request'

const loading = ref(false)
const roles = ref([])

async function getList() {
  loading.value = true
  try {
    const res = await listRoles()
    roles.value = Array.isArray(res.data) ? res.data : []
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

onMounted(getList)
</script>

<style lang="scss" scoped>
.role-users {
  font-size: var(--pv-small);
  color: var(--text-secondary);
}

.role-desc {
  margin: 0 0 var(--space-2);
}

.scope-text {
  margin-left: var(--space-1);
  font-size: var(--pv-small);
}

.scope-allow {
  color: var(--color-success);
}

.scope-deny {
  color: var(--text-secondary);
}

.role-footnote {
  margin: var(--space-4) 0 0;
}
</style>
