/**
 * 三维场景纯计算：航线插值与无人机状态。
 *
 * pose() 与 teamkit/scene/player.mjs 保持同一口径（xyz = [E, U, −N]，glTF Y-up）。
 * 因 web 构建无法跨包引用 teamkit（vue 依赖边界），此处按合同复制实现，
 * 由 web/test/scene.test.mjs 断言与 teamkit/check-ui.mjs 相同的返回约定。
 * 纯函数模块，不依赖 Vue，可在 Node 中直接测试。
 */

/** 航线插值：elapsedSec 为计划绝对时刻，tSec 为相对本架次 */
export function pose(route, elapsedSec) {
  const t = Math.max(0, Math.min(elapsedSec, route.endSec) - route.startSec)
  const i = route.points.findIndex(p => p.tSec >= t)
  const b = route.points[i >= 0 ? i : route.points.length - 1]
  const a = route.points[Math.max(0, i - 1)]
  const k = i <= 0 ? 0 : (t - a.tSec) / ((b.tSec - a.tSec) || 1)
  const enu = a.enu.map((v, j) => v + k * (b.enu[j] - v))
  return { enu, xyz: [enu[0], enu[2], -enu[1]] }
}

/**
 * 全部无人机在 elapsedSec 的状态：
 * [{ jobId, droneId, arrayId, active, enu, xyz }]；未起飞/已返航的机在起点待命。
 */
export function droneStates(routes, elapsedSec) {
  return (routes || []).map(r => {
    const active = elapsedSec >= r.startSec && elapsedSec < r.endSec
    const at = active ? pose(r, elapsedSec) : pose(r, r.startSec)
    return { jobId: r.jobId, droneId: r.droneId, arrayId: r.arrayId, active, ...at }
  })
}

/** 计划总时长（秒） */
export function makespan(routes) {
  return Math.max(0, ...(routes || []).map(r => r.endSec || 0))
}
