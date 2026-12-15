/**
 * 降本增效驾驶舱：六方阵演示站的可编辑预算假设，未经企业验证。
 * 纯计算模块，不依赖 Vue。
 */

export const VALUE_PARAMS = [
  ['人工 人时', 24], ['协同 人时', 8], ['时薪 元', 50], ['人工里程 km', 100], ['协同里程 km', 40], ['车辆 元/km', 2],
  ['架次', 4], ['每架次 元', 30], ['飞行分钟', 80], ['每分钟 元', 1], ['年轮数', 24], ['新增年运维 元', 6000], ['新增投资 元', 60000]
]

const STEP_KEYS = ['年轮数', '架次', '收益周期 天']

export function valueMax(name) {
  return name.includes('%') ? 100 : 1e8
}

export function valueStep(name) {
  return STEP_KEYS.includes(name) ? 1 : 'any'
}

/**
 * 同覆盖、同检出水平假设下的投入对比。
 * @param params [[名称, 数值], ...]，顺序与 VALUE_PARAMS 一致
 */
export function computeValue(params) {
  const p = params.map(x => x[1])
  const [manual, auto, rate, km, drive, unit, trips, fee, minutes, minute, rounds, fixed, buy] = p
  const base = manual * rate + km * unit
  const cost = auto * rate + drive * unit + trips * fee + minutes * minute
  const annual = (base - cost) * rounds - fixed
  const rows = [['保守 +20%', 1.2], ['基准', 1], ['乐观 −20%', 0.8]].map(([label, f]) => {
    const saving = (base - cost * f) * rounds - fixed
    return { label, cost: cost * f, saving, payback: saving > 0 && buy ? buy / saving : null }
  })
  return {
    base,
    cost,
    annual,
    // 年净节省非正或无投资时不列回收期
    payback: annual > 0 && buy ? buy / annual : null,
    rows
  }
}
