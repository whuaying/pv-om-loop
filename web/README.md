# web/ · Vue3 前端

沙戈荒光伏智能巡检闭环演示系统的新前端：Vue 3 + Element Plus + Vite + Pinia，布局、设计令牌与通用组件沿用 [RuoYi-Vue3](https://github.com/WadeZh/RuoYi-Vue3)（云枢）。
后端仍是零依赖的 `backend/server.py`，构建产物由它同源托管；旧版原生前端保留在 `/legacy/`。

## 开发与构建

```bash
cd web
npm install              # 仅改前端时需要 Node 18+
npm run dev              # http://localhost:5173 ，/api 代理到 backend/server.py（默认 127.0.0.1:8000，可在 .env.development 改 VITE_PROXY_TARGET）
npm run build            # 产出 dist/，双击 start-v4.bat 即由 Python 服务托管（dist 已纳入版本管理）
npm test                 # 纯计算模块回归（node --test）
npm run check -- src/views/xxx.vue   # 单文件语法与 import 检查；不带参数时请在后面列出要检查的文件
```

构建产物由 `backend/server.py` 同源托管：`/` 为新版入口，history 路由回退到入口页，`/legacy/` 为旧版前端，`/api/` 始终需要登录态。整体冒烟在项目根目录运行 `python -B backend/check_web.py`（临时数据库，不碰演示数据）。生产模式下注册 `public/pv-sw.js` 作为离线外壳：页面网络优先、断网回退缓存，带哈希的构建资源缓存优先，接口永不缓存。

发版前检查（改过 `web/` 或 `backend/admin.py` 都要过一遍）：

1. `npm run build`，把更新后的 `dist/` 一起提交（演示机不装 Node）。
2. 只要改了前端产物或离线策略，就把 `public/pv-sw.js` 的 `CACHE` 版本加一（`pvom-web-v42` → `pvom-web-v421`），并保证 `public/pv-sw.js` 与 `dist/pv-sw.js` 一致，否则评委的浏览器会继续吃旧缓存。
3. `npm test`：含 `test/cleaning-parity.test.mjs`，校验 `src/utils/cleaning.js` 与旧版 `frontend/cleaning.js` 数值逐位一致；只改了一边就会红。
4. 项目根目录 `python -B backend/check_web.py`（需 Python Playwright + Chrome）与 `python -B -m unittest discover -s backend`。

## 目录

```text
web/src/
├─ api/                 # 接口层，页面不直接 fetch
│  ├─ auth.js           #   登录态、登录、登出、改密
│  ├─ system.js         #   用户 / 角色矩阵 / 操作日志 / 通知公告 / 参数
│  ├─ station.js        #   模拟场景、任务、缺陷、工单、集成、GIS、照片、遥测
│  └─ v1.js             #   V4 协同排程（context / preview / commit）
├─ store/modules/
│  ├─ station.js        # 全站状态：1.5s 轮询 /api/state（ETag）、选择状态、全部写操作、离线队列
│  ├─ tour.js           # 自动闭环巡演（暂停 / 跳过等待 / 终止）
│  ├─ user.js           # 登录态、角色与权限（can(perm)）
│  ├─ notice.js         # 通知公告（顶栏铃铛与工作台共用）
│  └─ app / settings / permission / tagsView   # 云枢布局 store
├─ utils/
│  ├─ request.js        # fetch 封装：Bearer 令牌、code!==0 抛 ApiError、401 跳登录
│  ├─ status.js         # 状态文字→标签色型、工单动作表、指标文案
│  ├─ format.js         # fmt / num / median / cv / arrayCode / eventTypeName
│  ├─ chartTheme.js     # useChartTheme()：图表配色随亮暗主题
│  ├─ cleaning.js lab.js valueLab.js pilot.js   # 纯计算模块（与旧版逐位一致，有单测）
│  └─ offlineQueue.js display.js download.js
├─ components/Pv/       # 业务公共组件（已全局注册，模板里直接用）
├─ layout/              # 云枢布局：侧边栏 / 顶栏 / 页签 / 布局设置 + NoticeBell
└─ views/               # 页面，路径与路由一一对应
```

## 页面约定

### 1. 骨架

```vue
<template>
  <div class="app-container pv-page">
    <pv-page-header title="工单中心" description="缺陷、备件、人员、处理记录与复飞验证全链路留痕">
      <template #actions>
        <el-button v-hasPermi="['order:transition']" type="primary" @click="...">新建</el-button>
      </template>
    </pv-page-header>

    <div class="pv-grid">
      <pv-panel-card class="pv-col-7" title="标题" tag="口径说明">
        <template #extra><el-button link type="primary">查看全部</el-button></template>
        内容
      </pv-panel-card>
    </div>
  </div>
</template>

<script setup name="Orders">
// vue / vue-router / pinia 的 API（ref、computed、watch、useRouter…）已自动引入，无需 import
import useStationStore from '@/store/modules/station'
const station = useStationStore()
</script>

<style lang="scss" scoped>
/* 页面私有样式写在这里；通用样式见 assets/styles/pvom.scss */
</style>
```

- `<script setup name="X">` 的 `name` **必须与路由 name 一致**，否则页签 keep-alive 失效。
- 参考实现：`src/views/index.vue`（运行总览）。

### 2. 全局组件

| 组件 | 说明 |
|---|---|
| `<pv-page-header title description>` | 页头，`#actions` 放右侧按钮，`#title` 可整体覆盖 |
| `<pv-panel-card title tag flush>` | 面板卡片；`#extra` 放标题右侧内容；`flush` 用于贴边的表格 / 列表 |
| `<pv-status-tag :status="o.status" />` | 状态文字 → 彩色标签（映射见 `utils/status.js`） |
| `<pv-kpi-card label value unit sub tone to />` | 指标卡；`tone` = danger / warning / success / info；`to` 可点击跳转 |
| `<pv-e-chart :option="option" :height="260" />` | ECharts 封装，自动 resize、随主题重建 |
| `<pv-order-actions :order="o" size="small" />` | 按工单状态渲染流转按钮（含“模拟复飞不通过”） |
| `<pv-order-detail :order="o" />` | 工单详情（位置 / 责任人 / 备件 / 指标 / 复飞 / 外部单号） |
| `<app-empty-state text icon>` | 空状态，默认插槽放操作按钮 |
| `<pagination v-model:page v-model:limit :total @pagination="getList" />` | 分页 |

### 3. 数据与操作

- 实时数据一律来自 `useStationStore()`：`station.kpi / arrays / strings / alarms / defects / missions / workOrders / events / connectors / outbox / integrationLogs / mappings / gis / history / scenario / assetBook / currentEvidence / target / targetArray`，派生 getter：`activeAlarms / openOrders / runningMissions / stringsOf(arrayId) / workOrder(id) / defect(id)`。
- 状态每 1.5 秒轮询刷新（ETag 未变化不更新），**页面不要自己 fetch `/api/state`，也不要拷贝一份数据**，直接在 `computed` 里用。
- 写操作走 store：`station.trigger(kind)`、`station.resetDemo()`、`station.createMission(type, target)`、`station.confirmDefect(id)`、`station.transition(id, action, extra)`、`station.followAlarm(id)`、`station.openZone(id)`、`station.syncConnector(id)`、`station.syncAll()`、`station.toggleOutage(id, enabled)`、`station.retryOutbox(id)`、`station.uploadGeoJson(file)`、`station.uploadPhoto(file, workOrderId)`、`station.exportWorkOrdersCsv()`；它们已带成功 / 失败提示与必要的页面跳转。
- 选择状态也放 store（跨页共享）：`station.selectedWO / selectedDefect / zone / orderFilter / listMode / bigMap / road / gisLayers`，用 `station.selectWO(id)`、`station.selectDefect(id)` 修改。`road` 为道路通行状态（0 主路 / 1 北侧绕行 / 2 全部阻断），调度测算页修改，GIS 与移动导航用 `labRoute(station.road, isDust)`（`utils/lab.js`）取路线。
- 其他接口用 `api/` 下的函数或 `import { get, post } from '@/utils/request'`；错误用 `ElMessage.error(errorMessage(err))` 提示。注意两者返回值不同：`post()` 直接返回 `data`；`get()` 返回完整的 `{ code, data }`，按需取 `.data`。`/api/state` 轮询在 `station.js` 内自带令牌与 ETag 处理，页面不要自己请求。
- 自动巡演：`useTourStore()` 的 `start() / togglePause() / requestSkip() / stop()`，状态 `running / paused / step`。
- 权限：`useUserStore().can('sim:trigger')`；原生元素上可用 `v-hasPermi="['sim:trigger']"`。**组件上（el-button 可以，el-dropdown-item / el-table-column 等片段根组件不行）优先用 `v-if="userStore.can(...)"`。**
  权限标识：`sim:trigger` 注入场景、`sim:reset` 重置 / 巡演、`assets:edit` 台账编辑、`integration:failure` 模拟故障、`integration:sync` 同步与重试、`mission:create`、`defect:confirm`、`order:transition`、`gis:import`、`plans:commit`、`photo:upload`、`pilot:replay`、`system:manage`（平台管理）。只读用户无任何写权限，服务端做最终校验。

### 4. 样式

- 颜色、圆角、间距只用 `tokens.scss` 的变量：`--color-primary / -success / -warning / -danger`、`--bg-page / -surface / -surface-2 / -hover / -muted`、`--text-primary / -regular / -secondary`、`--border-base / -light / -lighter`、`--radius-md / -lg`、`--space-1…12`、`--text-xs…-3xl`、`--font-mono`。
- 业务语义色用 `pvom.scss` 的变量：`--pv-info / -ok / -warn / -danger / -accent` 与对应的 `-bg`；业务字号 `--pv-size / --pv-small / --pv-large / --pv-number`（随显示模式缩放，不要写死 px）。
- 业务类名统一 `pv-` 前缀，通用块见 `pvom.scss`：`pv-strip`（提示条）、`pv-proof`（判据证据）、`pv-kv`、`pv-timeline` / `pv-tl-item`、`pv-feed-item`、`pv-note`、`pv-mono`、`pv-zones / pv-zone`、`pv-alert`、`pv-kanban / pv-column / pv-order-card`、`pv-evidence / pv-visual-*`、`pv-step`、`pv-script-item`、`pv-params`、`pv-cost`、`pv-chips`、`pv-gis-svg`、`pv-site-map`。新增通用样式请加到 `pvom.scss`。
- 必须同时适配亮 / 暗主题（`html.dark`）和窄屏（≤768px）。暗色下不要用写死的浅色底。
- 路演模式（`html[data-display=show]`）下带 `pv-hide-show` 的次要信息会隐藏。

### 5. 文案与边界

- 沿用旧版的中文文案、数据口径和免责说明（“模拟”“未经企业验证”“仅演示”等），不得删除。
- 不用 `v-html`；不引入新的 npm 依赖；不修改 `api/`、`store/`、`layout/`、`utils/`、`assets/styles/pvom.scss` 以外的公共文件（需要改动公共文件时先说明）。
- 图标：`<svg-icon icon-class="pv-drone" />`（`assets/icons/svg`），Element Plus 图标直接用 `<el-icon><ArrowDown /></el-icon>` 并 import。

## 路由与页面

| 路由 | name | 文件 | 旧版来源（frontend/app.js 等） |
|---|---|---|---|
| /index | Index | views/index.vue | overviewView |
| /inspection/weather | Weather | views/inspection/weather.vue | 新增（气象监测） |
| /inspection/scene | Scene | views/inspection/scene.vue | 新增（三维孪生，vendor three.js + 程序化 GLB，二维回退） |
| /inspection/gis | Gis | views/gis/index.vue | gisView / gisMap / geoJsonOverlay |
| /inspection/monitor | Monitor | views/monitor/index.vue | monitorView / currentBars / trendChart |
| /inspection/missions | Missions | views/monitor/missions.vue | missionsView |
| /diagnosis/ai | Ai | views/diagnosis/ai.vue | aiView / ivChart |
| /diagnosis/orders | Orders | views/diagnosis/orders.vue | ordersView / orderCard / orderDetail |
| /diagnosis/mobile | Mobile | views/diagnosis/mobile.vue | mobileView |
| /analysis/decision | Decision | views/analysis/decision.vue | frontend/decision.js `Decision` |
| /analysis/cleaning | Cleaning | views/analysis/cleaning.vue | frontend/cleaning.js `Cleaning.view/result` |
| /analysis/value | Value | views/analysis/value.vue | `ValueLab` |
| /analysis/lab | Lab | views/analysis/lab.vue | frontend/lab.js `Lab.view/results` |
| /analysis/report | Report | views/analysis/report.vue | reportView |
| /system/assets | Assets | views/system/assets.vue | frontend/assets.js |
| /system/pilot | Pilot | views/system/pilot.vue | frontend/pilot.js `Pilot.view` |
| /system/integrations | Integrations | views/system/integrations.vue | integrationsView |
| /system/console | Console | views/system/console.vue | consoleView |
| /platform/user | User | views/system/user/index.vue | 新增 |
| /platform/role | Role | views/system/role/index.vue | 新增 |
| /platform/notice | Notice | views/system/notice/index.vue | 新增 |
| /platform/config | Config | views/system/config/index.vue | 新增 |
| /platform/log | Log | views/system/log/index.vue | 新增 |
| /profile | Profile | views/system/profile/index.vue | 新增 |

## 平台管理接口（`api/system.js`，服务端 `backend/admin.py`）

统一返回 `{ code: 0, data }`；失败 `code !== 0` 且带 `message`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/auth/info` | 登录态：`{ loginRequired, captchaEnabled, user: { id, username, name, role, roleName, source, lastLoginAt } \| null, roles, permissions }` |
| GET | `/api/auth/captcha` | `{ uuid, svg }`（svg 为内联 SVG 字符串） |
| POST | `/api/auth/login` | `{ username, password, code, uuid }` → `{ token }` |
| POST | `/api/auth/logout` | 注销当前会话 |
| POST | `/api/auth/password` | `{ oldPassword, newPassword }` 修改本人密码 |
| GET | `/api/system/users?keyword=&role=&status=` | `{ total, rows: [{ id, username, name, role, status('0'正常 '1'停用), source('env'环境变量 / 'db'本地), createdAt, lastLoginAt }] }` |
| POST | `/api/system/users` | `{ action: create\|update\|delete\|resetPassword\|changeStatus, user, userId, password }` |
| GET | `/api/system/roles` | `[{ key, name, desc, builtin, users, scopes: [{ key, name, allowed }] }]` |
| GET | `/api/system/logs?page=&size=&action=&role=&keyword=&beginTime=&endTime=` | `{ total, rows: [{ id, ts, action, title, user, role, ip, method, path, detail, status }] }` |
| POST | `/api/system/logs/clear` | 清空操作日志 |
| GET | `/api/system/notices` | `[{ id, title, type('通知'\|'公告'), content, status('0'正常 '1'关闭'), createdBy, createdAt, updatedAt }]` |
| POST | `/api/system/notices` | `{ action: create\|update\|delete, notice }` |
| GET | `/api/system/configs` | `[{ key, name, value, type('number'\|'boolean'), group, remark, min, max, step }]` |
| POST | `/api/system/configs` | `{ items: [{ key, value }] }` |

角色：`admin` 管理员、`operator` 操作员、`viewer` 只读、`local` 本机免登录演示（等同管理员）。管理员与 `local` 持有通配权限 `*:*:*`；只读用户没有任何业务写权限，但本人改密、退出登录对所有角色开放。

登录方式由服务端决定：未设置 `PVOM_ADMIN` 且请求来自本机回环时免登录（`loginRequired=false`）；否则进入登录页，会话令牌放在 Cookie `PVOM-Token`，12 小时滑动过期，连续 5 次密码错误锁定 5 分钟。路由守卫（`src/permission.js`）在首次进入和登录后各生成一次动态路由，`/platform/*` 仅对持有 `system:manage` 的角色注册，其余角色访问得到 404 页。
