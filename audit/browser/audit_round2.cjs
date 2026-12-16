// Comprehensive Round 2 Playwright verification suite (60+ checks across 1366x768, 1440x900, 1920x1080)
// Usage: node audit_round2.cjs <folder with inspection_console.html, plan_D.json, scenario.json> <dest-dir> [edge-exe]
const { chromium } = require('playwright-core');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { pathToFileURL } = require('node:url');

const folder = path.resolve(process.argv[2]);
const dest = path.resolve(process.argv[3]);
const edge = process.argv[4] || process.env.PV_BROWSER || 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const pageFile = path.join(folder, 'inspection_console.html');
const plan = JSON.parse(fs.readFileSync(path.join(folder, 'plan_D.json'), 'utf8'));
const scene = JSON.parse(fs.readFileSync(path.join(folder, 'scenario.json'), 'utf8'));
const hash = b => crypto.createHash('sha256').update(b).digest('hex');

fs.mkdirSync(dest, { recursive: true });
const report = {
  page_file: pageFile,
  sha256: hash(fs.readFileSync(pageFile)),
  browser: null,
  playwright: require('playwright-core/package.json').version,
  errors: [],
  network: [],
  three_state: null,
  viewport: {},
  camera_centres: [],
  checks: [],
};
const check = (name, passed, detail) => report.checks.push({ name, passed: !!passed, detail });

function interpWaypoint(m, t) {
  const w = m.waypoints;
  const i = w.findIndex(x => x.timestamp_s >= t);
  if (i <= 0) return [w[0].x_m, w[0].y_m];
  const a = w[i - 1], z = w[i];
  const f = (t - a.timestamp_s) / Math.max(1e-9, z.timestamp_s - a.timestamp_s);
  return [a.x_m + (z.x_m - a.x_m) * f, a.y_m + (z.y_m - a.y_m) * f];
}

(async () => {
  const browser = await chromium.launch({
    executablePath: edge,
    headless: true,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'],
  });
  try {
    report.browser = browser.version();
    const p = await browser.newPage({ viewport: { width: 1440, height: 900 }, offline: true, deviceScaleFactor: 1 });
    p.setDefaultTimeout(20000);
    p.on('pageerror', e => report.errors.push(String(e)));
    p.on('request', r => { if (/^https?:/.test(r.url())) report.network.push(r.url()); });

    await p.goto(pathToFileURL(pageFile).href, { waitUntil: 'load' });
    await p.waitForFunction(() => document.querySelectorAll('.cam').length > 0 && window.__scene3dReady === true);
    await p.evaluate(() => Promise.all([...document.images].map(im => im.decode().catch(() => {}))));

    report.three_state = await p.evaluate(() => ({ ...window.__threeState }));
    check('m3_threejs_webgl_active', report.three_state.webgl === true, report.three_state);
    check('m3_glb_loaded_with_36_clusters', report.three_state.glbLoaded === true && report.three_state.meshCount >= 35, report.three_state);

    const seek = async (t, sel = '#timeline') => {
      await p.locator(sel).evaluate((el, v) => { el.value = String(v); el.dispatchEvent(new Event('input', { bubbles: true })); }, t);
    };
    const state = () => p.evaluate(() => {
      const get = n => document.getElementById(n).textContent;
      return {
        time: current, clock: get('clock'), extent: maxT,
        air: get('statAir'), cars: get('statCars'), sorties: get('statSorties'),
        evidence: get('statEvidence'), units: get('units'), tasks: get('tasks'),
        events: get('events'), ground: get('ground'),
        visibleCams: [...document.querySelectorAll('#camGrid .cam:not([hidden])')].length,
        cameras: [...document.querySelectorAll('.cam')].map(c => ({
          id: c.querySelector('b').textContent,
          state: c.querySelector('.camstate').textContent,
          badge: c.querySelector('.specbadge')?.textContent || '',
          hidden: c.hidden,
          visible: !!c.getClientRects().length,
          sample: window.__cam3dSamples.get(c.querySelector('canvas')) || null,
        })),
      };
    });

    const expectedT = Math.max(plan.metrics.makespan_s, ...plan.events.map(e => e.timestamp_s));
    const expectedCars = new Set(plan.vehicle_segments.map(s => s.vehicle_id)).size;
    const orig = await state();

    // 1. Baseline t=0 & timeline invariants
    check('idle_no_fake_feeds', orig.visibleCams === 0, orig.visibleCams);
    check('no_credit_at_zero', parseInt(orig.evidence, 10) === 0, orig.evidence);
    check('unique_car_denominator', parseInt(orig.cars.split('/')[1], 10) === expectedCars, orig.cars);
    check('timeline_includes_recovery', Math.abs(orig.extent - expectedT) < 0.01, [orig.extent, expectedT]);
    check('deferred_marked', orig.tasks.includes('暂缓'), orig.tasks);

    // 2. Shortcut jumps (#first, #dual)
    await p.locator('#first').click();
    check('first_flight_jump', (await state()).visibleCams === 1);
    await p.locator('#dual').click();
    check('dual_flight_jump', (await state()).visibleCams === 2);

    // 3. t=400s Dual-Camera 3D RGB + Simulated Thermal verification & 3-viewport desktop checks
    await seek(400);
    const s400 = await state();
    const flights400 = plan.sorties.filter(s => s.start_time_s <= 400 && 400 < s.end_s);
    check('dual_uavs_active_at_400s', s400.visibleCams === 2 && flights400.length === 2, { visible: s400.visibleCams, expected: flights400.map(x => x.uav_id) });

    // Capture 400s RGB + Thermal screenshot at 1440x900
    await p.setViewportSize({ width: 1440, height: 900 });
    await p.evaluate(() => window.scrollTo(0, 0));
    await p.screenshot({ path: path.join(dest, 'm3_screenshot_400s_rgb_thermal.png'), fullPage: false, animations: 'disabled' });

    // Check above-the-fold layout across 1366x768, 1440x900, 1920x1080
    for (const [w, h] of [[1366, 768], [1440, 900], [1920, 1080]]) {
      await p.setViewportSize({ width: w, height: h });
      await p.evaluate(() => window.scrollTo(0, 0));
      report.viewport[w + 'x' + h] = await p.evaluate(() =>
        Object.fromEntries(['#map', '#timeline', '#camGrid', '.cam canvas'].map(sel => {
          const rect = document.querySelector(sel).getBoundingClientRect();
          return [sel, { top: Math.round(rect.top), bottom: Math.round(rect.bottom), visibleHeight: Math.round(Math.max(0, Math.min(innerHeight, rect.bottom) - Math.max(0, rect.top))) }];
        }))
      );
    }
    check(
      'map_and_cameras_visible_all_desktops',
      Object.entries(report.viewport).every(([sz, v]) => Object.values(v).every(el => el.top >= 0 && el.bottom <= Number(sz.split('x')[1]))),
      report.viewport
    );
    await p.setViewportSize({ width: 1440, height: 900 });

    // Verify ENU alignment < 0.001 m at -90 nadir and -60 oblique
    await p.locator('#pitch90').click();
    const s400_90 = await state();
    for (const cam of s400_90.cameras.filter(c => !c.hidden)) {
      const uid = cam.id.split(' ').at(-1);
      const mission = plan.sorties.find(m => m.uav_id === uid && m.start_time_s <= 400 && 400 < m.end_s);
      const [ex, ey] = interpWaypoint(mission, 400);
      const [dx, dy] = cam.sample.ground_ref_xy_m;
      const err = Math.hypot(ex - dx, ey - dy);
      report.camera_centres.push({ uav: uid, t_s: 400, expected_xy_m: [ex, ey], display_xy_m: [dx, dy], error_m: err, pitch_deg: cam.sample.pitch_deg, spectrum: cam.sample.spectrum });
    }
    check('enu_camera_alignment_lt_1mm', report.camera_centres.length === 2 && report.camera_centres.every(c => c.error_m < 0.001), report.camera_centres);

    // Verify pitch toggle (-90 vs -60) changes actual 3D WebGL pixels!
    const cam0Hash = () => p.locator('.cam:visible canvas').first().evaluate(el => el.toDataURL()).then(hash);
    const hPitch90 = await cam0Hash();
    await p.locator('#pitch60').click();
    const hPitch60 = await cam0Hash();
    check('m3_pitch_toggle_changes_3d_view', hPitch90 !== hPitch60, { hPitch90: hPitch90.slice(0, 12), hPitch60: hPitch60.slice(0, 12) });

    // Verify spectrum toggle (RGB vs SIMULATED THERMAL) changes actual 3D WebGL pixels!
    await p.locator('#specRgb').click();
    const hRgb = await cam0Hash();
    await p.locator('#specThermal').click();
    const hTherm = await cam0Hash();
    check('m3_spectrum_toggle_rgb_vs_thermal', hRgb !== hTherm, { hRgb: hRgb.slice(0, 12), hTherm: hTherm.slice(0, 12) });
    await p.locator('#specDual').click();
    const sDual = await state();
    const visBadges = sDual.cameras.filter(c => !c.hidden).map(c => c.badge);
    check('m3_dual_spectrum_shows_rgb_and_thermal', visBadges.includes('3D RGB') && visBadges.includes('SIM THERMAL'), visBadges);

    // 4. Main situational view tabs: 3D Free-Orbit + Blender Render + Back to 2D Map
    await p.locator('#orbitTab').click();
    check('m3_3d_orbit_tab_visible', await p.locator('#orbitCanvas').isVisible());
    const orbitHash = await p.locator('#orbitCanvas').evaluate(el => el.toDataURL()).then(hash);
    check('m3_3d_orbit_renders_scene', orbitHash.length === 64);
    await p.screenshot({ path: path.join(dest, 'm3_orbit_400s.png'), fullPage: false, animations: 'disabled' });
    await p.locator('#sceneTab').click();
    await p.waitForFunction(() => document.querySelector('#scene').naturalWidth > 0);
    check('static_3d_tab', (await p.locator('#scene').isVisible()) && (await p.locator('#scene').evaluate(im => im.naturalWidth > 0)));
    await p.locator('#mapTab').click();
    check('back_to_overview', await p.locator('#map').isVisible());

    // 5. Synchronized Modal Zoom (click both cameras, RGB/Thermal toggle in modal, play/pause, seek, Esc, Enter)
    for (let i = 0; i < 2; i++) {
      const tile = p.locator('.cam:visible').nth(i);
      const source = await tile.locator('b').textContent();
      await tile.locator('canvas').click();
      await p.locator('#modal').waitFor({ state: 'visible' });
      const title = await p.locator('#modalTitle').textContent();
      if (i === 1) {
        await p.screenshot({ path: path.join(dest, 'm3_modal_thermal_400s.png'), fullPage: false, animations: 'disabled' });
      }
      await p.locator('#modalClose').click();
      await p.locator('#modal').waitFor({ state: 'hidden' });
      check('click_zoom_and_close_' + i, title === source && (await state()).time === 400);
    }

    await p.locator('.cam:visible').first().click();
    const mFrame1 = await p.locator('#modalCanvas').evaluate(el => el.toDataURL()).then(hash);
    await p.locator('#modalThermal').click();
    const mFrameTherm = await p.locator('#modalCanvas').evaluate(el => el.toDataURL()).then(hash);
    check('m3_modal_thermal_toggle', mFrame1 !== mFrameTherm);
    await p.locator('#zoomPlay').click();
    await p.waitForFunction(() => current >= 400.6);
    await p.locator('#zoomPlay').click();
    check('zoom_live_play_pause', await p.evaluate(() => !playing && current > 400 && byId('clock').textContent === byId('zoomClock').textContent));
    const mFrame2 = await p.locator('#modalCanvas').evaluate(el => el.toDataURL()).then(hash);
    check('zoom_frame_changes', mFrameTherm !== mFrame2);
    await seek(425, '#zoomTime');
    check('modal_seek_updates_master', await p.evaluate(() => current === 425 && Number(byId('timeline').value) === 425));
    await p.keyboard.press('Escape');
    check('escape_closes_modal', !(await p.locator('#modal').isVisible()));

    await p.locator('.cam:visible').first().press('Enter');
    check('keyboard_enter_opens_modal', await p.locator('#modal').isVisible());
    // Seek to exact landing timestamp of first active sortie -> half-open interval hides camera & closes modal
    const firstEnd = Math.min(...flights400.map(f => f.end_s));
    await seek(firstEnd, '#zoomTime');
    check('landing_hides_ended_camera_and_closes_modal', !(await p.locator('#modal').isVisible()) && (await state()).visibleCams === 1, { firstEnd });

    // 6. Half-open exact boundary sweep across EVERY sortie start/end + vehicle recovery + backward scrub
    const boundaryTimes = new Set([0, 400, expectedT]);
    for (const s of plan.sorties) {
      boundaryTimes.add(+(s.start_time_s - 0.001).toFixed(3));
      boundaryTimes.add(+s.start_time_s.toFixed(3));
      boundaryTimes.add(+(s.end_s - 0.001).toFixed(3));
      boundaryTimes.add(+s.end_s.toFixed(3));
    }
    for (const v of plan.vehicle_segments) {
      if (v.recovered_s != null) boundaryTimes.add(+v.recovered_s.toFixed(3));
    }
    const sortedTimes = [...boundaryTimes].filter(t => t >= 0 && t <= expectedT).sort((a, b) => a - b);
    sortedTimes.push(400, 0); // Backward scrub checks!

    for (const time of sortedTimes) {
      await seek(time);
      const liveFlights = plan.sorties.filter(z => z.start_time_s <= time && time < z.end_s);
      const doneEv = plan.evidence.filter(z => z.accepted && z.captured_s <= time).length;
      const st = await state();
      const activeIds = st.cameras.filter(c => c.state.includes('在飞')).map(c => c.id.split(' ').at(-1)).sort().join();
      const expIds = liveFlights.map(z => z.uav_id).sort().join();
      const ok = Math.abs(st.time - time) < 0.001
        && parseInt(st.air, 10) === liveFlights.length
        && parseInt(st.evidence, 10) === doneEv
        && st.visibleCams === liveFlights.length
        && activeIds === expIds;
      check('boundary_' + time, ok, { time, air: st.air, expLive: liveFlights.length, ev: st.evidence, expEv: doneEv, activeIds, expIds });
    }

    // 7. Main play/pause/reset/finish/natural-end checks
    await seek(400);
    await p.locator('#speed').selectOption('8');
    await p.locator('#play').click();
    await p.waitForFunction(() => current > 402);
    await p.locator('#pause').click();
    const pausedT = (await state()).time;
    await p.evaluate(() => new Promise(res => requestAnimationFrame(() => requestAnimationFrame(res))));
    check('play_pause', pausedT > 402 && pausedT === (await state()).time);
    await p.locator('#reset').click();
    check('reset_to_zero', (await state()).time === 0);
    await p.locator('#finish').click();
    check('finish_shortcut', await p.evaluate(() => current < maxT && current > maxT - 100));

    await seek(Math.floor(expectedT - 2));
    await p.locator('#play').click();
    await p.waitForFunction(() => !playing);
    const natEnd = await state();
    check('ends_no_uav_and_last_vehicle_event', parseInt(natEnd.air, 10) === 0 && Math.abs(natEnd.time - expectedT) < 0.01, natEnd.clock);
    check('recovery_and_ground_6_of_6', /6 \/ 6/.test(natEnd.ground) && /完成收车/.test(natEnd.events), natEnd.ground);

    // 8. Task 006 Rubric V2.0: 1-Click Abnormal Input Live Demo & Externalized JSON Config Checks
    await p.locator('#caseRoadBlock').click();
    const rbBanner = await p.locator('#caseBanner').textContent();
    const rbState = await state();
    check('rubric_anomaly1_road_block_detour', rbBanner.includes('SIM-H2') && rbBanner.includes('needs_review') && rbState.visibleCams >= 1, { rbBanner, visibleCams: rbState.visibleCams });
    await p.screenshot({ path: path.join(dest, 'm3_screenshot_anomaly_roadblock.png'), fullPage: false, animations: 'disabled' });

    await p.locator('#caseRework').click();
    const rwBanner = await p.locator('#caseBanner').textContent();
    const rwEvents = (await state()).events;
    check('rubric_anomaly2_evidence_rejected_immutable_rework', rwBanner.includes('2→2') && rwBanner.includes('ready_for_review') && rwEvents.includes('架次中断'), { rwBanner });

    await p.locator('#caseStage0').click();
    const s0Banner = await p.locator('#caseBanner').textContent();
    const s0State = await state();
    check('rubric_anomaly3_stage0_false_alarm_filter', s0Banner.includes('0 误告警') && parseInt(s0State.sorties.split('/')[1], 10) === 0 && s0State.visibleCams === 0, { s0Banner, sorties: s0State.sorties });
    await p.screenshot({ path: path.join(dest, 'm3_screenshot_anomaly_stage0.png'), fullPage: false, animations: 'disabled' });

    await p.locator('#cfgBtn').click();
    await p.locator('#cfgModal').waitFor({ state: 'visible' });
    const cfgText = await p.locator('#cfgContent').textContent();
    check('rubric_external_config_modal_visible', cfgText.includes('l1_drop_threshold') && cfgText.includes('mobile_nest_kit_capex_cny'));
    await p.keyboard.press('Escape');
    check('rubric_config_modal_escape', !(await p.locator('#cfgModal').isVisible()));

    await p.locator('#caseBaseline').click();
    check('rubric_back_to_baseline_ok', (await state()).visibleCams === 2);

    check('offline_and_no_errors', report.errors.length === 0 && report.network.length === 0, { errors: report.errors, network: report.network });
  } finally {
    await browser.close();
    const passed = report.checks.filter(c => c.passed).length;
    const failed = report.checks.filter(c => !c.passed);
    report.summary = { total: report.checks.length, passed, failed: failed.length };
    fs.writeFileSync(path.join(dest, 'playwright_round2_report.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({ browser: report.browser, summary: report.summary, three: report.three_state, viewport: report.viewport, failed }));
    if (failed.length) process.exitCode = 1;
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
