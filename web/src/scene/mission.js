import { pose } from './geometry.js'

// All six-array views use the same server progress. The fallback is explicitly schematic.
export function missionRoute(m,site) {
  if (!['inspect','verify'].includes(m.type) || !site) return null
  const droneId = m.droneId || ({'1':'U01','2':'U02'})[m.drone?.[0]]
  const dock = site.fleet?.find(d=>d.id===droneId)?.dock
  if (!dock) return null
  if (m.flightRoute?.points?.length && m.flightRoute.droneId===droneId) return m.flightRoute
  const areas = [...new Set(m.target?.match(/A\d{2}/g)||[])].map(id=>site.arrays.find(a=>a.id===id))
  if (!areas.length || areas.some(a=>!a)) return null
  const nodes=[dock,[dock[0],dock[1],dock[2]+35]]
  for(const a of areas) {
    const [x,y,z]=a.center,[w,h]=a.sizeM
    for(let i=0;i<3;i++){
      const dy=y+(i-1)*h*.32,dx=(i%2?-1:1)*w*.4
      nodes.push([x-dx,dy,z+35],[x+dx,dy,z+35])
    }
  }
  nodes.push(nodes[1],dock)
  let t=0
  const points=nodes.map((enu,i)=>{
    if(i)t+=Math.hypot(...enu.map((v,j)=>v-nodes[i-1][j]))/(i===1||i===nodes.length-1?4:10)
    return {enu,tSec:t}
  })
  return {jobId:m.id,arrayId:areas[0].id,droneId,startSec:0,endSec:t,points,schematic:true}
}

export function missionFlights(missions,site) {
  const out=[]
  for(const m of missions||[]) {
    if (m.status!=='飞行中') continue
    const r=missionRoute(m,site)
    if(!r)continue
    const progress=Math.min(100,Math.max(0,Number(m.progress)||0))
    const t=r.startSec+(r.endSec-r.startSec)*progress/100
    const p=pose(r,t), prev=pose(r,Math.max(r.startSec,t-.1))
    const dz=p.enu[2]-prev.enu[2]
    const phase=m.weatherHold?'气象暂缓':Math.abs(dz)>.01?(dz>0?'爬升':'下降'):
      Math.hypot(p.enu[0]-prev.enu[0],p.enu[1]-prev.enu[1])<.0001?'悬停':'航行'
    out.push({...p,active:true,mission:m,droneId:r.droneId,arrayId:r.arrayId,route:r,progress,
      phase,prevE:prev.enu[0],prevN:prev.enu[1],t})
  }
  return out
}

