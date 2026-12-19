import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const pilot = readFileSync(resolve(webRoot, 'src/views/system/pilot.vue'), 'utf8')
const request = readFileSync(resolve(webRoot, 'src/utils/request.js'), 'utf8')

test('request 工具契约：get 返回信封，post 已解包到 data', () => {
  assert.match(request, /export function get\(/)
  assert.match(request, /return json\b/)
  assert.match(request, /export async function post[\s\S]*?return json\.data/)
})

test('TokenDance 面板 GET 只解包一次 .data，禁止 .data?.data', () => {
  assert.doesNotMatch(pilot, /\.data\?\.data/)
  assert.match(pilot, /apiGet\('\/api\/tokendance\/status'\)\)\.data\b/)
  assert.match(pilot, /apiGet\('\/api\/tokendance\/balance'\)\)\.data\b/)
})

test('TokenDance 面板 POST 直接使用 post() 的解包结果，不再追加 .data', () => {
  // 旧实现把 post() 当成 Axios 响应又取了一层 .data，导致授权/支付/重试 UI 全部拿到 undefined。
  assert.doesNotMatch(pilot, /\(await apiPost\([\s\S]*?\)\)\.data\b/)
  for (const endpoint of [
    '/api/tokendance/auth-url',
    '/api/tokendance/chat',
    '/api/tokendance/payment/session',
    '/api/tokendance/payment/status',
    '/api/tokendance/chat/retry',
  ]) {
    assert.ok(pilot.includes(endpoint), `缺少端点调用：${endpoint}`)
  }
})

test('授权 App URL 由服务端按部署形态解析，前端不提交构建期固定值', () => {
  assert.doesNotMatch(pilot, /app_url:\s*__TOKENDANCE_APP_URL__/)
  // EXE 的 app:// 归因地址必须能启用授权按钮，不能只允许 https（源码正则中为 app:\/\/）。
  assert.ok(pilot.includes(String.raw`app:\/\/`), '授权开关需要允许 app:// 归因地址')
})

test('支付闭环保留 paid 轮询与单次重试入口', () => {
  assert.match(pilot, /status\.status === 'paid'/)
  assert.match(pilot, /\/api\/tokendance\/chat\/retry/)
})
