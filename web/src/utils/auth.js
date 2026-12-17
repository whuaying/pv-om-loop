import Cookies from 'js-cookie'

const TokenKey = 'PVOM-Token'
// 独立演示实例的令牌只在当前标签页有效，不与同一主机其他端口共享 Cookie。
const marker = typeof document === 'undefined' ? null : document.querySelector('meta[name="pv-role-demo"]')
export const roleDemo = marker && location.hostname === '127.0.0.1' ? JSON.parse(marker.content) : null
const demoKey = roleDemo && 'pv-role-session:' + roleDemo.run

export function getToken() {
  if (roleDemo) return sessionStorage.getItem(demoKey)
  return Cookies.get(TokenKey)
}

export function setToken(token) {
  if (roleDemo) return sessionStorage.setItem(demoKey, token)
  return Cookies.set(TokenKey, token)
}

export function removeToken() {
  if (roleDemo) return sessionStorage.removeItem(demoKey)
  return Cookies.remove(TokenKey)
}
