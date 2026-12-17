// Usage from repo root: node .../audit_report.cjs outputs/010 [optional screenshot directory]
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {pathToFileURL} = require('node:url');
const {createRequire} = require('node:module');
const audit = createRequire(path.resolve(__dirname, '../../../audit/browser/package.json'));
const {chromium} = audit('playwright-core');
const {resolveBrowser} = audit('./browser_path.cjs');
const root = path.resolve(process.argv[2]);
const dest = process.argv[3];
(async () => {
  const browser = await chromium.launch({headless: true, executablePath: resolveBrowser()});
  const cases = [], errors = [];
  try {
    if (dest) fs.mkdirSync(dest, {recursive: true});
    for (const width of [1440, 390]) {
      const page = await browser.newPage({viewport: {width, height: 1050}});
      page.on('pageerror', e => errors.push(e.message));
      page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
      page.on('request', req => { if (/^https?:/.test(req.url())) errors.push('external request'); });
      await page.goto(pathToFileURL(path.join(root, 'index.html')).href);
      for (const id of ['cost', '007', '008']) {
        await page.locator('[data-target="' + id + '"]').click();
        const card = page.locator('article:visible');
        assert.equal(await card.count(), 1);
        assert.equal(await card.getAttribute('id'), id);
        assert.equal(await card.locator('table').count(), id === 'cost' ? 1 : 5);
        assert.equal(await card.locator('svg image').count(), id === 'cost' ? 0 : 2);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
        const overflow = await card.locator('svg').evaluate(svg => [...svg.querySelectorAll('text')].filter(t => {
          const box = t.getBBox();
          return box.x < -1 || box.x + box.width > 1441 || box.y < -1 || box.y + box.height > svg.viewBox.baseVal.height + 1;
        }).map(t => t.textContent));
        assert.deepEqual(overflow, []);
        if (dest && width === 1440) {
          await card.locator('svg').screenshot({path: path.join(dest, 'fig_' + id + '.png')});
          await page.screenshot({path:path.join(dest, 'page_' + id + '.png')});
        }
        cases.push({width, id, tables: await card.locator('table').count()});
      }
      const links = await page.locator('footer a').evaluateAll(links => links.map(a => a.getAttribute('href')));
      assert(links.every(link => fs.existsSync(path.join(root, link))));
      await page.reload();
      assert.equal(await page.locator('article:visible').getAttribute('id'), '008');
      await page.close();
    }
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({browser:browser.version(), cases, errors, status:'pass'}, null, 2));
  } finally {await browser.close();}
})().catch(e=>{console.error(e); process.exitCode=1;});
