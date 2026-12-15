import { get, post } from '@/utils/request'

/* ---------- 用户 ---------- */
export function listUsers(query) {
  return get('/api/system/users', query)
}

/** action: create | update | delete | resetPassword | changeStatus */
export function saveUser(action, payload) {
  return post('/api/system/users', { action, ...payload })
}

/* ---------- 角色与权限矩阵 ---------- */
export function listRoles() {
  return get('/api/system/roles')
}

/* ---------- 操作日志 ---------- */
export function listLogs(query) {
  return get('/api/system/logs', query)
}

export function clearLogs() {
  return post('/api/system/logs/clear')
}

/* ---------- 通知公告 ---------- */
export function listNotices() {
  return get('/api/system/notices')
}

/** action: create | update | delete */
export function saveNotice(action, payload) {
  return post('/api/system/notices', { action, ...payload })
}

/* ---------- 参数设置 ---------- */
export function listConfigs() {
  return get('/api/system/configs')
}

export function saveConfigs(items) {
  return post('/api/system/configs', { items })
}
