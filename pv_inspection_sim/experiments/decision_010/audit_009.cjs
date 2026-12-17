// Offline read-only smoke test of the existing 009 entry and both embedded consoles.
const path = require('node:path');
const assert = require('node:assert/strict');
const audit = require('node:module').createRequire(path.resolve(__dirname, '../../../audit/browser/package.json'));
const { chromium } = audit('playwright-core');
const { resolveBrowser } = audit('./browser_path.cjs');
const { pathToFileURL } = require('node:url');

(async () => {
  const browser = await chromium.launch({
    executablePath: resolveBrowser(),
    headless: true,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1470, height: 930 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(pathToFileURL(path.resolve('deliverables/009_kubuqi_north_south/index.html')).href);
    const cases = [['north', 'real_station', 11], ['south', 'kubuqi_south', 13], ['overview', null, 0]];
    for (const [site, mode, assets] of cases) {
      const button = page.locator('[data-site="' + site + '"]');
      await button.click();
      assert.equal(await button.getAttribute('aria-pressed'), 'true');
      const element = page.locator('#consoleFrame');
      if (!mode) {
        assert.equal(await element.isVisible(), false);
        console.log(JSON.stringify({ site, hidden: true }));
        continue;
      }
      const frame = await (await element.elementHandle()).contentFrame();
      await frame.waitForFunction(m => window.__scene3dReady === true &&
        D.profile_mode === m && window.__threeState.webgl, mode, { timeout: 90000 });
      assert.equal(await frame.evaluate(() => D.assets.length), assets);
      console.log(JSON.stringify({ site, mode, assets, webgl: true }));
    }
    assert.deepEqual(errors, []);
    console.log("009 PASS");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
