import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const pilot = readFileSync(resolve(webRoot, 'src/views/system/pilot.vue'), 'utf8')
const diagnosis = readFileSync(resolve(webRoot, 'src/views/diagnosis/ai.vue'), 'utf8')
const panel = readFileSync(resolve(webRoot, 'src/components/TokenDancePanel.vue'), 'utf8')
const request = readFileSync(resolve(webRoot, 'src/utils/request.js'), 'utf8')

test('request 工具契约：get 返回信封，post 已解包到 data', () => {
  assert.match(request, /export function get\(/)
  assert.match(request, /return json\b/)
  assert.match(request, /export async function post[\s\S]*?return json\.data/)
})

test('TokenDance 面板 GET 只解包一次 .data，禁止 .data?.data', () => {
  assert.doesNotMatch(panel, /\.data\?\.data/)
  assert.match(panel, /get\('\/api\/tokendance\/status'\)\)\.data\b/)
  assert.match(panel, /get\('\/api\/tokendance\/balance'\)\)\.data\b/)
})

test('TokenDance 面板 POST 直接使用 post() 的解包结果，不再追加 .data', () => {
  // 旧实现把 post() 当成 Axios 响应又取了一层 .data，导致授权/支付/重试 UI 全部拿到 undefined。
  assert.doesNotMatch(panel, /\(await post\([\s\S]*?\)\)\.data\b/)
  for (const endpoint of [
    '/api/tokendance/auth-url',
    '/api/tokendance/chat',
    '/api/tokendance/payment/session',
    '/api/tokendance/payment/status',
    '/api/tokendance/chat/retry',
  ]) {
    assert.ok(panel.includes(endpoint), `缺少端点调用：${endpoint}`)
  }
})

test('诊断复核和回放共用面板，归因地址来自服务端', () => {
  for (const view of [diagnosis, pilot]) {
    assert.match(view, /<TokenDancePanel\b/)
    assert.doesNotMatch(view, /\/api\/tokendance\//)
  }
  assert.match(panel, /<code>\{\{ status\.app_url \}\}<\/code>/)
  assert.doesNotMatch(panel, /app_url:\s*__TOKENDANCE_APP_URL__/)
})

test('支付闭环保留 paid 轮询与单次重试入口', () => {
  assert.match(panel, /if \(paymentStatus\.value === 'paid'\) \{\s*const retry = await post\('\/api\/tokendance\/chat\/retry'/)
})
