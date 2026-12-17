<template>
  <div class="auth-page" :class="{ 'role-demo':roleDemo }">
    <!-- 品牌信息区（移动端隐藏） -->
    <div class="auth-brand">
      <div class="brand-head">
        <img :src="logo" alt="logo" class="brand-logo" />
        <span class="brand-name">{{ title }}</span>
      </div>
      <div v-if="roleDemo" class="demo-story">
        <span><PvGlyph name="pin"/>内蒙古 · 鄂尔多斯</span>
        <h1>库布其光伏基地</h1>
        <p>组串监测<i/>空地协同巡检<i/>工单闭环</p>
      </div>
      <div v-else class="brand-body">
        <h2 class="brand-title">光伏智能巡检<br />闭环运维演示平台</h2>
        <p class="brand-desc">面向西北沙戈荒复杂地形：组串数据触发、无人机面覆盖、地面装备补点、人员按工单消缺，处置后复飞验收。</p>
        <ul class="brand-points">
          <li><el-icon><Check /></el-icon>组串电流诊断先行，无人机按告警直奔目标方阵</li>
          <li><el-icon><Check /></el-icon>工单状态机贯穿派发、处置、复飞验证与关闭</li>
          <li><el-icon><Check /></el-icon>SCADA / PMS / EAM 集成留痕，Outbox 失败重试可审计</li>
        </ul>
      </div>
      <div v-if="!roleDemo" class="brand-foot">{{ footerContent }}</div>
    </div>

    <!-- 登录表单区 -->
    <div class="auth-panel">
      <div class="auth-card">
        <template v-if="roleDemo">
          <div class="demo-brand"><img :src="logo" alt="" width="32" height="32"/>{{ title }}</div>
          <div class="demo-title">
            <h2 class="auth-title">登录巡检平台</h2>
            <span class="demo-label"><i/>本机演示</span>
          </div>
          <p class="auth-subtitle">选择演示身份，自动填入本次演示的账号和密码。</p>
          <div class="personas" role="group" aria-label="演示身份">
            <button v-for="person in roleDemo.profiles" :key="person.username" type="button" :disabled="loading"
              :aria-pressed="selected === person.username" :data-role="person.username"
              @click="choose(person.username)">
              <PvGlyph :name="roles[person.username].icon"/>
              <strong>{{ person.role }}</strong>
              <span>{{ person.name }}</span>
              <svg v-if="selected === person.username" class="tick" viewBox="0 0 16 16" aria-hidden="true">
                <circle cx="8" cy="8" r="8" fill="currentColor"/>
                <path d="m4.3 8 2.4 2.4L11.7 5.6" fill="none" stroke="var(--bg-surface)" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
              </svg>
            </button>
          </div>
          <p class="role-explainer" role="status">
            {{ filling ? '正在填入临时账号…' : roles[selected]?.access || '选择上方身份，或手动输入演示账号。' }}
          </p>
        </template>
        <template v-else>
          <h2 class="auth-title">欢迎回来</h2>
          <p class="auth-subtitle">请登录运维平台账号</p>
        </template>
        <el-alert v-if="loginError" :title="loginError" type="error" :closable="false" show-icon class="login-error-alert" />
        <el-form ref="loginRef" :model="loginForm" :rules="loginRules" label-position="top" @submit.prevent>
          <el-form-item prop="username" :label="roleDemo ? '账号' : undefined">
            <el-input v-model="loginForm.username" type="text" size="large" :auto-complete="roleDemo ? 'off' : 'username'" placeholder="账号"
              :disabled="roleDemo && (filling || loading)" @input="clearPreset" @keyup.enter="handleLogin">
              <template #prefix><svg-icon icon-class="user" class="el-input__icon input-icon" /></template>
            </el-input>
          </el-form-item>
          <el-form-item prop="password" :label="roleDemo ? '密码' : undefined">
            <el-input
              v-model="loginForm.password"
              type="password"
              size="large"
              :auto-complete="roleDemo ? 'new-password' : 'current-password'"
              :disabled="roleDemo && (filling || loading)"
              @input="clearPreset"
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
          <div v-if="!roleDemo" class="auth-options">
            <el-checkbox v-model="loginForm.rememberMe">记住账号</el-checkbox>
            <span class="auth-hint">账号由管理员在“用户管理”中创建</span>
          </div>
          <el-form-item style="width: 100%">
            <el-button :loading="loading" size="large" type="primary" class="auth-submit" :disabled="filling" @click.prevent="handleLogin">
              <span v-if="!loading && roleDemo" class="demo-submit">登录<PvGlyph name="arrow" /></span>
              <span v-else-if="!loading">登 录</span>
              <span v-else>登 录 中…</span>
            </el-button>
          </el-form-item>
        </el-form>
      </div>
      <div class="auth-foot">{{ roleDemo ? '仅限本机模拟演示 · 切换账号保留进度，重启后重置' : footerContent }}</div>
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
import { errorMessage, post } from '@/utils/request'
import { roleDemo } from '@/utils/auth'

const title = import.meta.env.VITE_APP_TITLE
const footerContent = defaultSettings.footerContent
const userStore = useUserStore()
const route = useRoute()
const router = useRouter()

const loginForm = ref({
  username: roleDemo ? '' : Cookies.get('username') || '',
  password: '',
  rememberMe: !roleDemo && Cookies.get('username') !== undefined,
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
const roles = {
  admin: { icon: 'safe', access: '管理账号与参数，可模拟故障、重置场景并执行全部运维操作。' },
  operator: { icon: 'pv-drone', access: '派发巡检任务、确认缺陷和处理工单，无平台管理权限。' },
  viewer: { icon: 'chart', access: '只读查看监测数据、告警和报表，不能派发任务或修改工单。' }
}
const selected = ref('')
const filling = ref(false)
let revision = 0
function clearPreset() {
  if (!roleDemo) return
  selected.value = ''
  loginError.value = ''
}
async function choose(username) {
  if (!roleDemo?.profiles.some(item => item.username === username) || loading.value) return
  const current = ++revision
  filling.value = true
  selected.value = username
  loginError.value = ''
  loginRef.value?.clearValidate()
  loginForm.value.username = username
  loginForm.value.password = ''
  try {
    const data = await post('/api/demo/preset', { username }, { auth: false, headers: { 'X-PV-Demo': '1' } })
    if (current === revision && data.username === username) loginForm.value.password = data.password
  } catch {
    if (current !== revision) return
    selected.value = ''
    loginError.value = '演示账号暂时不可用，请检查本机服务后重新选择身份。'
  } finally {
    if (current === revision) filling.value = false
  }
}
onMounted(() => {
  if (!roleDemo) return
  const wanted = route.query.as
  if (wanted === 'manual') return
  choose(roleDemo.profiles.some(p => p.username === wanted) ? wanted : 'admin')
})

watch(route, (newRoute) => {
  redirect.value = newRoute.query && newRoute.query.redirect
}, { immediate: true })

// 探测登录要求：验证码开关、是否免登录
getInfo().then(res => {
  captchaEnabled.value = !!res.data?.captchaEnabled
  if (captchaEnabled.value) getCode()
}).catch(() => {})

function handleLogin() {
  if (filling.value || loading.value) return
  loginRef.value.validate(valid => {
    if (!valid) return
    loading.value = true
    loginError.value = ''
    // 记住账号只保存用户名，不保存密码
    if (!roleDemo) {
      if (loginForm.value.rememberMe) Cookies.set('username', loginForm.value.username, { expires: 30 })
      else Cookies.remove('username')
    }
    userStore.login(loginForm.value).then(() => {
      if (roleDemo) {
        loginForm.value.password = ''
        const path = redirect.value
        // 切换角色统一回到总览。首次打开的站内深链仍接受原有鉴权。
        const target = typeof path === 'string' && /^\/(inspection|system|analysis|diagnosis|platform)\//.test(path)
          && (!path.startsWith('/platform/') || userStore.can('system:manage')) ? path : '/index'
        return router.replace(target)
      }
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
