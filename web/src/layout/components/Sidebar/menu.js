import usePermissionStore from '@/store/modules/permission'

// 菜单与检索都只读取按登录角色生成的路由，个人中心仍由头像进入。
export function useMenuGroups() {
  const permissions = usePermissionStore()
  return computed(() => permissions.sidebarRouters.filter(parent => !parent.hidden)
    .map(parent => ({
      path: parent.path,
      title: parent.meta?.title,
      icon: parent.meta?.icon,
      links: (parent.children || []).filter(child => !child.hidden && child.name !== 'Scene' && child.meta?.title)
        .map(child => ({
          path: child.path.startsWith('/') ? child.path : parent.path + '/' + child.path,
          title: child.meta.title, icon: child.meta.icon
        }))
    })).filter(group => group.links.length))
}
