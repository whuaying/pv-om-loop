import auth from '@/plugins/auth'
import { constantRoutes, dynamicRoutes } from '@/router'

const usePermissionStore = defineStore('permission', {
  state: () => ({
    routes: [],
    defaultRoutes: [],
    sidebarRouters: [],
    // 是否已按当前身份注册业务路由（登录页登录后需重新生成）
    generated: false
  }),
  actions: {
    setRoutes(routes) {
      this.routes = constantRoutes.concat(routes)
    },
    setDefaultRoutes(routes) {
      this.defaultRoutes = routes
    },
    setSidebarRouters(routes) {
      this.sidebarRouters = routes
    },
    /** 按当前角色过滤业务路由；菜单与路由同源，服务端按角色做最终校验 */
    generateRoutes() {
      const accessRoutes = filterDynamicRoutes(dynamicRoutes)
      this.setRoutes(accessRoutes)
      this.setDefaultRoutes(JSON.parse(JSON.stringify(accessRoutes)))
      this.setSidebarRouters(this.routes)
      this.generated = true
      return accessRoutes
    }
  }
})

// 动态路由遍历：未声明 roles / permissions 的路由对所有角色可见
export function filterDynamicRoutes(routes) {
  const res = []
  routes.forEach(route => {
    if (route.permissions) {
      if (auth.hasPermiOr(route.permissions)) {
        res.push(route)
      }
    } else if (route.roles) {
      if (auth.hasRoleOr(route.roles)) {
        res.push(route)
      }
    } else {
      res.push(route)
    }
  })
  return res
}

export default usePermissionStore
