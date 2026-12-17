/** 数值与文本格式化（沿用旧版前端的展示约定） */

export function fmt(n, digits = 1) {
  return Number(n || 0).toLocaleString('zh-CN', { maximumFractionDigits: digits, minimumFractionDigits: digits })
}

/** 最多保留 N 位小数，整数不带小数点 */
export function num(n, digits = 2) {
  return n == null || !Number.isFinite(n) ? '—' : n.toLocaleString('zh-CN', { maximumFractionDigits: digits })
}

/** UTC ISO 时间统一转为北京时间（UTC+8）YYYY-MM-DD HH:mm，避免各页显示原始 UTC 串 */
export function fmtBjTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const bj = new Date(d.getTime() + 8 * 3600 * 1000)
  const p = (n) => String(n).padStart(2, '0')
  return `${bj.getUTCFullYear()}-${p(bj.getUTCMonth() + 1)}-${p(bj.getUTCDate())} ${p(bj.getUTCHours())}:${p(bj.getUTCMinutes())}`
}

export function median(values) {
  const a = values.slice().sort((x, y) => x - y)
  const mid = Math.floor(a.length / 2)
  return a.length % 2 ? a[mid] : (a[mid - 1] + a[mid]) / 2
}

/** 变异系数（%）：样本标准差 / 均值 */
export function cv(strings) {
  if (!strings.length) return 0
  const avg = strings.reduce((s, x) => s + x.current, 0) / strings.length
  const variance = strings.reduce((s, x) => s + Math.pow(x.current - avg, 2), 0) / Math.max(1, strings.length - 1)
  return avg ? Math.sqrt(variance) / avg * 100 : 0
}

/** 从任务目标里取方阵编号，如 "A05-A06" 取 A05；取不到时退回台账目标方阵 */
export function arrayCode(target, fallback) {
  const m = String(target || '').match(/A\d{2}/)
  return m ? m[0] : fallback
}

export function findId(items, id) {
  return (items || []).find(x => x.id === id)
}

export const EVENT_TYPES = { alarm: '告警', order: '工单', mission: '任务', defect: '缺陷', system: '系统', integration: '集成' }

export function eventTypeName(type) {
  return EVENT_TYPES[type] || '系统'
}
