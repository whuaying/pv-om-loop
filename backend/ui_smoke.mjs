// 前端闭环冒烟测试：通过 Chrome DevTools Protocol 驱动真实页面。
// 旧版原生前端（/legacy/）的 CDP 自检。用法：node backend/ui_smoke.mjs http://127.0.0.1:8000
import fs from "node:fs";
import path from "node:path";

const base = process.argv[2] || "http://127.0.0.1:8000";
const outDir = path.resolve("data");
fs.mkdirSync(outDir, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getTarget() {
  for (let i = 0; i < 40; i++) {
    try {
      const res = await fetch("http://127.0.0.1:9222/json/list");
      const list = await res.json();
      const page = list.find((x) => x.type === "page" && x.url.includes("127.0.0.1:8000")) || list.find((x) => x.type === "page");
      if (page?.webSocketDebuggerUrl) return page;
    } catch {}
    await sleep(500);
  }
  throw new Error("Chrome DevTools 未就绪");
}

const target = await getTarget();
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  ws.addEventListener("open", resolve, { once: true });
  ws.addEventListener("error", reject, { once: true });
});

let msgId = 0;
const pending = new Map();
const errors = [];

ws.addEventListener("message", (event) => {
  const msg = JSON.parse(event.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(JSON.stringify(msg.error)));
    else resolve(msg.result);
  }
  if (msg.method === "Runtime.exceptionThrown") {
    const d = msg.params.exceptionDetails;
    errors.push(d.exception?.description || d.text);
  }
  if (msg.method === "Log.entryAdded" && msg.params.entry.level === "error") {
    const entry = msg.params.entry;
    if (!String(entry.url || "").includes("favicon")) {
      errors.push(`${entry.text} ${entry.url || ""}`.trim());
    }
  }
});

function send(method, params = {}) {
  const id = ++msgId;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evaluate(expression) {
  const r = await send("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (r.exceptionDetails) {
    throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  }
  return r.result.value;
}

async function shot(name) {
  const r = await send("Page.captureScreenshot", { format: "png" });
  fs.writeFileSync(path.join(outDir, `ui-${name}.png`), Buffer.from(r.data, "base64"));
}

await send("Runtime.enable");
await send("Log.enable");
await send("Page.enable");
await send("Page.navigate", { url: (base.endsWith("/") ? base + "legacy/" : base + "/legacy/") });
await sleep(2500);

for (const view of ["overview", "gis", "monitor", "missions", "ai", "orders", "mobile", "integrations", "report", "console"]) {
  await evaluate(`App.setView(${JSON.stringify(view)}); true`);
  await sleep(350);
  const len = await evaluate(`document.querySelector('main').innerText.length`);
  if (!len || len < 50) throw new Error(`${view} 页面内容为空`);
  await shot(view);
}

await evaluate(`App.setView('console'); true`);
await evaluate(`App.autoDemo()`);

const deadline = Date.now() + 120000;
let finalState = null;
while (Date.now() < deadline) {
  await sleep(1500);
  finalState = await evaluate(`(() => {
    const w = App.state.workOrders[0];
    return {
      view: App.view,
      auto: !!App.auto,
      wo: w ? { status: w.status, verifyPassed: w.verifyPassed, code: w.code } : null,
      defects: App.state.defects.length,
      missions: App.state.missions.map(m => ({ status: m.status, progress: m.progress, type: m.type })),
      recovered: App.state.kpi.recoveredKwh,
    };
  })()`);
  if (finalState.wo?.status === "已关闭" && finalState.view === "report") break;
}

await shot("auto-final");
if (errors.length) throw new Error("浏览器错误:\n" + [...new Set(errors)].join("\n"));
if (finalState?.wo?.status !== "已关闭") {
  throw new Error("自动巡演未关闭工单: " + JSON.stringify(finalState));
}
if (!(finalState.recovered > 0)) throw new Error("恢复电量未更新");

console.log("UI_SMOKE_OK", JSON.stringify(finalState));
ws.close();
process.exit(0);
