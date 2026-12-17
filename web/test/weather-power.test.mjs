import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const root = new URL('../', import.meta.url)
const read = (p) => readFileSync(new URL(p, root), 'utf8')

test('气象页补充 DNI/DHI 与 NASA POWER 历史基线（保持原卡片布局）', () => {
  const page = read('src/views/inspection/weather.vue')
  // 当前实况沿用 pv-kv 列表补两行
  assert.match(page, /<li><span>法向直射 DNI<\/span>/)
  assert.match(page, /<li><span>散射 DHI<\/span>/)
  // 辐照度卡片沿用 pv-col-6 + flush 图表卡，仅追加基线一行
  assert.match(page, /class="pv-col-6" title="辐照度" tag="过去 24h \+ 未来 120h · W\/m²" flush/)
  assert.match(page, /class="wx-power"/)
  assert.match(page, /NASA POWER 历史基线/)
  assert.match(page, /getPowerBaseline/)
  // 不新增独立页面/卡片列，也不改图表高度
  assert.match(page, /<pv-e-chart :option="ghiOption" :height="230" \/>/)
  const api = read('src/api/weather.js')
  assert.match(api, /\/api\/power-baseline/)
})