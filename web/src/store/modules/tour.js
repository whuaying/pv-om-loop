import router from '@/router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { errorMessage } from '@/utils/request'
import useStationStore from './station'

/**
 * 自动闭环巡演：按演示脚本依次重置 → 注入 → 复核 → 诊断 → 工单 → 复飞 → 关闭 → 报告。
 * 只驱动前端操作并切换页面，可暂停、跳过等待、终止。
 */
const useTourStore = defineStore('tour', {
  state: () => ({
    runId: 0,
    running: false,
    paused: false,
    skip: false,
    step: ''
  }),
  actions: {
    async sleep(ms, runId = this.runId) {
      while (ms > 0 || this.paused) {
        if (runId !== this.runId) throw Error('AUTO_STOPPED')
        const paused = this.paused
        if (!paused && this.skip) {
          this.skip = false
          return
        }
        await new Promise(resolve => setTimeout(resolve, 80))
        if (!paused && !this.paused) ms -= 80
      }
      if (runId !== this.runId) throw Error('AUTO_STOPPED')
    },
    async waitFor(fn, timeout = 30000, interval = 700, runId = this.runId) {
      const station = useStationStore()
      for (let elapsed = 0; elapsed < timeout; elapsed += interval) {
        await this.sleep(1, runId)
        await station.refresh(true)
        await this.sleep(1, runId)
        if (fn(station.data)) return
        await this.sleep(interval, runId)
      }
      throw Error('等待演示状态超时')
    },
    async start() {
      if (this.running) return
      try {
        await ElMessageBox.confirm('自动巡演会重置共享演示数据，系统仅保留最近一次重置前快照。继续？', '启动自动闭环演示', {
          confirmButtonText: '开始巡演',
          cancelButtonText: '取消',
          type: 'warning'
        })
      } catch {
        return
      }
      if (this.running) return
      const station = useStationStore()
      const runId = ++this.runId
      this.running = true
      this.paused = false
      this.skip = false
      try {
        this.step = '重置演示数据'
        ElMessage.info('自动巡演开始：重置数据')
        await station.api('/api/sim/reset')
        await this.sleep(1, runId)
        station.orderFilter = ''
        station.selectedWO = null
        station.selectedDefect = null
        station.zone = station.targetArray
        router.push('/inspection/monitor')
        await this.sleep(800, runId)

        this.step = '注入组串电流异常'
        ElMessage.info('注入组串电流异常')
        await station.api('/api/sim/trigger', { scenario: 'fuse' })
        await this.waitFor(s => s.alarms.some(a => a.status === '活动'), 8000, 700, runId)
        await this.sleep(1200, runId)

        router.push('/inspection/missions')
        this.step = '无人机复核与 AI 诊断'
        ElMessage.info('无人机自动起飞复核')
        const task = await station.api('/api/missions', { type: 'inspect', target: station.targetArray })
        await this.waitFor(s => s.defects.some(d => d.alarmId === task.alarmId), 45000, 700, runId)
        await this.sleep(1200, runId)

        router.push('/diagnosis/ai')
        const defect = station.defects.find(d => d.alarmId === task.alarmId)
        station.selectedDefect = defect.id
        await this.sleep(1800, runId)
        const wo = await station.api(`/api/defects/${defect.id}/confirm`)
        if (runId !== this.runId) return
        station.selectedWO = wo.id
        router.push('/diagnosis/orders')
        await this.sleep(1200, runId)

        this.step = '工单派发与移动处置'
        const actions = ['dispatch', 'accept', 'arrive', 'process', 'complete']
        for (const action of actions) {
          await this.sleep(1100, runId)
          if (!station.workOrder(wo.id)) break
          await station.api(`/api/work-orders/${wo.id}/transition`, {
            action,
            note: action === 'complete' ? '更换熔断器并复测正常。' : ''
          })
          if (runId !== this.runId) return
          if (action === 'complete') router.push('/inspection/missions')
        }

        this.step = '复飞验证与关闭'
        ElMessage.info('正在复飞验证...')
        await this.waitFor(s => {
          const w = s.workOrders.find(x => x.id === wo.id)
          return w && w.verifyPassed
        }, 45000, 700, runId)
        await this.sleep(1000, runId)
        router.push('/diagnosis/orders')
        await this.sleep(1200, runId)
        await station.api(`/api/work-orders/${wo.id}/transition`, { action: 'close' })
        if (runId !== this.runId) return
        router.push('/system/integrations')
        await this.sleep(2400, runId)
        router.push('/analysis/report')
        ElMessage.success('模拟工单已关闭，实际送达状态请查看系统集成')
      } catch (e) {
        if (e.message !== 'AUTO_STOPPED') {
          ElMessage.error('自动巡演中断：' + errorMessage(e) + '，可手动继续操作')
        }
      } finally {
        if (runId === this.runId) {
          this.running = false
          this.paused = false
          this.skip = false
          this.step = ''
        }
      }
    },
    togglePause() {
      if (!this.running) return
      this.paused = !this.paused
      ElMessage.info(this.paused ? '前端巡演已暂停，后台任务继续' : '自动巡演继续')
    },
    requestSkip() {
      if (!this.running) return
      this.skip = true
    },
    stop(silent = false) {
      if (!this.running) return
      this.runId++
      this.running = false
      this.paused = false
      this.skip = false
      this.step = ''
      if (!silent) ElMessage.info('自动巡演已终止，可手动继续操作')
    }
  }
})

export default useTourStore
