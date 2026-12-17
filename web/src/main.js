import { createApp } from 'vue'
import { roleDemo } from '@/utils/auth'

import Cookies from 'js-cookie'

import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import locale from 'element-plus/es/locale/lang/zh-cn'

import '@/assets/styles/index.scss' // 全局样式：设计令牌 → 基础 → 组件覆写 → 布局
import '@/assets/styles/pvom.scss' // 光伏巡检业务页面样式

import App from './App'
import store from './store'
import router from './router'
import directive from './directive'
import plugins from './plugins'

// svg 图标
import 'virtual:svg-icons-register'
import SvgIcon from '@/components/SvgIcon'
import elementIcons from '@/components/SvgIcon/svgicon'

import { parseTime, resetForm, addDateRange, handleTree } from '@/utils/yunshu'
import { downloadFile, downloadJson, downloadText } from '@/utils/download'

// 分页组件、表格工具栏、通用卡片
import Pagination from '@/components/Pagination'
import RightToolbar from '@/components/RightToolbar'
import AppStatCard from '@/components/App/AppStatCard.vue'
import AppEmptyState from '@/components/App/AppEmptyState.vue'

// 业务公共组件：页头 / 面板 / 状态标签 / 指标卡 / 图表 / 工单操作与详情
import PvPageHeader from '@/components/Pv/PageHeader.vue'
import PvPanelCard from '@/components/Pv/PanelCard.vue'
import PvStatusTag from '@/components/Pv/StatusTag.vue'
import PvGlyph from '@/components/Pv/Glyph.vue'
import PvKpiCard from '@/components/Pv/KpiCard.vue'
import PvEChart from '@/components/Pv/EChart.vue'
import PvSiteMap from '@/components/Pv/SiteMap.vue'
import PvOrderActions from '@/components/Pv/OrderActions.vue'
import PvOrderDetail from '@/components/Pv/OrderDetail.vue'

import './permission' // 路由鉴权

const app = createApp(App)

// 全局方法挂载
app.config.globalProperties.parseTime = parseTime
app.config.globalProperties.resetForm = resetForm
app.config.globalProperties.addDateRange = addDateRange
app.config.globalProperties.handleTree = handleTree
app.config.globalProperties.downloadFile = downloadFile
app.config.globalProperties.downloadJson = downloadJson
app.config.globalProperties.downloadText = downloadText

// 全局组件挂载
app.component('Pagination', Pagination)
app.component('RightToolbar', RightToolbar)
app.component('AppStatCard', AppStatCard)
app.component('AppEmptyState', AppEmptyState)
app.component('PvPageHeader', PvPageHeader)
app.component('PvPanelCard', PvPanelCard)
app.component('PvStatusTag', PvStatusTag)
app.component('PvGlyph', PvGlyph)
app.component('PvKpiCard', PvKpiCard)
app.component('PvEChart', PvEChart)
app.component('PvSiteMap', PvSiteMap)
app.component('PvOrderActions', PvOrderActions)
app.component('PvOrderDetail', PvOrderDetail)

app.use(router)
app.use(store)
app.use(plugins)
app.use(elementIcons)
app.component('svg-icon', SvgIcon)

directive(app)

// 使用 element-plus 并设置全局组件尺寸
app.use(ElementPlus, {
  locale: locale,
  // 支持 large、default、small
  size: Cookies.get('size') || 'default'
})

app.mount('#app')

// 首个路由渲染完成后移除首屏占位
router.isReady().then(() => document.getElementById('boot-loader')?.remove())

// 生产构建由 Python 服务同源托管时启用离线外壳；Vite 开发模式不注册
if (!roleDemo && import.meta.env.PROD && 'serviceWorker' in navigator) {
  navigator.serviceWorker.register('/pv-sw.js').catch(() => {})
}
