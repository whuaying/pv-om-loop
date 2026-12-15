import { ElMessage } from 'element-plus'
import { getToken, removeToken } from '@/utils/auth'

// 服务端约定：成功返回 { code: 0, data }，失败返回非 0 code 与 message
export const isRelogin = { show: false }

const baseURL = import.meta.env.VITE_APP_BASE_API || ''

export class ApiError extends Error {
  constructor(message, code = 500, status = 200) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
  }
}

export function errorMessage(err) {
  // fetch 网络层异常在浏览器中只有英文提示，统一换成本地化文案
  return err instanceof TypeError ? '服务连接失败，请检查后端服务是否启动' : err?.message || '操作失败'
}

/**
 * 统一请求：默认 POST JSON，携带 Bearer 会话令牌。
 * 不自动弹错，由调用方决定提示方式；401 时清理登录态并跳转登录页。
 */
export async function request(url, { method = 'POST', body, headers = {}, signal, auth = true } = {}) {
  const token = getToken()
  const init = {
    method,
    cache: 'no-store',
    headers: {
      ...(body !== undefined || method !== 'GET' ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...headers
    },
    signal
  }
  if (method !== 'GET' && method !== 'HEAD') init.body = JSON.stringify(body ?? {})
  let res
  try {
    res = await fetch(baseURL + url, init)
  } catch (err) {
    if (err?.name === 'AbortError') throw err
    throw new ApiError('服务连接失败，请检查后端服务是否启动', 0, 0)
  }
  if (res.status === 401 && auth && token) {
    handleRelogin(url)
    throw new ApiError('登录状态已失效，请重新登录', 401, 401)
  }
  let json
  try {
    json = await res.json()
  } catch {
    throw new ApiError(res.status === 401 ? '未登录或账号密码错误' : `接口异常（HTTP ${res.status}）`, res.status, res.status)
  }
  const code = json.code ?? res.status
  if (code !== 0) {
    throw new ApiError(json.message || `操作失败（${code}）`, code, res.status)
  }
  return json
}

/** GET 查询：返回完整的 `{ code, data }`，调用方按需取 `.data` */
export function get(url, query, options) {
  if (query && Object.keys(query).length) {
    const search = new URLSearchParams()
    Object.entries(query).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') search.append(k, v)
    })
    url += (url.includes('?') ? '&' : '?') + search.toString()
  }
  return request(url, { method: 'GET', ...options })
}

/** 发送 POST 并直接返回 data，等价于旧前端的 App.api */
export async function post(url, body, options) {
  const json = await request(url, { method: 'POST', body, ...options })
  return json.data
}

/** 登录态失效：清除令牌并回到登录页（服务端对 /api/ 的 401 不再发起 Basic 质询，由前端接管） */
export function handleRelogin(url) {
  if (isRelogin.show) return
  isRelogin.show = true
  removeToken()
  ElMessage.warning('登录状态已过期，请重新登录')
  const redirect = location.pathname + location.search
  setTimeout(() => {
    isRelogin.show = false
    location.href = url.startsWith('/api/auth/') ? '/login' : `/login?redirect=${encodeURIComponent(redirect)}`
  }, 600)
}
