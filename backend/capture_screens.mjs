// 生成 README / 路演材料用的界面截图。
// 前置：演示服务已在运行，Chrome 以 --remote-debugging-port=9222 启动并打开演示地址。
// 旧版原生前端（/legacy/）的 README 截图。用法：node backend/capture_screens.mjs http://127.0.0.1:8000
import fs from "node:fs";
import path from "node:path";

const base = process.argv[2] || "http://127.0.0.1:8000";
const outDir = path.resolve("docs", "screenshots");
fs.mkdirSync(outDir, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const VIEWS = [
  ["overview", "01-overview.png"],
  ["lab", "02-schedule-lab.png", "Lab.values = {}; App.render(); true"],
  ["pilot", "03-data-feed.png", "Pilot.run('sample'); true"],
  ["gis", "04-gis-twin.png"],
  ["ai", "05-ai-diagnosis.png"],
  ["integrations", "06-integration-hub.png"],
  ["mobile", "07-mobile-ops.png"],
  ["report", "08-report.png"],
];

async function getTarget() {
  for (let i = 0; i < 40; i++) {
    try {
      const res = await fetch("http://127.0.0.1:9222/json/list");
      const list = await res.json();
      const page =
        list.find((x) => x.type === "page" && x.url.includes("127.0.0.1:8000")) ||
        list.find((x) => x.type === "page");
      if (page?.webSocketDebuggerUrl) return page;
    } catch {}
    await sleep(500);
  }
  throw new Error("Chrome DevTools 未就绪，请先以 --remote-debugging-port=9222 启动 Chrome");
}

const target = await getTarget();
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  ws.addEventListener("open", resolve, { once: true });
  ws.addEventListener("error", reject, { once: true });
});

let msgId = 0;
const pending = new Map();
ws.addEventListener("message", (event) => {
  const msg = JSON.parse(event.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(JSON.stringify(msg.error)));
    else resolve(msg.result);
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
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
}

async function shot(file) {
  const r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  fs.writeFileSync(path.join(outDir, file), Buffer.from(r.data, "base64"));
  console.log("saved", file);
}

await send("Runtime.enable");
await send("Page.enable");
// 桌面宽屏 + 2 倍像素密度，保证 README 中清晰
await send("Emulation.setDeviceMetricsOverride", {
  width: 1440,
  height: 900,
  deviceScaleFactor: 2,
  mobile: false,
});
await send("Page.navigate", { url: (base.endsWith("/") ? base + "legacy/" : base + "/legacy/") });
await sleep(3000);

// 先跑一遍完整闭环，让报告页有真实数据
await evaluate(`App.setView('console'); true`);
await evaluate(`App.autoDemo(); true`);
const deadline = Date.now() + 150000;
let closed = false;
while (Date.now() < deadline) {
  await sleep(1500);
  closed = await evaluate(`(() => {
    const w = App.state.workOrders[0];
    return !!(w && w.status === '已关闭');
  })()`);
  if (closed) break;
}
if (!closed) throw new Error("自动闭环未在超时内完成，截图可能不完整");

// 自动巡演收尾仍会切页，等它彻底停下再逐页截图
await sleep(5000);
await evaluate(`if (App.auto) { App.stopAuto && App.stopAuto(); } true`);
await sleep(1000);

for (const [view, file, prep] of VIEWS) {
  for (let i = 0; i < 3; i++) {
    await evaluate(`App.setView(${JSON.stringify(view)}); true`);
    await sleep(800);
    const cur = await evaluate(`App.view`);
    if (cur === view) break;
  }
  const cur = await evaluate(`App.view`);
  if (cur !== view) throw new Error(`切页失败：期望 ${view}，实际 ${cur}`);
  if (prep) {
    await evaluate(prep);
    await sleep(1200);
  }
  await sleep(400);
  await shot(file);
}

await send("Emulation.clearDeviceMetricsOverride");
ws.close();
console.log("SCREENS_OK", outDir);
process.exit(0);
