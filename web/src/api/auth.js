import { get, post } from '@/utils/request'

/** 当前登录状态。未登录时服务端返回 user=null 与 loginRequired，不返回 401 */
export function getInfo() {
  return get('/api/auth/info')
}

export function getCodeImg() {
  return get('/api/auth/captcha', undefined, { auth: false })
}

export function login(data) {
  return post('/api/auth/login', data, { auth: false })
}

export function logout() {
  return post('/api/auth/logout')
}

export function updatePwd(oldPassword, newPassword) {
  return post('/api/auth/password', { oldPassword, newPassword })
}
