/**
 * 调度测算：确定性容量测算。规划假设与站点遥测相互独立。
 * 纯计算模块，不依赖 Vue。
 */

// 键: [标签, 默认值, 最小值, 最大值]
export const LAB_FIELDS = {
  mw: ['装机 MW', null, 1, 5000],
  n: ['方阵数', 60, 1, 5000],
  people: ['班组人数', 4, 1, 80],
  rate: ['人工 元/时', 65, 1, 500],
  docks: ['机巢数量', 2, 1, 20],
  battery: ['续航 分钟', 42, 10, 120],
  window: ['日可飞小时', 6, 0, 12],
  risk: ['异常占比 %', 15, 0, 100],
  buy: ['单机巢含机 元', 90000, 0, 2000000],
  life: ['折旧年限', 5, 1, 30],
  maint: ['单巢年维护 元', 6000, 0, 500000],
  rounds: ['年计划轮数', 36, 1, 365],
  minute: ['飞行 元/分钟', 1, 0, 100],
  trip: ['每公里 元', 4, 0, 100],
  flight: ['每架次 元', 25, 0, 500],
  soft: ['软基区域 %', 25, 0, 100],
  offline: ['停用机巢数', 0, 0, 20]
}

export const LAB_GROUPS = [
  ['场站与人员', ['mw', 'n', 'people', 'rate']],
  ['飞行与地形', ['docks', 'offline', 'battery', 'window', 'risk', 'soft']],
  ['成本与折旧', ['buy', 'life', 'maint', 'rounds', 'minute', 'trip', 'flight']]
]

export const LAB_ROADS = ['主路通行', '主路阻断 · 北侧绕行', '全部阻断']

/** 未填写的参数取默认值；装机默认取站点容量 */
export function labParams(values, capacityMw) {
  return Object.fromEntries(
    Object.entries(LAB_FIELDS).map(([k, f]) => [k, values[k] ?? (k === 'mw' ? capacityMw : f[1])])
  )
}

/** 场内导航路线：随道路通行状态变化，同步至 GIS 与移动端 */
export function labRoute(road, dust = false) {
  const meters = (dust ? 1860 : 1260) + [0, 920, 0][road]
  return road === 2
    ? { distanceM: null, etaMin: null, route: '道路中断 · 等待人工确认' }
    : {
        distanceM: meters,
        etaMin: Math.ceil(meters / 70),
        route: '运维营地 → ' + (road ? '北侧硬化绕行道' : '砂石主路') + ' → ' + (dust ? 'A05/A06 清洁通道' : 'A03 检修通道')
      }
}

/**
 * 三种方案（全人工 / 无人机普查 / 普查 + 定点复核）的单轮成本与排程。
 * @param p 参数 @param road 道路状态 0/1/2 @param scenario { fuse, dust }
 */
export function calculateLab(p, road, scenario = {}) {
  const unit = p.mw / p.n
  const count = Math.max(0, p.docks - p.offline)
  const areas = Array.from({ length: p.n }, (_, i) => ({
    id: i + 1,
    soft: i < Math.round(p.n * p.soft / 100),
    risk: (i * 37 % 101) + (((i % 6 === 2 && scenario.fuse) || (i % 6 >= 4 && scenario.dust)) ? 120 : 0)
  })).sort((a, b) => b.risk - a.risk)

  return ['全人工', '无人机普查', '普查 + 定点复核'].map((name, mode) => {
    const loads = Array(count).fill(0), tasks = [], missed = []
    let hours = 0, km = 0, sorties = 0, done = 0
    for (const [index, a] of areas.entries()) {
      const abnormal = index < Math.ceil(p.n * p.risk / 100)
      const visit = !mode || abnormal
      const travel = (a.soft ? 3.8 : 2.4) + (road === 1 ? 1.84 : 0)
      if (visit && road === 2) {
        missed.push([a.id, '道路中断'])
        continue
      }
      let dock = '地面班组', minutes = 0
      if (mode) {
        minutes = Math.ceil(6 + unit * (mode === 1 || abnormal ? 6 : 3) + (a.soft ? 3 : 0))
        if (!count || minutes > p.battery * 0.8 || minutes > p.window * 60) {
          missed.push([a.id, !count ? '机巢停用' : minutes > p.battery * 0.8 ? '续航不足' : '窗口不足'])
          continue
        }
        const j = loads.indexOf(Math.min(...loads)), slot = p.window * 60
        if (loads[j] % slot + minutes > slot) loads[j] = Math.ceil(loads[j] / slot) * slot
        dock = '机巢 ' + (j + 1) + ' · 第' + (Math.floor(loads[j] / slot) + 1) + '天'
        loads[j] += minutes + 12
        sorties++
      }
      if (visit) {
        km += travel
        hours += travel / 15 + (a.soft ? 0.6 : 0) + (mode ? 0.75 : unit * 2)
      }
      done++
      tasks.push({ id: a.id, abnormal, minutes, dock, terrain: a.soft ? '硬化路口转步行' : '常规通道' })
    }
    const capital = mode ? p.docks * p.buy : 0
    const fixed = mode ? (capital / p.life + p.maint * p.docks) / p.rounds : 0
    hours += sorties * 0.12
    const flightMinutes = tasks.reduce((sum, t) => sum + t.minutes, 0)
    const variable = hours * p.rate + km * p.trip + sorties * p.flight + flightMinutes * p.minute
    const days = Math.max(Math.ceil(hours / (8 * p.people)), Math.ceil(Math.max(0, ...loads.map(t => t - 12)) / Math.max(1, p.window * 60)))
    return { name, capital, flightMinutes, variable, cost: variable + fixed, days, hours, sorties, done, tasks, missed, unit }
  })
}

/** 汇总指标：最低完整轮成本、混合方案节省比例、静态回收期 */
export function summarizeLab(rows, p) {
  const [base, , plan] = rows
  const yearly = (base.variable - plan.variable) * p.rounds - p.maint * p.docks
  const comparable = !base.missed.length && !plan.missed.length
  const best = rows.filter(x => !x.missed.length).sort((a, b) => a.cost - b.cost)[0]
  const capacityDays = Math.max(plan.days, base.days) * p.rounds
  const payback = comparable && yearly > 0 && capacityDays <= 365 ? plan.capital / yearly : null
  const paybackNote = capacityDays > 365 ? '轮数超出年容量' : yearly > 0 ? '按计划轮数估算' : '年现金节省未转正'
  return { best, yearly, comparable, payback, paybackNote, saving: comparable ? (1 - plan.cost / base.cost) * 100 : null }
}
