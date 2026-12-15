import { get, post } from '@/utils/request'

/** V4 协同排程：场地上下文、模块状态与回放预报 */
export function getContext() {
  return get('/api/v1/context')
}

/** body: { available: ['U01','U02'], siteRevision, assetRevision } */
export function previewPlan(payload) {
  return post('/api/v1/plans/preview', payload)
}

/** body: { previewId, inputRevision, idempotencyKey }；输入变化时服务端返回 409 */
export function commitPlan(payload) {
  return post('/api/v1/plans/commit', payload)
}

export function getPlan(planId) {
  return get(`/api/v1/plans/${encodeURIComponent(planId)}`)
}
