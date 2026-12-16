import { getInfo, login, logout } from '@/api/auth'
import { getToken, setToken, removeToken } from '@/utils/auth'
import defAva from '@/assets/images/profile.jpg'

const useUserStore = defineStore('user', {
  state: () => ({
    token: getToken(),
    // 是否已完成一次登录态探测（免登录 / 已登录 / 需要登录）
    loaded: false,
    loginRequired: false,
    captchaEnabled: false,
    offline: false,
    id: '',
    username: '',
    siteId: 'KQ-SIM',
    name: '',
    roleName: '',
    role: '',
    source: '',
    avatar: defAva,
    roles: [],
    permissions: []
  }),
  getters: {
    can: (state) => (perm) => !perm || state.permissions.includes('*:*:*') || state.permissions.includes(perm),
    isReadOnly: (state) => state.role === 'viewer'
  },
  actions: {
    applyInfo(info) {
      this.loginRequired = !!info.loginRequired
      this.captchaEnabled = !!info.captchaEnabled
      const user = info.user
      if (!user) {
        this.resetIdentity()
        if (this.token) removeToken()
        this.token = ''
        return
      }
      this.id = user.id
      this.username = user.username
      this.siteId = user.siteId || 'KQ-SIM'
      this.name = user.name
      this.role = user.role
      this.roleName = user.roleName
      this.source = user.source
      this.roles = info.roles || [user.role]
      this.permissions = info.permissions || []
    },
    /** 启动时探测登录态：本机免登录直接进入，否则按令牌恢复身份 */
    async bootstrap() {
      const info = await getInfo()
      this.applyInfo(info.data)
      this.loaded = true
    },
    /** 服务不可达时按本机演示身份进入界面，写操作进入离线队列 */
    enterOffline() {
      this.offline = true
      this.loginRequired = false
      this.role = 'local'
      this.roleName = '本机演示'
      this.name = '本机演示'
      this.username = 'local'
      this.siteId = 'KQ-SIM'
      this.roles = ['local']
      this.permissions = ['*:*:*']
      this.loaded = true
    },
    async login(form) {
      const data = await login(form)
      setToken(data.token)
      this.token = data.token
      this.offline = false
      await this.bootstrap()
    },
    async logOut() {
      if (this.token) {
        try {
          await logout()
        } catch (e) {
          // 退出接口失败不阻断本地清理
        }
      }
      this.resetIdentity()
      this.token = ''
      removeToken()
    },
    resetIdentity() {
      this.id = ''
      this.username = ''
      this.siteId = 'KQ-SIM'
      this.name = ''
      this.role = ''
      this.roleName = ''
      this.source = ''
      this.roles = []
      this.permissions = []
    }
  }
})

export default useUserStore
