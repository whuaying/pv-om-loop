import { chromium } from '@playwright/test'

const baseURL = process.env.PVOM_BASE_URL || 'http://127.0.0.1:8000'
const browser = await chromium.launch({ headless: true, executablePath: process.env.PVOM_CHROMIUM })
const failures = []
const check = (condition, message) => { if (!condition) failures.push(message) }

try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
  await page.addInitScript(() => {
    window.__pvomCiTelemetry = []
    window.addEventListener('message', event => {
      if (event.data?.sceneId === '008' && event.data?.kind === 'telemetry') {
        window.__pvomCiTelemetry.push({ origin: event.origin, data: event.data })
      }
    })
  })
  page.on('pageerror', error => failures.push(`page error: ${error.message}`))
  page.on('console', message => {
    if (message.type() === 'error') failures.push(`console error: ${message.text()}`)
  })

  const controlResponse = await page.goto(`${baseURL}/sim/online-south-control`, { waitUntil: 'domcontentloaded' })
  check(controlResponse?.ok(), 'south control center did not return HTTP 200')
  const controlFrame = page.locator('iframe')
  await controlFrame.waitFor({ state: 'attached', timeout: 15000 })
  check((await controlFrame.getAttribute('src')) === '/sim/online-kubuqi-south?embed=1', 'control center iframe URL mismatch')
  await page.waitForFunction(() => window.__pvomCiTelemetry?.length > 0, null, { timeout: 15000 })
  const telemetry = await page.evaluate(() => window.__pvomCiTelemetry)
  check(Array.isArray(telemetry) && telemetry.length > 0, 'south simulation telemetry was not received by the parent frame')
  check(telemetry.some(event => event.origin === new URL(baseURL).origin), 'telemetry origin does not match the hosted application')

  await page.locator('#resetSession').click()
  await page.waitForFunction(() => window.__pvomCiTelemetry.some(e => e.data.data.plan_token), null, {timeout:60000})
  await page.locator('#calcCoverage').click()
  await page.locator('#reshoot:enabled').waitFor()
  await page.locator('#reshoot').click()
  await page.waitForFunction(() => document.querySelector('#reshootSummary').textContent.includes('ENU'))
  const rate = await page.locator('#coverageRate').innerText()
  await page.locator('#assetSelect').selectOption({index:1})
  await page.locator('#assetSelect').selectOption({index:0})
  check(rate === await page.locator('#coverageRate').innerText(), 'lost per-array coverage')
  await page.locator('#applyEvent').click()
  await page.waitForFunction(() => new Set(window.__pvomCiTelemetry.map(e=>e.data.data.plan_token).filter(Boolean)).size > 1)
  const southResponse = await page.request.get(`${baseURL}/sim/online-kubuqi-south?embed=1`)
  check(southResponse.ok(), 'embedded south console did not return HTTP 200')
  check((southResponse.headers()['content-type'] || '').includes('text/html'), 'embedded south console MIME type mismatch')

  const modelResponse = await page.request.get(`${baseURL}/sim/assets/kubush-pv-01-stageC.glb`)
  const model = await modelResponse.body()
  check(modelResponse.ok(), 'tracked dock model did not return HTTP 200')
  check((modelResponse.headers()['content-type'] || '').split(';')[0] === 'model/gltf-binary', 'tracked dock model MIME type mismatch')
  check(model.subarray(0, 4).toString('ascii') === 'glTF', 'tracked dock model magic bytes mismatch')

  const gisResponse = await page.goto(`${baseURL}/inspection/gis`, { waitUntil: 'domcontentloaded' })
  check(gisResponse?.ok(), 'GIS route did not return HTTP 200')
  await page.getByRole('tab', { name: /六方阵作业|场区 GIS/ }).waitFor({ timeout: 20000 })
  await page.getByRole('tab', { name: /南区|008/ }).click()
  const southTab = page.getByRole('tab', { name: /南区|008/ })
  await southTab.waitFor({ state: 'visible' })
  check((await southTab.getAttribute('aria-selected')) === 'true', 'south GIS tab did not become active')
  await page.waitForTimeout(3000)
  const southFrame = page.locator('iframe[src*="online-kubuqi-south"]')
  check(await southFrame.count() > 0, 'south GIS switch did not show its embedded simulation iframe')

  await page.getByRole('tab', { name: /六方阵作业|场区 GIS/ }).click()
  await page.getByRole('tab', { name: /六方阵作业|场区 GIS/ }).waitFor()
  const expand = page.getByRole('button', { name: /放大地图/ })
  await expand.scrollIntoViewIfNeeded()
  await expand.click()
  await page.getByRole('button', { name: /退出全屏/ }).waitFor({ timeout: 5000 })
  const fullMap = page.locator('.gis-map-card.pv-map-expanded')
  check(await fullMap.count() === 1, 'GIS full-screen action was not reachable or did not expand the map')

  if (failures.length) throw new Error(failures.join('\n'))
  console.log('PASS: south control, embed, GIS switching/fullscreen, telemetry, GLB MIME and magic')
} finally {
  await browser.close()
}
