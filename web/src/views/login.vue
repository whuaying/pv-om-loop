<template>
  <div class="auth-page">
    <!-- 品牌信息区（移动端隐藏） -->
    <div class="auth-brand">
      <div class="brand-head">
        <img :src="logo" alt="logo" class="brand-logo" />
        <span class="brand-name">{{ title }}</span>
      </div>
      <div class="brand-body">
        <h2 class="brand-title">光伏智能巡检<br />闭环运维演示平台</h2>
        <p class="brand-desc">面向西北沙戈荒复杂地形：组串数据触发、无人机面覆盖、地面装备补点、人员按工单消缺，处置后复飞验收。</p>
        <ul class="brand-points">
          <li><el-icon><Check /></el-icon>组串电流诊断先行，无人机按告警直奔目标方阵</li>
          <li><el-icon><Check /></el-icon>工单状态机贯穿派发、处置、复飞验证与关闭</li>
          <li><el-icon><Check /></el-icon>SCADA / PMS / EAM 集成留痕，Outbox 失败重试可审计</li>
        </ul>
      </div>
      <div class="brand-foot">{{ footerContent }}</div>
    </div>

    <!-- 登录表单区 -->
    <div class="auth-panel">
      <div class="auth-card">
        <h2 class="auth-title">欢迎回来</h2>
        <p class="auth-subtitle">请登录运维平台账号</p>
        <el-alert v-if="loginError" :title="loginError" type="error" :closable="false" show-icon class="login-error-alert" />
        <el-form ref="loginRef" :model="loginForm" :rules="loginRules">
          <el-form-item prop="username">
            <el-input v-model="loginForm.username" type="text" size="large" auto-complete="username" placeholder="账号">
              <template #prefix><svg-icon icon-class="user" class="el-input__icon input-icon" /></template>
            </el-input>
          </el-form-item>
          <el-form-item prop="password">
            <el-input
              v-model="loginForm.password"
              type="password"
              size="large"
              auto-complete="current-password"
              placeholder="密码"
              show-password
              @keyup.enter="handleLogin"
            >
              <template #prefix><svg-icon icon-class="password" class="el-input__icon input-icon" /></template>
            </el-input>
          </el-form-item>
          <el-form-item v-if="captchaEnabled" prop="code" class="auth-captcha">
            <el-input
              ref="codeInputRef"
              v-model="loginForm.code"
              size="large"
              auto-complete="off"
              placeholder="验证码"
              class="captcha-input"
              @keyup.enter="handleLogin"
            >
              <template #prefix><svg-icon icon-class="validCode" class="el-input__icon input-icon" /></template>
            </el-input>
            <img v-if="codeUrl" :src="codeUrl" class="captcha-img" alt="验证码" title="点击刷新" @click="getCode" />
          </el-form-item>
          <div class="auth-options">
            <el-checkbox v-model="loginForm.rememberMe">记住账号</el-checkbox>
            <span class="auth-hint">账号由管理员在“用户管理”中创建</span>
          </div>
          <el-form-item style="width: 100%">
            <el-button :loading="loading" size="large" type="primary" class="auth-submit" @click.prevent="handleLogin">
              <span v-if="!loading">登 录</span>
              <span v-else>登 录 中…</span>
            </el-button>
          </el-form-item>
        </el-form>
      </div>
      <div class="auth-foot">{{ footerContent }}</div>
    </div>
  </div>
</template>

<script setup>
import { Check } from '@element-plus/icons-vue'
import Cookies from 'js-cookie'
import { getCodeImg, getInfo } from '@/api/auth'
import useUserStore from '@/store/modules/user'
import defaultSettings from '@/settings'
import logo from '@/assets/logo/solar.svg'
import { errorMessage } from '@/utils/request'

const title = import.meta.env.VITE_APP_TITLE
const footerContent = defaultSettings.footerContent
const userStore = useUserStore()
const route = useRoute()
const router = useRouter()

const loginForm = ref({
  username: Cookies.get('username') || '',
  password: '',
  rememberMe: Cookies.get('username') !== undefined,
  code: '',
  uuid: ''
})

const loginRules = {
  username: [{ required: true, trigger: 'blur', message: '请输入您的账号' }],
  password: [{ required: true, trigger: 'blur', message: '请输入您的密码' }],
  code: [{ required: true, trigger: 'change', message: '请输入验证码' }]
}

const codeUrl = ref('')
const loading = ref(false)
const captchaEnabled = ref(false)
const redirect = ref(undefined)
const loginError = ref('')
const codeInputRef = ref(null)
const loginRef = ref(null)

watch(route, (newRoute) => {
  redirect.value = newRoute.query && newRoute.query.redirect
}, { immediate: true })

// 探测登录要求：验证码开关、是否免登录
getInfo().then(res => {
  captchaEnabled.value = !!res.data?.captchaEnabled
  if (captchaEnabled.value) getCode()
}).catch(() => {})

function handleLogin() {
  loginRef.value.validate(valid => {
    if (!valid) return
    loading.value = true
    loginError.value = ''
    // 记住账号只保存用户名，不保存密码
    if (loginForm.value.rememberMe) {
      Cookies.set('username', loginForm.value.username, { expires: 30 })
    } else {
      Cookies.remove('username')
    }
    userStore.login(loginForm.value).then(() => {
      const query = route.query
      const otherQueryParams = Object.keys(query).reduce((acc, cur) => {
        if (cur !== 'redirect') acc[cur] = query[cur]
        return acc
      }, {})
      router.push({ path: redirect.value || '/', query: otherQueryParams })
    }).catch(err => {
      loading.value = false
      loginError.value = errorMessage(err)
      // 验证码错误时自动聚焦验证码输入框
      if (loginError.value.includes('验证码') && codeInputRef.value) {
        codeInputRef.value.focus()
      }
      if (captchaEnabled.value) getCode()
    })
  })
}

function getCode() {
  getCodeImg().then(res => {
    const data = res.data || {}
    loginForm.value.uuid = data.uuid
    if (!data.svg) {
      captchaEnabled.value = false
      return
    }
    codeUrl.value = 'data:image/svg+xml;base64,' + btoa(unescape(encodeURIComponent(data.svg)))
  }).catch(() => {})
}
</script>

<style lang="scss" scoped>
.auth-hint {
  font-size: 12px;
  color: var(--text-secondary);
}
</style>
