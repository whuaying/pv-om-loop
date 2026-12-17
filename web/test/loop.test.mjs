import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const repo = resolve(root, '..')
const read = (...p) => readFileSync(resolve(root, ...p), 'utf8')

test('闭环引导 store：22 步、自动/暂停/继续/手动与导出', () => {
  const src = read('src/store/modules/loop.js')
  // 22 个步骤定义（标题 + run）
  const steps = src.slice(src.indexOf('const STEPS = ['), src.indexOf('export default defineStore'))
  const runs = steps.match(/\n    run: (?:async )?\(l\) =>/g) || []
  assert.equal(runs.length, 22)
  for (const key of ['setAuto', 'pause', 'resume', 'toManual', 'runAuto', 'pausableSleep', 'exportRun', 'attach', 'restart']) {
    assert.match(src, new RegExp('\\b' + key + '\\b'), '缺少 ' + key)
  }
  assert.match(src, /\/api\/rehearsal\/restart/)
  assert.match(src, /\/api\/rehearsal\/stop/)
  assert.match(src, /\/inspection\/gis\?view=dual/)
})

test('底部引导条与首页一键入口', () => {
  const rail = read('src/components/LoopRail.vue')
  assert.match(rail, /自动演示/)
  assert.match(rail, /暂停/)
  assert.match(rail, /继续/)
  assert.match(rail, /手动实操/)
  assert.match(rail, /退出演练/)
  assert.match(rail, /loop\.attach\(\)/)
  const layout = read('src/layout/index.vue')
  assert.match(layout, /loop-rail/)
  const home = read('src/views/index.vue')
  assert.match(home, /loop-open/)
  assert.match(home, /一键闭环演示/)
  assert.match(home, /startLoop/)
})

test('007 大场景 live 联动契约', () => {
  const stage = read('../command/stage.js')
  const link = read('../command/link.js')
  const html = read('../deliverables/command-v49.html')
  const gis = read('src/views/gis/index.vue')
  assert.match(stage, /function setLive\(data\)/)
  assert.match(stage, /闭环实时 · 主站联动/)
  assert.match(link, /kind==='live'|kind === 'live'/)
  assert.match(gis, /buildLive/)
  assert.match(gis, /drones:\s*\[pick\('U01'/)
  assert.match(gis, /enabled:\s*false/)
  assert.ok(html.includes('闭环实时 · 主站联动'))
  assert.ok(html.includes('function setLive'))
})

test('审查修复：报告双轴/工具栏/分块失败重试', () => {
  const report = read('src/views/analysis/report.vue')
  assert.match(report, /opt\.yAxis = \[opt\.yAxis, \{/)
  assert.doesNotMatch(report, /opt\.yAxis\[1\]\s*=/)
  const scss = read('src/assets/styles/pvom.scss')
  assert.match(scss, /\.pv-toolbar\s*\{/)
  const router = read('src/router/index.js')
  assert.match(router, /router\.onError/)
  assert.match(router, /Failed to fetch dynamically imported module/)
  const gis = read('src/views/gis/index.vue')
  assert.match(gis, /layout\.mode !== 'metric'/)
})