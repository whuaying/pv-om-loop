<template>
  <div class="app-container pv-page">
    <pv-page-header title="个人中心" description="当前登录账号的信息与密码维护" />

    <div class="pv-grid">
      <!-- 个人信息 -->
      <pv-panel-card class="pv-col-5" title="个人信息">
        <div class="profile-head">
          <span class="profile-icon"><PvGlyph name="user" /></span>
          <div class="profile-title">
            <b>{{ userStore.name || userStore.username || '—' }}</b>
            <el-tag :type="ROLE_META[userStore.role]?.type || 'info'" effect="light">
              {{ ROLE_META[userStore.role]?.name || userStore.role || '—' }}
            </el-tag>
          </div>
        </div>
        <div class="pv-kv profile-kv">
          <span class="pv-kv-key">用户名</span><span>{{ userStore.username || '—' }}</span>
          <span class="pv-kv-key">姓名</span><span>{{ userStore.name || '—' }}</span>
          <span class="pv-kv-key">角色</span><span>{{ ROLE_META[userStore.role]?.name || userStore.role || '—' }}</span>
          <span class="pv-kv-key">账号来源</span><span>{{ sourceText }}</span>
          <span class="pv-kv-key">最近登录</span><span>{{ lastLoginAt || '—' }}</span>
        </div>
      </pv-panel-card>

      <!-- 修改密码 -->
      <pv-panel-card class="pv-col-7" title="修改密码">
        <template v-if="userStore.source === 'db'">
          <el-form ref="pwdFormRef" :model="pwdForm" :rules="pwdRules" label-width="100px" class="pwd-form">
            <el-form-item label="旧密码" prop="oldPassword">
              <el-input v-model="pwdForm.oldPassword" type="password" show-password maxlength="32" placeholder="请输入旧密码" />
            </el-form-item>
            <el-form-item label="新密码" prop="newPassword">
              <el-input v-model="pwdForm.newPassword" type="password" show-password maxlength="32" placeholder="8–32 位，须同时包含字母和数字" />
            </el-form-item>
            <el-form-item label="确认新密码" prop="confirmPassword">
              <el-input v-model="pwdForm.confirmPassword" type="password" show-password maxlength="32" placeholder="请再次输入新密码" />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="submitting" @click="submitPwd">保存</el-button>
            </el-form-item>
          </el-form>
        </template>
        <p v-else class="pv-note">
          当前账号{{ userStore.source === 'env' ? '由环境变量创建，请在启动环境中修改密码后重启服务' : '为本机免登录演示账号，无需密码' }}。
        </p>
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Profile">
import { ElMessage } from 'element-plus'
import { getInfo, updatePwd } from '@/api/auth'
import { errorMessage } from '@/utils/request'
import { ROLE_META } from '@/utils/status'
import useUserStore from '@/store/modules/user'

const userStore = useUserStore()

const sourceText = computed(() => ({ env: '环境变量账号', db: '本地账号', local: '本机免登录' }[userStore.source] || '—'))
const lastLoginAt = ref('')

/** 最近登录时间不在 store 中，重新拉取登录态补齐；失败不影响页面 */
onMounted(async () => {
  try {
    const res = await getInfo()
    lastLoginAt.value = res.data?.user?.lastLoginAt || ''
  } catch (err) {
    console.warn('登录态获取失败：', errorMessage(err))
  }
})

/* ---------- 修改密码 ---------- */
const PASSWORD_PATTERN = /^(?=.*[A-Za-z])(?=.*\d).{8,32}$/

const pwdFormRef = ref()
const submitting = ref(false)
const pwdForm = reactive({ oldPassword: '', newPassword: '', confirmPassword: '' })

const pwdRules = {
  oldPassword: [{ required: true, message: '请输入旧密码', trigger: 'blur' }],
  newPassword: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { pattern: PASSWORD_PATTERN, message: '8–32 位，须同时包含字母和数字', trigger: 'blur' }
  ],
  confirmPassword: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value, callback) => {
        if (value !== pwdForm.newPassword) callback(new Error('两次输入的密码不一致'))
        else callback()
      },
      trigger: 'blur'
    }
  ]
}

async function submitPwd() {
  const valid = await pwdFormRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    await updatePwd(pwdForm.oldPassword, pwdForm.newPassword)
    ElMessage.success('密码已更新，下次登录请使用新密码')
    pwdForm.oldPassword = ''
    pwdForm.newPassword = ''
    pwdForm.confirmPassword = ''
    nextTick(() => pwdFormRef.value?.clearValidate())
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}
</script>

<style lang="scss" scoped>
.profile-head {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  margin-bottom: var(--space-4);
}

.profile-title {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-1);
  min-width: 0;

  b {
    font-size: var(--text-lg);
    color: var(--text-primary);
    overflow-wrap: anywhere;
  }
}

.profile-kv {
  margin-top: var(--space-1);
}

.pwd-form {
  max-width: 460px;
}
.profile-icon { display:grid; place-items:center; border-radius:50%; width:64px; height:64px; color:var(--pv-info); background:var(--pv-info-bg); font-size:25px }
</style>
