const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { pathToFileURL } = require('url');

const pwCandidates = [
  'D:\\LDfiles\\saidao_4\\kubuqi_round2\\work\\audit\\browser\\node_modules\\playwright-core',
  'playwright-core',
];
let chromium = null;
for (const cand of pwCandidates) {
  try {
    ({ chromium } = require(cand));
    break;
  } catch (_) {}
}
if (!chromium) throw new Error('playwright-core not found');

const edge = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
].find(p => fs.existsSync(p));
if (!edge) throw new Error('Edge executable not found');

const htmlFile = path.resolve(process.argv[2]);
const outDir = path.resolve(process.argv[3]);
fs.mkdirSync(outDir, { recursive: true });
const baseUrl = pathToFileURL(htmlFile).href;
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

  const checks = [];
  const ok = (name, passed, detail) => checks.push({ name, passed: Boolean(passed), detail });

  // 1) Main 3D WebGL + Per-Vehicle Dual-Perspective Dock Camera Audit
  const context = await browser.newContext({ viewport: { width: 1440, height: 920 } });
  const page = await context.newPage();
  const errors = [];
  const network = [];
  page.on('console', msg => { if (msg.type() === 'error') errors.push(`console: ${msg.text()}`); });
  page.on('pageerror', err => errors.push(`pageerror: ${err.message}`));
  page.on('request', req => {
    const u = req.url();
    if (!u.startsWith('file:') && !u.startsWith('data:') && !u.startsWith('blob:')) network.push(u);
  });

  await page.goto(baseUrl, { waitUntil: 'load', timeout: 120000 });
  await page.waitForFunction(() => window.__scene3dReady === true, { timeout: 60000 });
  await page.waitForTimeout(350);

  const threeState = await page.evaluate(() => window.__threeState);
  const meta = await page.evaluate(() => ({
    profile_mode: D.profile_mode,
    site_size_m: D.site_size_m,
    assets: D.assets.length,
    facilities: (D.facilities || []).map(f => f.facility_id),
    boundaries: (D.station_boundaries_xy_m || []).length,
    pond_pts: (D.pond_polygon_xy_m || []).length,
    sorties: D.sorties.length,
    vehicle_ids: D.vehicle_ids || [],
    hasCopernicus: document.body.innerText.includes('Copernicus'),
    hasUnverified: document.body.innerText.includes('unverified_boundary') || document.body.innerText.includes('待核界'),
    hasDockLabel: document.body.innerText.includes('SIMULATED DOCK CAM') || document.body.innerText.includes('移动机巢'),
  }));

  ok('south_profile_and_assets', meta.profile_mode === 'kubuqi_south' && meta.assets === 13 && meta.boundaries >= 2 && meta.pond_pts >= 4, meta);
  ok('south_four_substations', ['HUB-CENTER', 'FAC-NW', 'FAC-SW', 'FAC-SOUTH'].every(id => meta.facilities.includes(id)), meta.facilities);
  ok('south_honesty_and_attribution_labels', meta.hasCopernicus && meta.hasUnverified && meta.hasDockLabel, { hasCopernicus: meta.hasCopernicus, hasUnverified: meta.hasUnverified, hasDockLabel: meta.hasDockLabel });
  ok('threejs_webgl_glb_loaded', threeState && threeState.webgl === true && threeState.ready === true && threeState.glbLoaded === true && threeState.meshCount >= 40, threeState);

  // Extract active flight & driving timestamps from loaded simulation payload
  const times = await page.evaluate(() => {
    const firstSortie = D.sorties[0];
    const airT = firstSortie ? Math.round((firstSortie.start_time_s + Math.min(firstSortie.end_s, firstSortie.start_time_s + 260)) * 0.5) : 400;
    const takeoffT = firstSortie ? Math.round(firstSortie.start_time_s + 4) : 300;
    const seg = (D.vehicles || []).find(s => (s.end_s - s.start_s) > 40);
    const driveT1 = seg ? Math.round(seg.start_s + (seg.end_s - seg.start_s) * 0.20) : 30;
    const driveT2 = seg ? Math.round(seg.start_s + (seg.end_s - seg.start_s) * 0.72) : 90;
    return { airT, takeoffT, driveT1, driveT2 };
  });

  // Check UAV onboard cameras at airT (RGB vs SIMULATED THERMAL + -60/-90 pitch toggle)
  await page.evaluate(t => pauseAt(t), times.airT);
  await page.waitForTimeout(300);
  const uavCamCount = await page.locator('.cam:not([hidden])').count();
  ok('uav_cameras_active_in_flight', uavCamCount >= 1, { uavCamCount, airT: times.airT });

  await page.locator('#specRgb').click();
  await page.waitForTimeout(220);
  const firstCamCanvas = page.locator('.cam:not([hidden]) canvas').first();
  const rgbBuf = await firstCamCanvas.screenshot();
  await page.locator('#specThermal').click();
  await page.waitForTimeout(220);
  const thermBuf = await firstCamCanvas.screenshot();
  await page.locator('#pitch90').click();
  await page.waitForTimeout(220);
  const pitchBuf = await firstCamCanvas.screenshot();
  ok('uav_rgb_thermal_and_pitch_toggle_pixel_diff', hash(rgbBuf) !== hash(thermBuf) && hash(thermBuf) !== hash(pitchBuf), {
    rgb: hash(rgbBuf), therm: hash(thermBuf), pitch: hash(pitchBuf),
  });
  await page.locator('#specDual').click();
  await page.locator('#pitch60').click();
  await page.waitForTimeout(160);

  // Check 3D Free-Orbit view renders cleanly in same Three.js scene
  await page.locator('#orbitTab').click();
  await page.waitForTimeout(300);
  const orbitCanvas = page.locator('#orbitCanvas');
  const orbitVisible = await orbitCanvas.isVisible();
  const orbitBuf = await orbitCanvas.screenshot();
  ok('orbit_3d_view_active', orbitVisible && orbitBuf.length > 4000, { orbitVisible, bytes: orbitBuf.length });

  // Check Per-Vehicle Mobile-Nest Dock Cameras
  const dockCount = await page.locator('.dockcam:not([hidden])').count();
  ok('dock_cameras_independent_per_vehicle', dockCount >= 2, { dockCount });

  // Vehicle switcher test (V01 -> V02 -> ALL)
  await page.locator('#dockFilterBar button[data-filter="V01"]').click();
  await page.waitForTimeout(160);
  const v01Only = await page.locator('.dockcam:not([hidden])').count();
  await page.locator('#dockFilterBar button[data-filter="V02"]').click();
  await page.waitForTimeout(160);
  const v02Only = await page.locator('.dockcam:not([hidden])').count();
  await page.locator('#dockFilterBar button[data-filter="ALL"]').click();
  await page.waitForTimeout(160);
  const allShown = await page.locator('.dockcam:not([hidden])').count();
  ok('dock_vehicle_switcher_works', v01Only === 1 && v02Only === 1 && allShown >= 2, { v01Only, v02Only, allShown });

  // Driving & steering check via driveTurn jump + two driving timestamps
  await page.locator('#driveTurn').click();
  await page.waitForTimeout(220);
  await page.evaluate(t => pauseAt(t), times.driveT1);
  await page.waitForTimeout(250);
  const sampleDrive1 = await page.evaluate(() => window.__dockCamSamples);
  await page.evaluate(t => pauseAt(t), times.driveT2);
  await page.waitForTimeout(250);
  const sampleDrive2 = await page.evaluate(() => window.__dockCamSamples);
  const driveMoved = sampleDrive1 && sampleDrive2 && Object.keys(sampleDrive1).some(vid => {
    const a = sampleDrive1[vid], b = sampleDrive2[vid];
    if (!a || !b || !a.enu_xy_m || !b.enu_xy_m) return false;
    const dist = Math.hypot(b.enu_xy_m[0] - a.enu_xy_m[0], b.enu_xy_m[1] - a.enu_xy_m[1]);
    return dist > 25.0 && a.cam_clearance_m > 1.5 && b.cam_clearance_m > 1.5;
  });
  ok('dock_driving_movement_and_clearance', driveMoved, { sampleDrive1, sampleDrive2 });

  // Takeoff/landing jump & independent roof_front <-> dock_pad toggle on V01 (leaving V02 untouched)
  await page.locator('#takeoffLand').click();
  await page.waitForTimeout(280);
  // Set V01 -> roof_front and V02 -> roof_front first, then toggle ONLY V01 -> dock_pad
  await page.locator('.dockcam[data-vid="V01"] button.dockbtn[data-view="roof_front"]').click();
  await page.locator('.dockcam[data-vid="V02"] button.dockbtn[data-view="roof_front"]').click();
  await page.waitForTimeout(220);
  const v01Canvas = page.locator('.dockcam[data-vid="V01"] canvas');
  const v01RoofBuf = await v01Canvas.screenshot();
  await page.locator('.dockcam[data-vid="V01"] button.dockbtn[data-view="dock_pad"]').click();
  await page.waitForTimeout(260);
  const v01PadBuf = await v01Canvas.screenshot();
  const takeoffSamples = await page.evaluate(() => window.__dockCamSamples);
  const clearAll = takeoffSamples && Object.values(takeoffSamples).every(s => s.cam_clearance_m > 1.5);
  ok('dock_dual_view_independent_toggle', hash(v01RoofBuf) !== hash(v01PadBuf) && takeoffSamples.V01.view_mode === 'dock_pad' && takeoffSamples.V02.view_mode === 'roof_front' && clearAll, {
    v01Roof: hash(v01RoofBuf),
    v01Pad: hash(v01PadBuf),
    v01View: takeoffSamples && takeoffSamples.V01 && takeoffSamples.V01.view_mode,
    v02View: takeoffSamples && takeoffSamples.V02 && takeoffSamples.V02.view_mode,
    takeoffSamples,
  });

  // Capture main dual-perspective dock + 3D orbit screenshot
  await page.screenshot({ path: path.join(outDir, 'console_south_dock_dual.png') });

  // Click-to-zoom modal + view toggle + vehicle switch + timeline scrub sync test
  await v01Canvas.click();
  await page.waitForTimeout(280);
  const modalVisible = await page.locator('#modal.show').isVisible();
  const modalCanvas = page.locator('#modalCanvas');
  const modalPadBuf = await modalCanvas.screenshot();
  await page.locator('#modalDockRoof').click();
  await page.waitForTimeout(240);
  const modalRoofBuf = await modalCanvas.screenshot();
  // Switch vehicle inside modal (V01 -> V02)
  await page.locator('#modalDockPrev').click();
  await page.waitForTimeout(220);
  const switchedVid = await page.evaluate(() => window.__threeState.modalVehicleId);
  // Scrub zoom timeline (synchronized with main timeline!)
  const scrubT = times.takeoffT + 25;
  await page.evaluate(t => {
    const sl = document.getElementById('zoomTime');
    sl.value = String(t);
    sl.dispatchEvent(new Event('input', { bubbles: true }));
  }, scrubT);
  await page.waitForTimeout(220);
  const modalSync = await page.evaluate(() => ({
    current: Math.round(current * 10) / 10,
    modalSample: window.__dockCamModalSample,
  }));
  await page.screenshot({ path: path.join(outDir, 'console_south_dock_modal.png') });
  await page.locator('#modalClose').click();
  await page.waitForTimeout(160);
  const modalClosed = !(await page.locator('#modal.show').isVisible());
  ok(
    'dock_zoom_modal_and_timeline_sync',
    modalVisible && hash(modalPadBuf) !== hash(modalRoofBuf) && switchedVid === 'V02' && modalSync.modalSample && Math.abs(modalSync.modalSample.t_s - modalSync.current) < 0.25 && modalClosed,
    { modalVisible, modalClosed, switchedVid, modalPad: hash(modalPadBuf), modalRoof: hash(modalRoofBuf), modalSync },
  );

  // Anomaly switching checks (road_block, evidence_rejected, stage0_filter, baseline)
  const anomalyResults = {};
  for (const [btnSel, key] of [
    ['#caseRoadBlock', 'road_block'],
    ['#caseRework', 'evidence_rejected'],
    ['#caseStage0', 'stage0_filter'],
    ['#caseBaseline', 'baseline'],
  ]) {
    await page.locator(btnSel).click();
    await page.waitForTimeout(220);
    anomalyResults[key] = {
      activeCase: await page.evaluate(() => window.__threeState.activeCase),
      banner: await page.locator('#caseBanner').textContent(),
    };
  }
  ok(
    'anomaly_cases_switch_cleanly',
    anomalyResults.road_block.activeCase === 'road_block'
      && anomalyResults.evidence_rejected.activeCase === 'evidence_rejected'
      && anomalyResults.stage0_filter.activeCase === 'stage0_filter'
      && anomalyResults.baseline.activeCase === 'baseline',
    anomalyResults,
  );

  // Externalized JSON config viewer modal
  await page.locator('#cfgBtn').click();
  await page.waitForTimeout(180);
  const cfgText = await page.locator('#cfgContent').textContent();
  await page.locator('#cfgClose').click();
  ok('externalized_config_modal_works', cfgText && cfgText.includes('KUBUQI-SOUTH') && cfgText.includes('terrain_constraints'), { len: cfgText ? cfgText.length : 0 });

  ok('zero_errors_and_zero_network_main', errors.length === 0 && network.length === 0, { errors, network });
  await context.close();

  // 2) WebGL Unavailable Honest Degradation Check (?force_no_webgl=1)
  const ctxNoGl = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const pageNoGl = await ctxNoGl.newPage();
  const noGlErrors = [];
  pageNoGl.on('console', msg => { if (msg.type() === 'error') noGlErrors.push(`console: ${msg.text()}`); });
  pageNoGl.on('pageerror', err => noGlErrors.push(`pageerror: ${err.message}`));
  await pageNoGl.goto(baseUrl + '?force_no_webgl=1', { waitUntil: 'load', timeout: 120000 });
  await pageNoGl.waitForFunction(() => window.__scene3dReady === true, { timeout: 30000 });
  await pageNoGl.waitForTimeout(260);
  const fallbackState = await pageNoGl.evaluate(() => {
    const banner = document.getElementById('webglFallbackBanner');
    return {
      webgl: window.__threeState && window.__threeState.webgl,
      bannerVisible: banner ? !banner.hidden && getComputedStyle(banner).display !== 'none' : false,
      bannerText: banner ? banner.innerText.trim() : '',
    };
  });
  await pageNoGl.screenshot({ path: path.join(outDir, 'console_south_webgl_fallback.png') });
  ok('webgl_unavailable_honest_fallback', fallbackState.webgl === false && fallbackState.bannerVisible && fallbackState.bannerText.length > 10 && noGlErrors.length === 0, { fallbackState, noGlErrors });
  await ctxNoGl.close();

  // 3) Embed Mode Compatibility Check (?embed=1, matching v48-integrations)
  const ctxEmbed = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const pageEmbed = await ctxEmbed.newPage();
  const embedErrors = [];
  pageEmbed.on('console', msg => { if (msg.type() === 'error') embedErrors.push(`console: ${msg.text()}`); });
  pageEmbed.on('pageerror', err => embedErrors.push(`pageerror: ${err.message}`));
  await pageEmbed.goto(baseUrl + '?embed=1', { waitUntil: 'load', timeout: 120000 });
  await pageEmbed.waitForFunction(() => window.__scene3dReady === true, { timeout: 60000 });
  await pageEmbed.waitForTimeout(200);
  const embedState = await pageEmbed.evaluate(() => ({
    hasClass: document.documentElement.classList.contains('embed'),
    titleDisplay: getComputedStyle(document.querySelector('.top .title')).display,
    bottomDisplay: getComputedStyle(document.querySelector('.bottom')).display,
  }));
  ok('embed_mode_compatible', embedState.hasClass && embedState.titleDisplay === 'none' && embedState.bottomDisplay === 'none' && embedErrors.length === 0, { embedState, embedErrors });
  await ctxEmbed.close();

  await browser.close();

  const passed = checks.filter(c => c.passed).length;
  const report = {
    html_file: htmlFile,
    passed_count: passed,
    total_count: checks.length,
    all_passed: passed === checks.length,
    checks,
  };
  const reportPath = path.join(outDir, 'audit_kubuqi_south_report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n', 'utf8');
  console.log(`PLAYWRIGHT AUDIT: ${passed}/${checks.length} PASSED -> ${reportPath}`);
  for (const c of checks) {
    if (!c.passed) console.error('FAIL:', c.name, JSON.stringify(c.detail));
  }
  if (passed !== checks.length) process.exit(1);
})();
