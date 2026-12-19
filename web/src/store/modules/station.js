import router from '@/router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { post, errorMessage, handleRelogin } from '@/utils/request'
import { getToken, roleDemo } from '@/utils/auth'
import * as offline from '@/utils/offlineQueue'
import useTourStore from './tour'
import useUserStore from './user'

const SNAPSHOT_KEY = roleDemo ? 'pvom-v49-snapshot:' + roleDemo.run : 'pvom-v49-snapshot'
const POLL_MS = 1500

offline.setQueueIdentityProvider(() => {
  try {
    const identity = useUserStore()
    return { username: identity.username, id: identity.id, siteId: roleDemo ? `role-demo-${roleDemo.run}` : identity.siteId }
  } catch { return { username: 'anonymous', siteId: 'KQ-SIM' } }
})

export const findId = (items, id) => (items || []).find(x => x.id === id)

function readSnapshot() {
  try {
    return JSON.parse(localStorage.getItem(SNAPSHOT_KEY) || 'null')
  } catch {
    return null
  }
}

/**
 * 全站实时状态：轮询 /api/state（ETag 未变化时跳过），承载选择状态与全部写操作。
 * 断网时回退到本机快照，写操作进入离线队列，恢复后顺序补发。
 */
const useStationStore = defineStore('station', {
  state: () => ({
    data: null,
    replay007: null,
    tween: null,
    frame: 0,
    renderTime: 0,
    loaded: false,
    offline: false,
    lastSeen: '',
    etag: null,
    serial: 0,
    timer: null,
    flushing: false,
    // 选择状态
    selectedWO: null,
    selectedDefect: null,
    zone: null,
    orderFilter: '',
    listMode: false,
    bigMap: false,
    // 道路通行状态（调度测算页修改，GIS 与移动导航共用）：0 主路 / 1 北侧绕行 / 2 全部阻断
    comparisonPlan: null,
    road: 0,
// ndvi 默认关闭，避免遥感辅助底色覆盖业务告警配色；用户可在图层控制中按需开启
    gisLayers: { terrain: true, roads: true, heat: true, route: true, devices: true, fence: false, compare: true, ndvi: false },
    // 本会话内的 KPI 短期走势：每次轮询真实取到的数值，仅用于卡片 sparkline，不是长期历史
    kpiTrail: { pr: [], todayGenerationMwh: [], estimatedLossKwh: [] },
    // 多期巡检对比的基准/本期选择，报告页与 GIS 页共用同一次对比结果
    inspectionCompare: { olderId: '', newerId: '' }
  }),
  getters: {
    kpi: (s) => s.data?.kpi || {},
    station: (s) => s.data?.station || {},
    arrays: (s) => s.data?.arrays || [],
    strings: (s) => s.data?.strings || [],
    alarms: (s) => s.data?.alarms || [],
    defects: (s) => s.data?.defects || [],
    missions: (s) => s.data?.missions || [],
    // Interpolate only between received samples. This clock is shared by GIS, 3D and task cards.
    displayMissions() {
      const tween=this.tween
      if (!tween || this.offline) return this.missions
      const k=Math.min(1,Math.max(0,(this.renderTime-tween.start)/tween.duration))
      return this.missions.map(m=>{
        const from=tween.from[m.id]
        return from==null ? m : {...m,progress:from+(m.progress-from)*k}
      })
    },
    workOrders: (s) => s.data?.workOrders || [],
    events: (s) => s.data?.events || [],
    history: (s) => s.data?.history || [],
    connectors: (s) => s.data?.connectors || [],
    outbox: (s) => s.data?.outbox || [],
    integrationLogs: (s) => s.data?.integrationLogs || [],
    mappings: (s) => s.data?.mappings || [],
    gis: (s) => s.data?.gis || {},
    scenario: (s) => s.data?.scenario || { fuse: false, dust: false, active: null, recovered: [] },
    assetBook: (s) => s.data?.assetBook || null,
    currentEvidence: (s) => s.data?.currentEvidence || null,
    dustAreas: (s) => s.data?.dustAreas || [],
    // 断路演示目标组串（由台账映射派生）
    target: (s) => s.strings.find(x => x.id === s.assetBook?.target) || null,
    targetArray() {
      return this.target?.arrayId || 'A03'
    },
    activeAlarms() {
      return this.alarms
        .filter(a => ['活动', '处理中'].includes(a.status))
        .sort((a, b) => Number(b.level === '紧急') - Number(a.level === '紧急'))
    },
    openOrders() {
      return this.workOrders.filter(o => o.status !== '已关闭')
    },
    runningMissions() {
      return this.missions.filter(m => ['飞行中', '执行中'].includes(m.status))
    },
    workOrder: (s) => (id) => findId(s.data?.workOrders, id),
    defect: (s) => (id) => findId(s.data?.defects, id),
    stringsOf: (s) => (arrayId) => (s.data?.strings || []).filter(x => x.arrayId === arrayId),
    // 多期巡检对比：按稳定资产/方阵 + 告警类型关联，新一期没有记录只标“缺少本期证据”，不自动推断为已修复
    inspectionHistoryRows: (s) => [...(s.data?.inspectionHistory || s.defects.map(d => ({ id: d.id, ts: d.ts, arrayId: d.arrayId, stringId: d.stringId, kind: d.thermalKind, status: d.status, summary: d.summary })))].sort((a, b) => String(a.ts).localeCompare(String(b.ts))),
    inspectionChangeRows() {
      const rows = this.inspectionHistoryRows
      const a = rows.find(x => x.id === this.inspectionCompare.olderId)
      const b = rows.find(x => x.id === this.inspectionCompare.newerId)
      if (!a && !b) return []
      const key = x => `${x.arrayId || '未知'}|${x.stringId || ''}|${x.kind || ''}`
      const prev = new Map((a ? [a] : []).map(x => [key(x), x]))
      const curr = new Map((b ? [b] : []).map(x => [key(x), x]))
      return [...new Set([...prev.keys(), ...curr.keys()])].map(id => {
        const x = prev.get(id), y = curr.get(id)
        return {
          asset: id.split('|').slice(0, 2).join(' / '),
          arrayId: (y || x)?.arrayId || null,
          previous: x?.status || x?.summary || '无记录',
          current: y?.status || y?.summary || '无记录',
          change: !x ? '新增' : !y ? '缺少本期证据' : x.status === '已关闭' && y.status !== '已关闭' ? '复发' : x.status !== y.status ? '状态变化' : '持续',
          evidence: y?.fusion?.independentDirect ? `${y.fusion.independentDirect} 份独立凭据` : '待核证'
        }
      })
    },
    // 按方阵归并的变化结论，供 GIS 地图高亮：一个方阵内若有多条记录，取最高优先级的变化类型
    inspectionChangeByArray() {
      const priority = { 新增: 4, 复发: 3, 状态变化: 2, 持续: 1, 缺少本期证据: 0 }
      const byArray = new Map()
      for (const row of this.inspectionChangeRows) {
        const id = row.arrayId
        if (!id) continue
        const existing = byArray.get(id)
        if (!existing || priority[row.change] > priority[existing.change]) byArray.set(id, row)
      }
      return byArray
    }
  },
  actions: {
    start() {
      if (this.timer) return
      this.refresh(true)
      this.timer = setInterval(() => this.refresh(true), POLL_MS)
    },
    stop() {
      cancelAnimationFrame(this.frame)
      this.tween=null
      clearInterval(this.timer)
      this.timer = null
    },
    applyState(data) {
      const from={}
      const previous=new Map(this.displayMissions.map(m=>[m.id,m]))
      for(const m of data?.missions||[]){
        const a=previous.get(m.id)
        if(!this.offline && a && a.status==='飞行中' && m.status===a.status && !a.weatherHold && !m.weatherHold
          && a.drone===m.drone && m.progress>a.progress && m.progress-a.progress<35)from[m.id]=a.progress
      }
      cancelAnimationFrame(this.frame)
      this.tween=null
      this.data = data
      if(Object.keys(from).length){
        this.renderTime=performance.now()
        this.tween={from,start:this.renderTime,duration:POLL_MS*.95}
        const paint=now=>{
          if(!this.tween)return
          if(this.offline||now-this.tween.start>=this.tween.duration){this.tween=null;return}
          if(now-this.renderTime>=32)this.renderTime=now
          this.frame=requestAnimationFrame(paint)
        }
        this.frame=requestAnimationFrame(paint)
      }
      this.loaded = true
      const kpi = data?.kpi || {}
      const TRAIL_MAX = 30
      for (const key of Object.keys(this.kpiTrail)) {
        if (typeof kpi[key] !== 'number' || Number.isNaN(kpi[key])) continue
        const trail = this.kpiTrail[key]
        trail.push(kpi[key])
        if (trail.length > TRAIL_MAX) trail.shift()
      }
      try {
        localStorage.setItem(SNAPSHOT_KEY, JSON.stringify({ time: new Date().toLocaleString(), data }))
      } catch (e) {
        // 快照仅用于断网兜底，写入失败可忽略
      }
      if (!findId(this.workOrders, this.selectedWO)) this.selectedWO = null
      if (!findId(this.defects, this.selectedDefect)) this.selectedDefect = null
      if (!this.selectedWO && this.workOrders.length) this.selectedWO = this.workOrders[0].id
      if (!this.selectedDefect && this.defects.length) this.selectedDefect = this.defects[0].id
      // 多期对比默认选最早一次为基准、最近一次为本期；后续保留用户的手动选择
      const rows = this.inspectionHistoryRows
      if (rows.length > 1) {
        if (!findId(rows, this.inspectionCompare.olderId)) this.inspectionCompare.olderId = rows[0].id
        if (!findId(rows, this.inspectionCompare.newerId)) this.inspectionCompare.newerId = rows[rows.length - 1].id
      }
    },
    /** silent 为 false 时（仅启动调用）把连接异常抛给调用方 */
    async refresh(silent = true) {
      const serial = ++this.serial
      // 轮询同样需要携带会话令牌（登录模式下不带令牌会被服务端拒绝）
      const token = getToken()
      try {
        const res = await fetch('/api/state', {
          cache: 'no-store',
          headers: {
            ...(token ? { Authorization: 'Bearer ' + token } : {}),
            ...(this.etag ? { 'If-None-Match': this.etag } : {})
          }
        })
        if (serial !== this.serial) return
        if (res.status === 401 || res.status === 403) {
          // 登录态失效由 request 层统一处理（跳转登录页），这里只停止后续轮询
          this.stop()
          if (token && res.status === 401) handleRelogin('/api/state')
          if (!silent) throw new Error('登录状态已失效，请刷新页面重新登录')
          return
        }
        if (res.status === 304 && !this.offline) return
        this.etag = res.headers.get('ETag')
        const json = await res.json()
        if (json.code !== 0) throw new Error(json.message || '接口异常')
        if (serial !== this.serial) return
        const wasOffline = this.offline
        this.offline = false
        this.applyState(json.data)
        if (wasOffline) this.flushQueue()
      } catch (err) {
        this.etag = null
        if (!this.offline) {
          this.offline = true
          const cached = readSnapshot()
          if (cached) {
            this.data = cached.data
            this.lastSeen = cached.time
            this.loaded = true
          }
        }
        if (!silent) throw err
      }
    },
    /** 发送写请求后刷新状态；接口层错误原样抛出，由调用方提示 */
    async api(path, body) {
      const data = await post(path, body)
      await this.refresh(true)
      return data
    },
    /** 带统一提示的写操作：成功返回数据，失败返回 null */
    async run(promise, successMessage) {
      try {
        const data = await promise
        await this.refresh(true)
        if (successMessage) ElMessage.success(successMessage)
        return data
      } catch (err) {
        ElMessage.error(errorMessage(err))
        return null
      }
    },
    async flushQueue() {
      if (this.flushing || this.offline || !offline.queueLength()) return
      this.flushing = true
      try {
        const count = await offline.flush((path, body) => post(path, body))
        await this.refresh(true)
        ElMessage.success(`离线记录已同步（${count} 条）`)
      } catch (err) {
        ElMessage.warning('待同步记录已保留 · ' + errorMessage(err))
      } finally {
        this.flushing = false
      }
    },
    async dropQueued() {
      try {
        await ElMessageBox.confirm('放弃首条本机未同步记录？', '提示', { type: 'warning' })
      } catch {
        return
      }
      offline.dropFirst()
    },

    /* ---------- 选择与跳转 ---------- */
    selectWO(id) {
      this.selectedWO = id
      this.selectedDefect = this.workOrder(id)?.defectId || null
    },
    selectDefect(id) {
      this.selectedDefect = id
      this.selectedWO = this.defect(id)?.workOrderId || null
    },
    followAlarm(id) {
      const alarm = this.alarms.find(a => a.id === id)
      if (alarm?.kind === 'weather') {
        router.push('/inspection/weather')
        return
      }
      const w = this.workOrders.find(o => o.alarmId === id)
      const d = this.defects.find(x => x.alarmId === id)
      this.orderFilter = ''
      this.selectedWO = w?.id || null
      this.selectedDefect = d?.id || null
      router.push(w ? '/diagnosis/orders' : d ? '/diagnosis/ai' : '/inspection/missions')
    },
    openZone(id) {
      this.zone = id
      router.push('/inspection/monitor')
    },

    /* ---------- 写操作 ---------- */
    async trigger(kind, profile = 'sand') {
      return this.run(post('/api/sim/trigger', { scenario: kind, profile }), kind === 'fuse' ? '已注入组串断路异常' : '已注入积灰异常')
    },
    async injectWeather(kind, hours = 2) {
      const labels = { sandstorm: '沙尘暴', gale: '大风', rain: '降水', heatwave: '高温热浪', coldwave: '寒潮降温' }
      return this.run(post('/api/sim/weather', { action: 'inject', kind, hours }), `已注入${labels[kind] || '气象'}过程`)
    },
    async clearWeatherProcess() {
      return this.run(post('/api/sim/weather', { action: 'clear' }), '气象过程已清除，恢复正常')
    },
    async resetDemo() {
      const tour = useTourStore()
      tour.stop(true)
      this.orderFilter = ''
      this.zone = this.targetArray
      this.comparisonPlan = null
      this.selectedWO = null
      this.selectedDefect = null
      const data = await this.run(post('/api/sim/reset'), '演示数据已重置，设备台账与账号配置已保留')
      if (data) router.push('/index')
      return data
    },
    async createMission(type, target, workOrderId = null) {
      try {
        const m = await this.api('/api/missions', { type, target, workOrderId })
        ElMessage.success('巡检任务已创建：' + m.id)
        if (m.weatherHold) ElMessage.warning({ message: '气象暂缓：' + m.weatherHold, duration: 6000 })
        router.push('/inspection/missions')
        return m
      } catch (err) {
        ElMessage.error(errorMessage(err))
        return null
      }
    },
    async confirmDefect(id) {
      try {
        const wo = await this.api(`/api/defects/${encodeURIComponent(id)}/confirm`)
        this.selectedWO = wo.id
        this.orderFilter = ''
        ElMessage.success('已生成工单 ' + wo.code)
        router.push('/diagnosis/orders')
        return wo
      } catch (err) {
        ElMessage.error(errorMessage(err))
        return null
      }
    },
    async transition(id, action, extra = {}) {
      const note = action === 'complete'
        ? (extra.verifyOutcome === 'fail' ? '现场处理后模拟复飞指标仍未恢复。' : '现场处理完成，提交复飞验证。')
        : ''
      const path = `/api/work-orders/${encodeURIComponent(id)}/transition`
      const body = {
        action,
        note,
        ...extra,
        requestId: `wo-${id}-${action}-${this.workOrder(id)?.status || 'unknown'}`,
        operationId: `wo-${id}-${action}-${this.workOrder(id)?.status || 'unknown'}`,
        expectedStatus: this.workOrder(id)?.status
      }
      // 离线或存在待补发记录时只入队，保证同一工单按顺序到达服务端
      if (this.offline || offline.queueLength()) {
        if (offline.hasQueued(path, {id})) {
          ElMessage.warning('请先同步此工单的上一步')
          return null
        }
        offline.stash(path, body)
        ElMessage.info('已保存至本机，联网后按顺序同步')
        return null
      }
      try {
        const wo = await this.api(path, body)
        this.selectedWO = wo.id
        this.orderFilter = ''
        ElMessage.success('工单状态已更新：' + wo.status)
        if (action === 'complete') router.push('/inspection/missions')
        if (action === 'close') router.push('/analysis/report')
        return wo
      } catch (err) {
        if (err.code === 0) {
          offline.stash(path, body)
          ElMessage.info('已保存至本机，联网后按顺序同步')
          return null
        }
        ElMessage.error(errorMessage(err))
        return null
      }
    },
    async uploadPhoto(file, workOrderId) {
      const photo = await compressPhoto(file)
      const payload = { id: workOrderId, photo, requestId:`photo-${workOrderId}-${await photoDigest(photo)}`, operationId:`photo-${workOrderId}-${await photoDigest(photo)}` }
      if (this.offline) {
        offline.stash('/api/photo', payload)
        ElMessage.info('照片已暂存本机，联网后同步')
        return true
      }
      try {
        await this.api('/api/photo', payload)
        ElMessage.success('照片已上传')
        return true
      } catch (err) {
        if (err.code === 0) {
          offline.stash('/api/photo', payload)
          ElMessage.info('照片已暂存本机，联网后同步')
          return true
        }
        throw err
      }
    },
    async uploadGeoJson(file) {
      const text = await file.text()
      const geoJson = JSON.parse(text)
      await this.api('/api/gis/geojson', { name: file.name, geoJson })
      ElMessage.success('GeoJSON 图层已导入')
    },
    syncConnector(id) {
      return this.run(post(`/api/integrations/${encodeURIComponent(id)}/sync`), '同步检查完成')
    },
    syncAll() {
      return this.run(post('/api/integrations/sync-all'), '全部通道检查完成')
    },
    async toggleOutage(id, enabled) {
      return this.run(
        post(`/api/integrations/${encodeURIComponent(id)}/failure`, { enabled }),
        enabled ? '已模拟该通道故障，后续消息进入重试队列' : '通道已恢复'
      )
    },
    retryOutbox(id) {
      return this.run(post(`/api/integrations/outbox/${encodeURIComponent(id)}/retry`), '消息重试成功')
    },
    /** 工单台账 CSV 导出 */
    exportWorkOrdersCsv() {
      const headers = ['工单号', '标题', '位置', '设备编码', '状态', '责任人', '损失kWh/日', '外部EAM单号', '外部PMS单号', '创建时间', '关闭时间']
      const rows = this.workOrders.map(w => [
        w.code, w.title, w.location, w.deviceCode || '', w.status, w.assignee, w.lossKwhPerDay || 0,
        w.externalIds?.eam || '', w.externalIds?.pms || '', w.ts, w.closedAt || ''
      ])
      const csv = [headers, ...rows].map(r => r.map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(',')).join('\r\n')
      const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `光伏巡检工单_${new Date().toISOString().slice(0, 10)}.csv`
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      ElMessage.success('工单 CSV 已导出')
    }
  }
})

/** 现场照片压缩为最长边 1280 的 JPEG，减少离线队列占用 */
export function compressPhoto(file) {
  return new Promise((resolve, reject) => {
    createImageBitmap(file).then(image => {
      const scale = Math.min(1, 1280 / Math.max(image.width, image.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.max(1, Math.round(image.width * scale))
      canvas.height = Math.max(1, Math.round(image.height * scale))
      canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height)
      image.close()
      resolve(canvas.toDataURL('image/jpeg', 0.78))
    }).catch(reject)
  })
}

async function photoDigest(value) {
  const bytes = new TextEncoder().encode(value)
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(hash).slice(0, 12), x => x.toString(16).padStart(2, '0')).join('')
}

export default useStationStore
