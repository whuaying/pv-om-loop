const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { pathToFileURL } = require('url');
const { chromium } = require('playwright-core');

const edge = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
].find(p => fs.existsSync(p));
if (!edge) throw new Error('Edge executable not found');

const sceneDir = path.resolve(process.argv[2]);
const outDir = path.resolve(process.argv[3]);
fs.mkdirSync(outDir, { recursive: true });
const pageFile = path.join(sceneDir, 'inspection_console.html');
const url = pathToFileURL(pageFile).href;
const hash = buf => crypto.createHash('sha256').update(buf).digest('hex').slice(0, 12);

(async () => {
  const browser = await chromium.launch({
    executablePath: edge,
    headless: true,
    args: [
      '--use-gl=angle',
      '--use-angle=swiftshader',
      '--enable-webgl',
      '--ignore-gpu-blocklist',
    ],
  });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const errors = [];
  const network = [];
  page.on('console', msg => { if (msg.type() === 'error') errors.push(`console: ${msg.text()}`); });
  page.on('pageerror', err => errors.push(`pageerror: ${err.message}`));
  page.on('request', req => {
    const u = req.url();
    if (!u.startsWith('file:') && !u.startsWith('data:') && !u.startsWith('blob:')) network.push(u);
  });

  await page.goto(url, { waitUntil: 'load', timeout: 120000 });
  await page.waitForFunction(() => window.__scene3dReady === true, { timeout: 60000 });
  await page.waitForTimeout(300);

  const checks = [];
  const ok = (name, passed, detail) => checks.push({ name, passed: Boolean(passed), detail });

  const threeState = await page.evaluate(() => window.__threeState);
  const profileInfo = await page.evaluate(() => ({
    profile_mode: D.profile_mode,
    site_size_m: D.site_size_m,
    assets: D.assets.length,
    facilities: (D.facilities || []).map(f => f.facility_id),
    boundary_pts: (D.station_boundary_xy_m || []).length,
    sorties: D.sorties.length,
    tasks: D.tasks.length,
  }));

  ok('real_profile_mode_active', profileInfo.profile_mode === 'real_station' && profileInfo.assets >= 10, profileInfo);
  ok('real_two_substations_present', profileInfo.facilities.includes('HUB-SOUTH') && profileInfo.facilities.includes('HUB-NORTH'), profileInfo.facilities);
  ok('real_threejs_webgl_active', threeState.webgl === true && threeState.ready === true, threeState);
  ok('real_glb_loaded_all_clusters', threeState.glbLoaded === true && threeState.meshCount >= 35, threeState);

  // Check t=0 clean idle state
  ok('idle_no_fake_feeds', (await page.locator('.cam:not([hidden])').count()) === 0);
  ok('no_credit_at_zero', (await page.locator('#statEvidence').textContent()).startsWith('0 / '));

  // Jump to t=400s (both V01-U01 and V02-U01 airborne!)
  await page.evaluate(() => pauseAt(400));
  await page.waitForTimeout(250);
  const dualVisible = await page.locator('.cam:not([hidden])').count();
  ok('dual_uavs_active_at_400s', dualVisible === 2, { dualVisible });

  // Capture 400s dual RGB + SIMULATED THERMAL screenshot
  await page.screenshot({ path: path.join(outDir, 'm3_real_screenshot_400s_rgb_thermal.png') });

  // Verify viewport visibility across 1366x768, 1440x900, 1920x1080
  const viewportResults = {};
  for (const [w, h] of [[1366, 768], [1440, 900], [1920, 1080]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(180);
    const rects = await page.evaluate(() => {
      const box = sel => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return {
          top: Math.round(r.top),
          bottom: Math.round(r.bottom),
          visibleHeight: Math.round(Math.min(window.innerHeight, r.bottom) - Math.max(0, r.top)),
        };
      };
      return {
        '#map': box('#map'),
        '#timeline': box('#timeline'),
        '#camGrid': box('#camGrid'),
        '.cam:not([hidden]) canvas': box('.cam:not([hidden]) canvas'),
      };
    });
    viewportResults[`${w}x${h}`] = rects;
  }
  const allDesktopsOk = Object.entries(viewportResults).every(([dim, r]) => {
    const vh = Number(dim.split('x')[1]);
    return r['#map'] && r['#map'].visibleHeight >= 220
      && r['#timeline'] && r['#timeline'].bottom <= vh + 2
      && r['.cam:not([hidden]) canvas'] && r['.cam:not([hidden]) canvas'].visibleHeight >= 110;
  });
  ok('map_and_cameras_visible_all_desktops', allDesktopsOk, viewportResults);

  // Restore 1440x900
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForTimeout(150);

  // Verify ENU camera alignment (< 1 mm)
  const camCentres = await page.evaluate(() => {
    const out = [];
    for (const c of camNodes) {
      const s = c.sorties.find(x => flying(x, current));
      if (!s) continue;
      const q = waypoint(s, current);
      const sm = window.__cam3dSamples.get(c.canvas);
      const err = sm ? Math.hypot(q.x - sm.enu_xy_m[0], q.y - sm.enu_xy_m[1]) : 999;
      out.push({ uav: s.uav_id, expected: [q.x, q.y], reported: sm?.enu_xy_m, error_m: err });
    }
    return out;
  });
  ok('enu_camera_alignment_lt_1mm', camCentres.length === 2 && camCentres.every(c => c.error_m < 0.001), camCentres);

  // Verify -90 vs -60 pitch toggle changes pixels
  const cam0 = page.locator('.cam:not([hidden]) canvas').first();
  await page.click('#pitch90');
  await page.waitForTimeout(150);
  const hPitch90 = hash(await cam0.screenshot());
  await page.click('#pitch60');
  await page.waitForTimeout(150);
  const hPitch60 = hash(await cam0.screenshot());
  ok('pitch_toggle_changes_3d_view', hPitch90 !== hPitch60, { hPitch90, hPitch60 });

  // Verify RGB vs Thermal toggle changes pixels
  await page.click('#specRgb');
  await page.waitForTimeout(150);
  const hRgb = hash(await cam0.screenshot());
  await page.click('#specThermal');
  await page.waitForTimeout(150);
  const hTherm = hash(await cam0.screenshot());
  ok('spectrum_toggle_rgb_vs_thermal', hRgb !== hTherm, { hRgb, hTherm });
  await page.click('#specDual');
  await page.waitForTimeout(150);

  // Verify 3D Free-Orbit tab renders & capture m3_real_orbit_400s.png
  await page.click('#orbitTab');
  await page.waitForTimeout(250);
  const orbitVisible = await page.locator('#orbitCanvas').isVisible();
  ok('orbit_tab_visible', orbitVisible);
  await page.screenshot({ path: path.join(outDir, 'm3_real_orbit_400s.png') });
  await page.click('#sceneTab');
  await page.waitForTimeout(150);
  ok('blender_render_tab_visible', await page.locator('#scene').isVisible());
  await page.click('#mapTab');
  await page.waitForTimeout(150);

  // Verify all 3 one-click V2.0 anomaly demos + externalized JSON config modal
  await page.click('#caseRoadBlock');
  await page.waitForTimeout(220);
  const rbBanner = await page.locator('#caseBanner').textContent();
  ok('anomaly1_corridor_roadblock_detour', rbBanner.includes('CORR-NS-SPINE') && rbBanner.includes('绕行'), { rbBanner });
  await page.screenshot({ path: path.join(outDir, 'm3_real_anomaly_roadblock.png') });

  await page.click('#caseRework');
  await page.waitForTimeout(220);
  const rwBanner = await page.locator('#caseBanner').textContent();
  ok('anomaly2_evidence_rejected_immutable_rework', rwBanner.includes('驳回') && rwBanner.includes('Attempt #2'), { rwBanner });

  await page.click('#caseStage0');
  await page.waitForTimeout(220);
  const s0Banner = await page.locator('#caseBanner').textContent();
  const s0Sorties = await page.locator('#statSorties').textContent();
  ok('anomaly3_stage0_false_alarm_filter', s0Banner.includes('第 0 关') && s0Sorties.trim() === '0 / 0', { s0Banner, s0Sorties });
  await page.screenshot({ path: path.join(outDir, 'm3_real_anomaly_stage0.png') });

  await page.click('#cfgBtn');
  await page.waitForTimeout(150);
  const cfgText = await page.locator('#cfgContent').textContent();
  ok('external_real_config_modal_visible', cfgText.includes('KUBUQI-JIERGALANGTU-REAL-V1') && cfgText.includes('real_station'));
  await page.keyboard.press('Escape');
  await page.waitForTimeout(100);
  ok('config_modal_escape', !(await page.locator('#cfgModal').evaluate(el => el.classList.contains('show'))));

  await page.click('#caseBaseline');
  await page.waitForTimeout(200);
  ok('back_to_baseline_ok', (await page.evaluate(() => window.__threeState.activeCase)) === 'baseline');

  ok('offline_and_no_errors', errors.length === 0 && network.length === 0, { errors, network });

  const passed = checks.filter(c => c.passed).length;
  const failed = checks.filter(c => !c.passed);
  const report = {
    page_file: pageFile,
    browser: browser.version(),
    playwright: require('playwright-core/package.json').version,
    profile: profileInfo,
    three_state: threeState,
    viewport: viewportResults,
    camera_centres: camCentres,
    errors,
    network,
    checks,
    summary: { total: checks.length, passed, failed: failed.length },
  };
  fs.writeFileSync(path.join(outDir, 'playwright_real_station_report.json'), JSON.stringify(report, null, 2));
  console.log(JSON.stringify({
    browser: report.browser,
    summary: report.summary,
    three: threeState,
    profile: profileInfo,
    failed,
  }));
  await browser.close();
  process.exit(failed.length ? 1 : 0);
})();
