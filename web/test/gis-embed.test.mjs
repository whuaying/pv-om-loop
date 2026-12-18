// 运行：node --test web/test/
// GIS 页内嵌三维双光工作台：静态契约回归（视图入口、内嵌参数、工作台嵌入模式）
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const repoRoot = resolve(webRoot, '..')
const read = (...parts) => readFileSync(resolve(...parts), 'utf8')

const gisVue = read(webRoot, 'src/views/gis/index.vue')
const mobileVue = read(webRoot, 'src/views/diagnosis/mobile.vue')
const consoleHtml = read(repoRoot, 'deliverables/007_kubuqi_real_station_layout/m3_real_station_console_3d_dual.html')
const consolePy = read(repoRoot, 'pv_inspection_sim/airground/console.py')

test('GIS page embeds dual-light console as a first-class view', () => {
  assert.match(gisVue, /label: '北区巡检'/)
  assert.match(gisVue, /dualSrc = computed\(\(\) => view\.value === 'south' \? '\/sim\/online-kubuqi-south\?embed=1' : '\/sim\/command\?embed=1'\)/)
  assert.match(gisVue, /<iframe[\s\S]*?:src="dualSrc"/)
  assert.match(gisVue, /:class="\{ 'is-full': dualFull \}"/)
  assert.match(gisVue, /\['dual','south'\]\.includes\(route\.query\.view\)/)
  // 视图切换为键盘可达的 tab 按钮
  assert.match(gisVue, /role="tab"[\s\S]*?:aria-selected="view === t\.id"/)
})

test('GIS page embeds the south online simulation and accepts only its frame telemetry', () => {
  assert.match(gisVue, /id: 'south', label: '南区空地协同', tag: '012 · 在线仿真'/)
  assert.match(gisVue, /online-kubuqi-south\?embed=1/)
  assert.match(gisVue, /e\.data\.sceneId==='008'&&e\.data\.kind==='telemetry'/)
  assert.match(gisVue, /e\.source!==dualFrame\.value\?\.contentWindow/)
  const server = read(repoRoot, 'backend/server.py')
  assert.match(server, /SIM_008_PARENT_BRIDGE/)
  assert.match(server, /SIM_012_TRACKED_DOCK_BRIDGE/)
  assert.match(server, /sceneId:'008'/)
  assert.match(server, /KUBUSH-PV-01_stageC\.glb/)
  assert.match(server, /new THREE\.AnimationMixer\(model\)/)
  assert.match(server, /_online_south_console/)
})

test('mobile view routes to the embedded dual-light view', () => {
  assert.match(mobileVue, /goDual/)
  assert.match(mobileVue, /path: '\/inspection\/gis', query: \{ view: 'dual' \}/)
})

test('console supports embed mode in deliverable HTML and generator', () => {
  for (const src of [consoleHtml, consolePy]) {
    assert.match(src, /html\.embed \.top \.title\{display:none\}/)
    assert.match(src, /html\.embed \.bottom\{display:none\}/)
    assert.match(src, /\[\?&\]embed=1/)
  }
})
