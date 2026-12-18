import { createWebHistory, createRouter } from 'vue-router'
/* Layout */
import Layout from '@/layout'

/**
 * Note: 路由配置项
 *
 * hidden: true                     // 当设置 true 的时候该路由不会再侧边栏出现
 * roles: ['admin', 'operator']      // 访问路由的角色权限
 * permissions: ['system:manage']    // 访问路由的权限标识
 * meta : {
    noCache: true                   // 如果设置为true，则不会被 <keep-alive> 缓存(默认 false)
    title: 'title'                  // 设置该路由在侧边栏和面包屑中展示的名字
    icon: 'svg-name'                // 设置该路由的图标，对应路径 src/assets/icons/svg
    breadcrumb: false               // 如果设置为false，则不会在面包屑中显示
    activeMenu: '/system/user'      // 高亮指定侧边栏菜单
   }
 */

// 公共路由
export const constantRoutes = [
  {
    path: '/redirect',
    component: Layout,
    hidden: true,
    children: [
      {
        path: '/redirect/:path(.*)',
        component: () => import('@/views/redirect/index.vue')
      }
    ]
  },
  {
    path: '/login',
    component: () => import('@/views/login'),
    hidden: true
  },
  {
    path: '/:pathMatch(.*)*',
    component: () => import('@/views/error/404'),
    hidden: true
  },
  {
    path: '/401',
    component: () => import('@/views/error/401'),
    hidden: true
  },
  {
    path: '',
    component: Layout,
    redirect: '/index',
    children: [
      {
        path: '/index',
        component: () => import('@/views/index'),
        name: 'Index',
        meta: { title: '运行总览', icon: 'dashboard', affix: true }
      },
      {
        path: '/profile',
        component: () => import('@/views/system/profile/index'),
        name: 'Profile',
        meta: { title: '个人中心', icon: 'user' },
        hidden: true
      }
    ]
  }
]

// 业务路由：全部角色可见；平台管理按角色过滤。服务端对写接口做最终鉴权
export const dynamicRoutes = [
  {
    path: '/inspection',
    component: Layout,
    redirect: '/inspection/gis',
    meta: { title: '巡检指挥', icon: 'eye-open' },
    children: [
      {
        path: 'weather',
        component: () => import('@/views/inspection/weather'),
        name: 'Weather',
        meta: { title: '气象监测', icon: 'sunny' }
      },
      {
        path: 'scene',
        component: () => import('@/views/inspection/scene'),
        name: 'Scene',
        meta: { title: '六方阵跟踪', icon: 'pv-3d' }
      },
      {
        path: 'gis',
        component: () => import('@/views/gis/index'),
        name: 'Gis',
        meta: { title: '巡检指挥台', icon: 'pv-gis' }
      },
      {
        path: 'guide',
        component: () => import('@/views/guide/index'),
        name: 'PlatformGuide',
        meta: { title: '平台使用说明', icon: 'guide' }
      },
      {
        path: 'monitor',
        component: () => import('@/views/monitor/index'),
        name: 'Monitor',
        meta: { title: '组串监测', icon: 'chart' }
      },
      {
        path: 'missions',
        component: () => import('@/views/monitor/missions'),
        name: 'Missions',
        meta: { title: '巡检任务', icon: 'pv-drone' }
      }
    ]
  },
  {
    path: '/diagnosis',
    component: Layout,
    redirect: '/diagnosis/ai',
    meta: { title: '诊断与工单', icon: 'bug' },
    children: [
      {
        path: 'ai',
        component: () => import('@/views/diagnosis/ai'),
        name: 'Ai',
        meta: { title: '诊断复核', icon: 'pv-ai' }
      },
      {
        path: 'orders',
        component: () => import('@/views/diagnosis/orders'),
        name: 'Orders',
        meta: { title: '工单处置', icon: 'form' }
      },
      {
        path: 'mobile',
        component: () => import('@/views/diagnosis/mobile'),
        name: 'Mobile',
        meta: { title: '移动运维', icon: 'phone' }
      }
    ]
  },
  {
    path: '/analysis',
    component: Layout,
    redirect: '/analysis/decision',
    meta: { title: '价值分析', icon: 'skill' },
    children: [
      {
        path: 'decision',
        component: () => import('@/views/analysis/decision'),
        name: 'Decision',
        meta: { title: '智能巡检决策', icon: 'pv-route' }
      },
      {
        path: 'cleaning',
        component: () => import('@/views/analysis/cleaning'),
        name: 'Cleaning',
        meta: { title: '积灰清洗决策', icon: 'pv-clean' }
      },
      {
        path: 'value',
        component: () => import('@/views/analysis/value'),
        name: 'Value',
        meta: { title: '降本增效驾驶舱', icon: 'money' }
      },
      {
        path: 'lab',
        component: () => import('@/views/analysis/lab'),
        name: 'Lab',
        meta: { title: '调度测算', icon: 'slider' }
      },
      {
        path: 'report',
        component: () => import('@/views/analysis/report'),
        name: 'Report',
        meta: { title: '分析报告', icon: 'documentation' }
      }
    ]
  },
  {
    path: '/system',
    component: Layout,
    redirect: '/system/assets',
    meta: { title: '系统管理', icon: 'system' },
    children: [
      {
        path: 'assets',
        component: () => import('@/views/system/assets'),
        name: 'Assets',
        meta: { title: '设备台账', icon: 'tree-table' }
      },
      {
        path: 'pilot',
        component: () => import('@/views/system/pilot'),
        name: 'Pilot',
        meta: { title: '数据接入', icon: 'upload' }
      },
      {
        path: 'integrations',
        component: () => import('@/views/system/integrations'),
        name: 'Integrations',
        meta: { title: '系统集成', icon: 'link' }
      },
      {
        path: 'console',
        component: () => import('@/views/system/console'),
        name: 'Console',
        meta: { title: '演示控制台', icon: 'guide' }
      }
    ]
  },
  {
    path: '/platform',
    component: Layout,
    redirect: '/platform/user',
    meta: { title: '平台管理', icon: 'peoples' },
    permissions: ['system:manage'],
    children: [
      {
        path: 'user',
        component: () => import('@/views/system/user/index'),
        name: 'User',
        meta: { title: '用户管理', icon: 'user' }
      },
      {
        path: 'role',
        component: () => import('@/views/system/role/index'),
        name: 'Role',
        meta: { title: '角色权限', icon: 'peoples' }
      },
      {
        path: 'notice',
        component: () => import('@/views/system/notice/index'),
        name: 'Notice',
        meta: { title: '通知公告', icon: 'message' }
      },
      {
        path: 'config',
        component: () => import('@/views/system/config/index'),
        name: 'Config',
        meta: { title: '参数设置', icon: 'switch' }
      },
      {
        path: 'log',
        component: () => import('@/views/system/log/index'),
        name: 'Log',
        meta: { title: '操作日志', icon: 'log' }
      }
    ]
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes: constantRoutes,
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) {
      return savedPosition
    }
    return { top: 0 }
  }
})

// 分包懒加载失败（常见于发版后旧缓存或瞬时断网）：同一路径只自动刷新重试一次
router.onError((error, to) => {
  const msg = String(error?.message || error || '')
  if (!/Loading chunk|Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i.test(msg)) return
  const target = to?.fullPath || (location.pathname + location.search)
  const key = 'pvom-chunk-retry:' + target
  try {
    if (sessionStorage.getItem(key)) return
    sessionStorage.setItem(key, '1')
  } catch {
    return
  }
  location.assign(target)
})
router.afterEach((to) => {
  try { sessionStorage.removeItem('pvom-chunk-retry:' + to.fullPath) } catch { /* ignore */ }
})

export default router
