import {layers} from "./gis/layers.mjs";
import {pose} from "./scene/player.mjs";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
const read = file=>JSON.parse(readFileSync(new URL("./examples/"+file+".json",import.meta.url),"utf8")).data;
const c=read("context"), plan=read("plan");
c.remote.geoJson.features.reverse();
for (const {array,feature} of layers(c)) assert.equal(array.id,feature.properties.arrayId);
for (const r of plan.routes) {
  const [x,y] = c.site.arrays.find(a=>a.id===r.arrayId).center;
  assert.deepEqual(pose(r,r.startSec+30).xyz,[x,30,-y]);
  assert.deepEqual(pose(r,r.endSec).enu,r.points[0].enu);
  assert.equal(pose(r,r.startSec+2.5).enu[2],15);
}
console.log("GIS ID、三维轴向、插值和返航样例通过");
