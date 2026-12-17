import router from './router'
import { roleDemo } from '@/utils/auth'
import { ElMessage } from 'element-plus'
import NProgress from 'nprogress'
import 'nprogress/nprogress.css'
import useUserStore from '@/store/modules/user'
import useSettingsStore from '@/store/modules/settings'
import usePermissionStore from '@/store/modules/permission'
import { errorMessage } from '@/utils/request'

NProgress.configure({ showSpinner: false })

const whiteList = ['/login', '/401', '/404']

router.beforeEach(async (to) => {
  NProgress.start()
  if (to.meta.title) useSettingsStore().setTitle(to.meta.title)
  const userStore = useUserStore()
  const permissionStore = usePermissionStore()

  // 首次进入（探测登录态）或登录后尚未生成动态路由时，先确定身份再注册业务路由
  if (!userStore.loaded || !permissionStore.generated) {
    if (!userStore.loaded) {
      try {
        await userStore.bootstrap()
      } catch (err) {
        // 后端未启动：以离线快照进入，写操作进入本机待办队列
        if (roleDemo) {
          // 账号演示必须由在线服务判定角色，不能降级成免登录的 local。
          ElMessage.warning('登录演示服务未连接，请重新启动后刷新页面。')
          NProgress.done()
          return to.path === '/login' ? true : { path: '/login', replace: true }
        }
        userStore.enterOffline()
        ElMessage.warning(errorMessage(err))
      }
    }
    if (roleDemo && to.path === '/login' && userStore.token) {
      NProgress.done()
      return { path: '/index', replace: true }
    }
    if (to.path === '/login' && !userStore.loginRequired) {
      NProgress.done()
      return { path: '/' }
    }
    if (whiteList.includes(to.path)) {
      // 登录页与错误页不需要登录态，也不生成动态路由
      NProgress.done()
      return true
    }
    if (userStore.loginRequired && !userStore.token) {
      NProgress.done()
      return `/login?redirect=${encodeURIComponent(to.fullPath)}`
    }
    // 根据角色生成可访问的路由，并重新导航以确保动态路由已注册
    const accessRoutes = permissionStore.generateRoutes()
    accessRoutes.forEach(route => {
      router.addRoute(route)
    })
    return { ...to, replace: true }
  }

  if (to.path === '/login') {
    // 本机免登录模式直接进入系统
    NProgress.done()
    return userStore.loginRequired && !(roleDemo && userStore.token) ? true : { path: '/' }
  }
  if (userStore.loginRequired && !userStore.token) {
    NProgress.done()
    return whiteList.includes(to.path) ? true : `/login?redirect=${encodeURIComponent(to.fullPath)}`
  }
  return true
})

router.afterEach(() => {
  NProgress.done()
  closeLingeringTooltips()
})

/**
 * 关闭因路由切换而残留的 tooltip 气泡：
 * 页面被 keep-alive 缓存时，hover 中的行内按钮/侧栏菜单在跳转后不会触发 mouseleave。
 */
function closeLingeringTooltips() {
  document.querySelectorAll('[aria-describedby]').forEach(el => {
    el.dispatchEvent(new MouseEvent('mouseleave', { bubbles: false }))
    el.blur?.()
  })
  document.querySelectorAll('.el-popper.el-tooltip[aria-hidden="false"]').forEach(popper => {
    popper.setAttribute('aria-hidden', 'true')
    popper.style.display = 'none'
  })
}
