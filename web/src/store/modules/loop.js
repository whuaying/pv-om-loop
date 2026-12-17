// 闭环实操引导：把「光伏电站值班长的五分钟应急处置」做成一键演练，
// 支持自动演示 / 暂停 / 继续 / 手动实操，并与 007 大场景实时联动。
import { defineStore } from 'pinia'
import { ElMessage } from 'element-plus'
import router from '@/router'
import useStationStore from './station'
import useTourStore from './tour'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const storeKey = (run) => 'pvom-loop:' + run
class LoopAbort extends Error {}

function readSaved(run) {
  try {
    const raw = localStorage.getItem(storeKey(run))
    const data = raw ? JSON.parse(raw) : null
    return data && typeof data === 'object' ? data : null
  } catch {
    return null
  }
}

const FLOW = ['待派发', '待接单', '已接单', '已到达', '处理中', '待复核', '已关闭']
const ACTIONS = ['dispatch', 'accept', 'arrive', 'process', 'complete', 'close']
const NOTES = ['模拟派单，确认班组与位置', '移动端接单', '到场核对设备编码', '登记模拟处置', '模拟处置完成，申请复飞', '复飞验证通过，审核关闭']

const STEPS = [
  {
    title: '午班交接  ·  两类告警',
    hint: '先看 A03 断路与 A05、A06 积灰，早班已闭一单。',
    label: '查作业窗口',
    run: (l) => l.go('/inspection/weather')
  },
  {
    title: '先判断能否出勤',
    hint: '辐照、风速与未来 5 天风险决定作业窗口。',
    label: '看历史基线',
    run: async (l) => {
      const node = await l.until(() => document.querySelector('.wx-power'), '请返回气象页并检查基线快照', 12000)
      node.scrollIntoView({ block: 'center' })
    }
  },
  {
    title: '辐照曲线  ·  历史参照',
    hint: 'NASA POWER 月均值用于对照，本场天气为模拟回放。',
    label: '双机预演',
    run: (l) => l.preview()
  },
  {
    title: '先算后飞  ·  核对三处目标',
    hint: '比较策略与约束。派发后将在途中模拟大风。',
    label: '确认派发',
    run: (l) => l.dispatch()
  },
  {
    title: 'GIS 场区  ·  三处任务已派发',
    hint: '在 007 大场景中实时查看双机起飞、航线和目标分区。',
    label: '进入 007 大场景',
    run: (l) => l.open007()
  },
  {
    title: '007 大场景  ·  无人机实时位置',
    hint: '位置、航线、任务进度与主站同源；大风触发后自动暂缓。',
    label: '查看暂缓',
    run: (l) => l.waitHoldOn007()
  },
  {
    title: '三维现场  ·  大风暂缓',
    hint: '任务号不变，保留航段进度。解除模拟大风后续飞。',
    label: '恢复飞行',
    run: async (l) => {
      await l.api('/api/sim/weather', { action: 'clear' })
      await l.until(() => l.missions().length && !l.missions().some((m) => m.weatherHold), '气象条件尚未恢复', 15000)
    }
  },
  {
    title: '原航线续飞  ·  等待巡检回传',
    hint: '可停留观察双机。下步自动等待三项任务完成。',
    label: '核对诊断',
    run: async (l) => {
      await l.waiting(() => l.missions(), '请检查任务与天气')
      const ms = l.missions()
      if (!ms.every((m) => m.replaySample?.rows?.length === 12)) throw new Error('组串采样未收齐，请稍后重试')
      if (!l.fault()) throw new Error('未匹配到本批 A03 缺陷')
      l.defect = l.fault().id
      l.st.selectDefect(l.defect)
      await l.go('/diagnosis/ai')
    }
  },
  {
    title: 'A03  ·  人工复核诊断',
    hint: '三处回传 36 路模拟遥测，结合热像和 I-V 曲线人工复核。',
    label: '确认建单',
    run: async (l) => {
      const wo = await l.api('/api/defects/' + l.defect + '/confirm', {})
      l.woId = wo.id
      l.st.orderFilter = ''
      l.st.selectWO(l.woId)
      await l.go('/diagnosis/orders')
    }
  },
  {
    title: '电气工单  ·  核对位置与来源',
    hint: '告警、缺陷与工单已关联，派发给电气班组。',
    label: '转移动端',
    run: async (l) => {
      await l.move(l.wo(), 1)
      l.st.selectWO(l.woId)
      await l.go('/diagnosis/mobile')
    }
  },
  {
    title: '移动处置  ·  班组到场',
    hint: '按接单、到达、处理顺序流转，附模拟凭条。',
    label: '接单并处理',
    run: async (l) => {
      const w = await l.move(l.wo(), 4)
      await l.capture(w)
    }
  },
  {
    title: '移动处置  ·  提交回执',
    hint: '可查看模拟凭条。提交后由系统生成复飞任务。',
    label: '申请复飞',
    run: async (l) => {
      await l.move(l.wo(), 5)
      await l.go('/inspection/missions')
    }
  },
  {
    title: '电气复核  ·  核验后关单',
    hint: '等待复飞结果，未通过不会关闭。',
    label: '核验并关闭',
    run: (l) => l.verify(() => [l.wo()])
  },
  {
    title: '断路已闭环  ·  剩余积灰',
    hint: '核对处置轨迹，再看两区积灰是否值得清洗。',
    label: '计算清洗收益',
    run: (l) => l.go('/analysis/cleaning')
  },
  {
    title: '清洗决策  ·  比较不洗、分区与全洗',
    hint: '低温场景用机器人干洗。对照五日预测、电价与成本。',
    label: '审核分区',
    run: (l) => l.washOrders()
  },
  {
    title: '分区派工  ·  A05 与 A06',
    hint: '逐区模拟班组操作，每区 2 人时、0 m³、650 元。',
    label: '执行并复飞',
    run: (l) => l.wash()
  },
  {
    title: '分区复核  ·  两单分别验收',
    hint: '核对两条复飞任务。只有全部通过才能收口。',
    label: '核验并关闭',
    run: (l) => l.verify(() => l.zones())
  },
  {
    title: '作业结束  ·  收益待核验',
    hint: '载入五日模拟对照样本，非现场实测。按增量 × 电价 − 投入复算。',
    label: '载入五日对照',
    run: (l) => l.settle()
  },
  {
    title: '五日复盘  ·  保留负收益',
    hint: (l) => '两区模拟合计 ' + l.result() + ' 元。A06 亏损，下轮应复查清洗阈值。',
    label: '查看人机成本',
    run: async (l) => {
      l.st.comparisonPlan = l.plan
      await l.go('/analysis/value')
      await l.click('用本批次人工与无人机全检工作量填入预算')
    }
  },
  {
    title: '全站预算  ·  人工与无人机',
    hint: '按六区全检口径比较三种策略。本次实际演练巡查三区。',
    label: '查接口记录',
    run: (l) => l.go('/system/integrations')
  },
  {
    title: '联动留痕  ·  模拟接口',
    hint: '核对工单回写、通知与消息状态。本场没有向外部生产系统发单。',
    label: '回到总览',
    run: async (l) => {
      if (l.st.activeAlarms.length || l.st.openOrders.length || l.st.kpi.activeMissions) {
        throw new Error('尚有活动告警、工单或任务，请先检查')
      }
      await l.go('/index')
      await l.click('最近动态')
    }
  },
  {
    title: '本场结束  ·  两起告警，三单复核',
    hint: (l) => l.st.activeAlarms.length + ' 活动告警  /  ' + l.st.openOrders.length + ' 未关单  /  五日清洗模拟净收益 ' + l.result() + ' 元',
    label: '导出本场记录',
    run: (l) => l.exportRun()
  }
]

export default defineStore('loop', {
  state: () => ({
    booted: false,
    active: false,
    run: '',
    stepIndex: 0,
    mode: 'manual',
    paused: false,
    busy: false,
    folded: false,
    completed: false,
    autoRunning: false,
    dwell: Number(localStorage.getItem('pvom-loop-dwell')) || 3000,
    abortGen: 0,
    note: '',
    error: '',
    statusText: '',
    autoToken: 0,
    alarm: {},
    prior: '',
    initial: null,
    steps: [],
    plan: null,
    previewPlan: null,
    defect: '',
    woId: '',
    hold: null
  }),
  getters: {
    st: () => useStationStore(),
    total: () => STEPS.length,
    currentStep: (s) => STEPS[Math.min(s.stepIndex, STEPS.length - 1)],
    currentTitle() {
      return this.currentStep.title
    },
    currentLabel() {
      return this.currentStep.label
    },
    currentHint() {
      const h = this.currentStep.hint
      return typeof h === 'function' ? h(this) : h
    },
    noteText() {
      return this.statusText || this.error || this.note || this.currentHint
    },
    progressPct: (s) => Math.round((100 * (s.completed ? STEPS.length : s.stepIndex + 1)) / STEPS.length)
  },
  actions: {
    /* ---------- 基础工具 ---------- */
    ensureStation() {
      return useStationStore()
    },
    async api(path, body) {
      return useStationStore().api(path, body)
    },
    async go(path) {
      await router.push(path)
      await sleep(460)
      document.querySelector('.app-main')?.scrollTo(0, 0)
      window.scrollTo(0, 0)
      await this.gate()
    },
    async gate() {
      const gen = this.abortGen
      while (this.active && this.mode === 'auto' && this.paused) {
        if (gen !== this.abortGen) throw new LoopAbort('aborted')
        await sleep(120)
      }
      if (gen !== this.abortGen) throw new LoopAbort('aborted')
      if (!this.active) throw new LoopAbort('aborted')
    },
    async until(get, message, timeout = 18000, onTick) {
      const gen = this.abortGen
      const end = Date.now() + timeout
      do {
        if (gen !== this.abortGen) throw new LoopAbort('aborted')
        await this.gate()
        let result = null
        try {
          result = get()
        } catch {
          result = null
        }
        if (result) return result
        if (onTick) onTick()
        await sleep(200)
      } while (Date.now() < end)
      throw new Error(message)
    },
    async click(label) {
      const button = await this.until(
        () => [...document.querySelectorAll('.app-main button')].find((b) => b.innerText.trim() === label && b.offsetWidth && !b.disabled),
        '未找到可用的“' + label + '”，请核对页面数据。',
        12000
      )
      button.scrollIntoView({ block: 'center' })
      button.click()
    },

    /* ---------- 业务快捷方法 ---------- */
    missions() {
      const planId = this.plan?.planId
      return this.st.missions.filter((m) => m.planId === planId && m.planId)
    },
    zones() {
      const dust = this.alarm?.dust
      return this.st.workOrders.filter((w) => w.zone && w.alarmId === dust).sort((a, b) => a.zone.localeCompare(b.zone))
    },
    wo() {
      return this.st.workOrder(this.woId)
    },
    fault() {
      const fuse = this.alarm?.fuse
      const ms = this.missions()
      return this.st.defects.find((d) => d.alarmId === fuse && ms.some((m) => m.id === d.sourceMissionId))
    },
    result() {
      return this.zones().reduce((a, w) => a + (w.settlement?.net || 0), 0)
    },
    async move(w, to) {
      if (!w || !Object.values(this.alarm).includes(w.alarmId)) throw new Error('请核对本场工单')
      let i = FLOW.indexOf(w.status)
      if (i < 0) throw new Error('工单状态异常，请检查')
      while (i < to) {
        if (i === 5 && !w.verifyPassed) throw new Error('复飞未通过，不能关单')
        const action = ACTIONS[i]
        const note = i === 4
          ? (w.zone ? w.zone + ' 模拟机器人干洗完成，申请复核' : '模拟更换熔断器并复测连接器，申请复核')
          : NOTES[i]
        const body = { action, note, requestId: this.run + '-' + w.id + '-' + action }
        if (w.zone && !i) body.assignee = '清洗一班 / 模拟'
        w = await this.api('/api/work-orders/' + w.id + '/transition', body)
        if (w.status !== FLOW[++i]) throw new Error('服务端状态未同步')
        await sleep(300)
        await this.gate()
      }
      return w
    },
    async waiting(get, msg) {
      const list = () => get().filter((m) => m && m.status !== 'completed')
      await this.until(
        () => {
          const ms = list()
          this.statusText = ms.map((m) => m.target + ' ' + Math.floor(m.progress) + '%').join('  ·  ') || '正在核对复飞结果'
          return get().length && get().every((m) => m?.status === 'completed')
        },
        msg,
        90000
      )
      this.statusText = ''
    },
    async preview() {
      await this.go('/analysis/decision')
      this.st.comparisonPlan = null
      await this.click('预演排程')
      const p = await this.until(() => this.st.comparisonPlan?.previewId && this.st.comparisonPlan, '请检查排程输入或重新预演', 20000)
      if (p.pending?.length || p.routes?.length !== 3) throw new Error('存在待分配任务，请先检查可用机组')
      this.previewPlan = p
      document.querySelector('.app-main')?.scrollTo(0, 0)
    },
    async dispatch() {
      if (!this.plan) {
        const p = this.previewPlan
        try {
          this.plan = await this.api('/api/v1/plans/commit', {
            previewId: p.previewId,
            inputRevision: p.inputRevision,
            idempotencyKey: p.previewId
          })
        } catch (e) {
          if (/预演|过期|409/.test(e.message || '')) {
            await this.preview()
            this.persist()
            throw new Error('已重新计算排程，请核对后再次确认派发')
          }
          throw e
        }
        this.persist()
      }
      this.st.comparisonPlan = this.plan
      await this.go('/inspection/gis')
    },
    async open007() {
      await this.go('/inspection/gis?view=dual')
      await this.until(
        () => {
          const frame = document.querySelector('.gis-dual-frame')
          const chip = frame?.contentDocument?.getElementById('simChip')
          return chip && /闭环实时/.test(chip.textContent || '')
        },
        '007 大场景尚未接入闭环实时数据，请检查是否已进入演练并重试。',
        20000
      )
      await sleep(500)
    },
    async waitHoldOn007() {
      await this.until(
        () => this.missions().some((m) => m.weatherHold),
        '未检测到大风暂缓，请检查任务',
        30000,
        () => {
          this.statusText = this.missions().map((m) => m.target + ' ' + Math.floor(m.progress) + '%').join('  ·  ')
        }
      )
      this.hold = this.missions().map(({ id, progress, weatherHold }) => ({ id, progress, weatherHold }))
      await this.go('/inspection/scene')
    },
    async capture(w) {
      if (w.hasPhoto) return
      const c = document.createElement('canvas')
      c.width = 960
      c.height = 480
      const g = c.getContext('2d')
      g.fillStyle = '#102d39'
      g.fillRect(0, 0, c.width, c.height)
      const text = [
        '模拟处置凭条   /   非现场照片',
        w.code,
        w.location,
        w.zone ? '分区机器人干洗  ·  ' + w.zone + '  /  登记用水 0 m³' : '更换熔断器与复测连接器  /  ' + this.initial?.fault?.current + ' A（午班交接时）',
        '关联告警   ' + w.alarmId,
        '班组   ' + w.assignee + '    ·    等待复飞'
      ]
      text.forEach((t, i) => {
        g.fillStyle = i ? '#ffffff' : '#77eed2'
        g.font = (i === 0 ? 'bold 36' : '27') + 'px Microsoft YaHei'
        g.fillText(t, 48, 75 + 68 * i, 865)
      })
      await this.api('/api/photo', { id: w.id, photo: c.toDataURL('image/jpeg', 0.9) })
    },
    async washOrders() {
      if (!this.zones().length) {
        if (router.currentRoute.value.path !== '/analysis/cleaning') await this.go('/analysis/cleaning')
        await this.click('确认当日分区工单')
        this.note = '请在弹窗确认 A05、A06 范围和预算'
        await this.until(() => this.zones().length || document.querySelector('.el-message-box'), '请重试', 8000)
        if (!this.zones().length) {
          const box = await this.until(() => document.querySelector('.el-message-box'), '确认弹窗未出现', 8000)
          const ok = box.querySelector('.el-button--primary') || [...box.querySelectorAll('button')].find((b) => /确定|确认/.test(b.innerText))
          if (ok) ok.click()
          else throw new Error('请确认分区工单弹窗')
        }
        await this.until(() => this.zones().length, '已取消或未提交，检查范围后可重试', 30000)
      }
      this.note = ''
      if (!this.zones().every((w) => w.snapshot?.params?.method === 'robot_dry')) throw new Error('仅限本场机器人干洗样例')
      if (this.zones().map((w) => w.zone).join() !== 'A05,A06') throw new Error('本场对照仅适用 A05、A06 两区')
      await this.go('/diagnosis/orders')
      this.st.selectWO(this.zones()[0].id)
    },
    async wash() {
      for (let w of this.zones()) {
        this.statusText = w.zone + ' · 班组处置与用水登记'
        w = await this.move(w, 4)
        if (!w.actual) await this.api('/api/v1/cleaning/record', { id: w.id, mode: 'actual', cost: 650, personHours: 2, km: 6, water: 0 })
        await this.capture(w)
        await this.move(w, 5)
      }
      this.statusText = ''
      await this.go('/inspection/missions')
    },
    async verify(get) {
      const ws = get()
      if (!ws.length || !ws.every((w) => w.verifyId)) throw new Error('尚未生成复飞任务')
      await this.waiting(() => ws.map((w) => this.st.missions.find((m) => m.id === w.verifyId)), '复飞未结束，请检查天气与任务')
      if (!get().every((w) => w.verifyPassed)) throw new Error('复飞未通过，需返工')
      for (const w of get()) await this.move(w, 6)
      this.st.selectWO(ws[0].id)
      await this.go('/diagnosis/orders')
    },
    async settle() {
      for (const w of this.zones()) {
        if (!(w.estimate?.days === 5 && w.snapshot?.params?.price === 0.35 && w.actual?.cost === 650)) {
          throw new Error('预测参数已修改，不适用预设对照')
        }
        if (!w.settlement) {
          await this.api('/api/v1/cleaning/record', {
            id: w.id,
            mode: 'verify',
            observed: w.zone === 'A05' ? 44000 : 41500,
            baseline: 40000,
            price: 0.35,
            comparable: true,
            source: '模拟五日同期对照 · 非实测'
          })
        }
      }
      await this.st.refresh(true)
      if (!this.zones().every((w) => w.settlement)) throw new Error('核验数据尚未同步')
      this.st.inspectionCompare = { olderId: this.prior, newerId: this.defect }
      await this.go('/analysis/report')
    },
    exportRun() {
      const orders = [this.wo(), ...this.zones()]
      const data = {
        run: this.run,
        version: '6f038fc+闭环集成',
        scope: '闭环演练，模拟气象、班组回执和五日同期对照，非现场测量或财务结算',
        alarm: this.alarm,
        prior: this.prior,
        defectId: this.defect,
        woId: this.woId,
        planId: this.plan?.planId || '',
        hold: this.hold,
        initial: this.initial,
        // 导出动作本身记为最后一步，使记录与 22 步引导一一对应
        steps: [...this.steps, { action: STEPS[this.stepIndex].label, hostUTC: new Date().toISOString(), stationTime: this.st.station?.weather?.ts || '', path: router.currentRoute.value.path }],
        alarms: this.st.alarms.filter((a) => Object.values(this.alarm).includes(a.id)),
        defects: this.st.defects.filter((d) => Object.values(this.alarm).includes(d.alarmId)),
        missions: this.st.missions.filter((m) => this.missions().includes(m) || orders.some((w) => w && w.verifyId === m.id)),
        orders,
        ending: {
          kpi: this.st.kpi,
          fault: this.st.target,
          activeAlarms: this.st.activeAlarms.length,
          openOrders: this.st.openOrders.length,
          netSample: this.result()
        },
        simulatedMessages: this.st.integrationLogs
      }
      const link = document.createElement('a')
      link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
      link.download = '模拟闭环-' + this.run + '.json'
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 5000)
      this.completed = true
      this.persist()
    },

    /* ---------- 会话生命周期 ---------- */
    resetLocal() {
      const st = useStationStore()
      this.abortGen++
      this.stepIndex = 0
      this.plan = null
      this.previewPlan = null
      this.defect = ''
      this.woId = ''
      this.hold = null
      this.steps = []
      this.completed = false
      this.error = ''
      this.note = ''
      this.statusText = ''
      this.alarm = { ...(st.data?.scenarioEvents || {}) }
      this.prior = st.defects.find((d) => d.arrayId === 'A03')?.id || ''
      this.initial = {
        kpi: { ...(st.kpi || {}) },
        weather: JSON.parse(JSON.stringify(st.station?.weather || {})),
        fault: { ...(st.target || {}) }
      }
      for (const [k, arr] of Object.entries(st.station?.rehearsalTrail || {})) {
        if (Array.isArray(arr)) st.kpiTrail[k] = [...arr]
      }
    },
    persist() {
      if (!this.run) return
      try {
        localStorage.setItem(storeKey(this.run), JSON.stringify({
          pos: this.stepIndex,
          alarm: this.alarm,
          prior: this.prior,
          initial: this.initial,
          steps: this.steps,
          plan: this.plan,
          preview: this.previewPlan,
          defect: this.defect,
          wo: this.woId,
          hold: this.hold,
          completed: this.completed
        }))
      } catch {
        /* 存储已满时仅保留内存进度 */
      }
    },
    async attach() {
      if (this.booted) return
      this.booted = true
      window.__pvomLoop = this
      const st = useStationStore()
      try {
        const res = await fetch('/api/rehearsal', { cache: 'no-store' })
        const json = await res.json()
        const data = json?.data
        if (!data?.active) return
        await st.refresh(true)
        if (!st.loaded) return
        this.run = data.run
        this.active = true
        const saved = readSaved(this.run)
        if (saved) {
          this.stepIndex = Math.min(Number(saved.pos) || 0, STEPS.length - 1)
          this.alarm = saved.alarm || { ...(st.data?.scenarioEvents || {}) }
          this.prior = saved.prior || ''
          this.initial = saved.initial || this.initial
          this.steps = saved.steps || []
          this.plan = saved.plan || null
          this.previewPlan = saved.preview || null
          this.defect = saved.defect || ''
          this.woId = saved.wo || ''
          this.hold = saved.hold || null
          this.completed = !!saved.completed
          if (this.plan) st.comparisonPlan = this.plan
          for (const [k, arr] of Object.entries(st.station?.rehearsalTrail || {})) {
            if (Array.isArray(arr)) st.kpiTrail[k] = [...arr]
          }
          if (this.completed) this.stepIndex = STEPS.length - 1
          this.note = '已恢复上次演练进度；可继续手动操作或点击自动演示。'
        } else {
          this.resetLocal()
        }
        this.mode = 'manual'
        this.paused = false
        this.persist()
      } catch {
        /* 演练接口不可用时不影响主站其他功能 */
      }
    },
    async start(opts = {}) {
      const st = useStationStore()
      const tour = useTourStore()
      tour.stop?.(true)
      try {
        // 若后台已有演练会话（例如换标签页/强制重开），先确保拿到一场全新的独立演练库
        let running = false
        try {
          const cur = await fetch('/api/rehearsal', { cache: 'no-store' }).then((r) => r.json())
          running = !!cur?.data?.active
        } catch {
          running = false
        }
        const data = await st.api(running ? '/api/rehearsal/restart' : '/api/rehearsal/start', {})
        if (!data?.active) throw new Error('演练会话未启动')
        await st.refresh(true)
        this.run = data.run
        this.resetLocal()
        this.active = true
        this.mode = opts.auto ? 'auto' : 'manual'
        this.paused = false
        this.busy = false
        this.folded = false
        this.persist()
        await router.push('/index').catch(() => {})
        await sleep(300)
        this.note = opts.auto ? '自动演示进行中，可随时暂停、继续或切换手动实操。' : '点击右侧按钮逐步操作，或切换为自动演示。'
        if (opts.auto) this.runAuto()
        return true
      } catch (e) {
        ElMessage.error('启动闭环演练失败：' + (e?.message || '请检查本机服务'))
        return false
      }
    },
    async stop() {
      const st = useStationStore()
      this.abortGen++
      this.autoToken++
      const run = this.run
      this.active = false
      this.mode = 'manual'
      this.paused = false
      this.busy = false
      this.statusText = ''
      try {
        await st.api('/api/rehearsal/stop', {})
      } catch {
        /* 即使接口异常也退出前端引导 */
      }
      if (run) {
        try {
          localStorage.removeItem(storeKey(run))
        } catch {
          /* ignore */
        }
      }
      await st.refresh(true)
      await router.push('/index').catch(() => {})
      this.run = ''
      this.note = ''
      this.error = ''
      ElMessage.success('已退出闭环演练，恢复原有演示数据。')
    },
    async restart() {
      const st = useStationStore()
      this.abortGen++
      this.autoToken++
      this.active = false
      try {
        const data = await st.api('/api/rehearsal/restart', {})
        if (!data?.active) throw new Error('演练未重启')
        await st.refresh(true)
        this.run = data.run
        this.resetLocal()
        this.active = true
        this.mode = 'manual'
        this.paused = false
        this.busy = false
        this.persist()
        await router.push('/index').catch(() => {})
        await sleep(300)
        this.note = '已重新开始本场演练。'
      } catch (e) {
        ElMessage.error('重新演练失败：' + (e?.message || '请稍后重试'))
      }
    },

    /* ---------- 执行与自动演示 ---------- */
    async executeCurrent(isAuto = false) {
      if (!this.active || this.busy) return false
      if (this.completed) return true
      this.busy = true
      this.error = ''
      this.statusText = ''
      const gen = this.abortGen
      try {
        await this.st.refresh(true)
        if (this.st.offline) throw new Error('离线状态，请检查本机服务')
        await this.gate()
        await STEPS[this.stepIndex].run(this)
        if (gen !== this.abortGen || !this.active) return false
        if (this.stepIndex < STEPS.length - 1) {
          this.steps.push({
            action: STEPS[this.stepIndex].label,
            hostUTC: new Date().toISOString(),
            stationTime: this.st.station?.weather?.ts || '',
            path: router.currentRoute.value.path
          })
          this.stepIndex++
        } else {
          this.steps.push({
            action: STEPS[this.stepIndex].label,
            hostUTC: new Date().toISOString(),
            stationTime: this.st.station?.weather?.ts || '',
            path: router.currentRoute.value.path
          })
          this.completed = true
        }
        this.note = ''
        this.persist()
        return true
      } catch (e) {
        if (e instanceof LoopAbort || gen !== this.abortGen || !this.active) return false
        this.error = e?.message || '请核对当前业务状态'
        if (isAuto) this.paused = true
        return false
      } finally {
        if (gen === this.abortGen) this.busy = false
      }
    },
    async manualStep() {
      if (this.mode === 'auto' && !this.paused) return
      const ok = await this.executeCurrent(false)
      if (ok && this.completed) ElMessage.success('本场闭环演练已完成。')
    },
    async setAuto() {
      if (!this.active) {
        await this.start({ auto: true })
        return
      }
      this.mode = 'auto'
      this.paused = false
      this.error = ''
      this.note = '自动演示进行中，可随时暂停、继续或切换手动实操。'
      this.runAuto()
    },
    pause() {
      if (this.mode !== 'auto') return
      this.paused = true
      this.note = '已暂停。点击“继续”接着演示，或切换手动实操。'
    },
    resume() {
      if (this.mode !== 'auto') {
        this.setAuto()
        return
      }
      this.paused = false
      this.error = ''
      this.note = '自动演示进行中，可随时暂停、继续或切换手动实操。'
      this.runAuto()
    },
    toManual() {
      this.mode = 'manual'
      this.paused = false
      this.error = ''
      this.note = '手动实操：按右侧按钮逐步执行。'
    },
    async pausableSleep(ms) {
      const gen = this.abortGen
      let left = ms
      while (left > 0) {
        await this.gate()
        if (gen !== this.abortGen) return
        await sleep(100)
        if (!this.paused) left -= 100
      }
    },
    async runAuto() {
      if (this.mode !== 'auto' || !this.active) return
      if (this.autoRunning) return
      this.autoRunning = true
      const token = ++this.autoToken
      try {
        while (this.active && this.mode === 'auto' && token === this.autoToken) {
          if (this.paused) {
            await sleep(150)
            continue
          }
          if (this.busy) {
            await sleep(120)
            continue
          }
          if (this.completed) {
            this.paused = true
            this.note = '自动演示已完成。可导出记录或重新演练。'
            break
          }
          const ok = await this.executeCurrent(true)
          if (token !== this.autoToken || !this.active || this.mode !== 'auto') break
          if (!ok) break
          if (this.completed) {
            await sleep(300)
            this.note = '自动演示已完成。可导出记录或重新演练。'
            break
          }
          await this.pausableSleep(this.dwell)
        }
      } finally {
        this.autoRunning = false
      }
    }
  }
})
