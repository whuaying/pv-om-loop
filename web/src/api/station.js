import { post, request } from '@/utils/request'

/* ---------- 模拟场景与巡演 ---------- */
export function triggerScenario(scenario) {
  return post('/api/sim/trigger', { scenario })
}

export function resetDemo() {
  return post('/api/sim/reset')
}

/* ---------- 任务、缺陷与工单 ---------- */
export function createMission(payload) {
  return post('/api/missions', payload)
}

export function confirmDefect(id) {
  return post(`/api/defects/${encodeURIComponent(id)}/confirm`)
}

export function transitionWorkOrder(id, body) {
  return post(`/api/work-orders/${encodeURIComponent(id)}/transition`, body)
}

/* ---------- 系统集成 ---------- */
export function syncConnector(id) {
  return post(`/api/integrations/${encodeURIComponent(id)}/sync`)
}

export function syncAllConnectors() {
  return post('/api/integrations/sync-all')
}

export function setConnectorOutage(id, enabled) {
  return post(`/api/integrations/${encodeURIComponent(id)}/failure`, { enabled })
}

export function retryOutbox(id) {
  return post(`/api/integrations/outbox/${encodeURIComponent(id)}/retry`)
}

/* ---------- GIS ---------- */
export function uploadGeoJson(payload) {
  return post('/api/gis/geojson', payload)
}

/* ---------- 移动端照片与遥测回放 ---------- */
export function uploadPhoto(payload) {
  return post('/api/photo', payload)
}

export function getPhoto(id) {
  return request(`/api/photo/${encodeURIComponent(id)}`, { method: 'GET' })
}

export function replayTelemetry(payload) {
  return post('/api/replay', payload)
}

export function getFeed() {
  return request('/api/feed', { method: 'GET' })
}
