// B 组。elapsedSec 从计划起点开始计时，轨迹点 tSec 相对本架次。
export function pose(route, elapsedSec) {
  const t = Math.max(0, Math.min(elapsedSec,route.endSec)-route.startSec);
  const i = route.points.findIndex(p=>p.tSec >= t);
  const b = route.points[i], a = route.points[Math.max(0,i-1)];
  const k = i===0 ? 0 : (t-a.tSec)/(b.tSec-a.tSec);
  const enu = a.enu.map((v,j)=>v+k*(b.enu[j]-v));
  return {enu,xyz:[enu[0],enu[2],-enu[1]]};
}
