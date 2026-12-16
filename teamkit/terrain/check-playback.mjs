// 用 B 组现有播放器校验主站排程的回放时间和轴向。参数为 demo --export 的目录。
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pose } from "../scene/player.mjs";

const dir = process.argv[2];
if (!dir) throw Error("请给出 demo --export 的目录");
const read = name => JSON.parse(readFileSync(join(dir, name + ".json"), "utf8")).data;
const context = read("context");
const docks = new Map(context.site.fleet.map(d => [d.id, d.dock]));
const near = (a, b) => assert.ok(a.every((v, i) => Math.abs(v - b[i]) < 1e-6), `${a} != ${b}`);

for (const name of ["dual", "single", "none"]) {
  const plan = read(name);
  assert.equal(plan.siteRevision, context.siteRevision);
  assert.equal(plan.routes.length, name === "none" ? 0 : 6);
  assert.equal(plan.pending.length + plan.routes.length, 6);
  const free = new Map();
  for (const r of plan.routes) {
    assert.equal(r.startSec, free.get(r.droneId) ?? 0);
    free.set(r.droneId, r.endSec);
    near(pose(r, r.startSec).enu, docks.get(r.droneId));
    near(pose(r, r.endSec).enu, docks.get(r.droneId));
    r.points.forEach((p, i) => {
      const sample = pose(r, r.startSec + p.tSec);
      const [east, north, up] = p.enu;
      near(sample.enu, p.enu);
      near(sample.xyz, [east, up, -north]);
      if (i) {
        const a = r.points[i - 1];
        const mid = pose(r, r.startSec + (a.tSec + p.tSec) / 2);
        near(mid.enu, p.enu.map((v, k) => (v + a.enu[k]) / 2));
      }
    });
  }
  assert.equal(Math.max(0, ...free.values()), plan.makespanSec);
  console.log(name, plan.routes.length, "routes,", plan.makespanSec, "s, playback OK");
}
