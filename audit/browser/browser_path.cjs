// Shared helpers for the offline browser audit scripts.
// Resolves a Chromium-based browser and the console HTML file without hard-coded
// machine-specific paths, so the audits run on any developer machine.
const fs = require('node:fs');
const path = require('node:path');

const BROWSER_CANDIDATES = [
  process.env.PV_BROWSER,
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
  process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, 'Google\\Chrome\\Application\\chrome.exe') : '',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
  '/usr/bin/chromium-browser',
  '/usr/bin/microsoft-edge',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
].filter(Boolean);

function resolveBrowser(explicit) {
  const list = [explicit, ...BROWSER_CANDIDATES].filter(Boolean);
  const hit = list.find(p => fs.existsSync(p));
  if (!hit) {
    throw new Error('No Chromium-based browser found. Set PV_BROWSER or pass the executable path as an argument.');
  }
  return hit;
}

function resolveConsole(folder) {
  const preferred = [
    'inspection_console.html',
    'm3_real_station_console_3d_dual.html',
    'm3_console_3d_dual.html',
  ];
  for (const name of preferred) {
    const candidate = path.join(folder, name);
    if (fs.existsSync(candidate)) return candidate;
  }
  const html = fs.readdirSync(folder).filter(f => f.toLowerCase().endsWith('.html')).sort();
  if (html.length) return path.join(folder, html[0]);
  throw new Error(`No console HTML found in ${folder}`);
}

module.exports = { resolveBrowser, resolveConsole };