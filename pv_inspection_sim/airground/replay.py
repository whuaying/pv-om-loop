"""Offline HTML replay for an air-ground plan (standard library only).

Renders terrain extent, array polygons, roads, stops, vehicle legs, UAV
waypoints, screened alarms, and evidence outcomes on a canvas with a timeline
scrubber and playback-speed control. No network or third-party assets.
"""
from __future__ import annotations

import html
import json


def _point(obj, *keys):
    for key in keys:
        if key in obj:
            return obj[key]
    return None


def replay_data(scenario, plan):
    alarms = plan.get("screening", {}).get("alarms", [])
    alarm_assets = sorted({a["asset_id"] for a in alarms})
    evidence = {}
    for item in plan.get("evidence", []):
        # Latest attempt wins for display.
        prev = evidence.get(item["task_id"])
        if prev is None or int(item.get("attempt", 1)) >= int(prev.get("attempt", 1)):
            evidence[item["task_id"]] = {
                "attempt": int(item.get("attempt", 1)),
                "accepted": bool(item.get("accepted")),
                "reasons": list(item.get("reasons", [])),
            }
    for pid, pinfo in (plan.get("closed_loop", {}).get("parent_task_closure") or {}).items():
        if pid not in evidence:
            evidence[pid] = {
                "attempt": 1,
                "accepted": bool(pinfo.get("all_parts_accepted")),
                "reasons": [] if pinfo.get("all_parts_accepted") else ["split_parts_incomplete"],
                "split_subtask_ids": list(pinfo.get("sub_task_ids", [])),
            }
    vehicles = []
    for seg in plan.get("vehicle_segments", []):
        vehicles.append({
            "vehicle_id": seg.get("vehicle_id"), "stop_id": seg.get("stop_id"),
            "target_asset_id": seg.get("target_asset_id"),
            "start_s": seg.get("start_s"), "end_s": seg.get("end_s"),
            "polyline_xy_m": seg.get("polyline_xy_m", []),
        })
    sorties = []
    for s in plan.get("sorties", []):
        sorties.append({
            "mission_id": s.get("mission_id"), "uav_id": s.get("uav_id"),
            "asset_ids": s.get("asset_ids", []),
            "platform": s.get("platform"), "stop_id": s.get("stop_id"),
            "task_ids": s.get("task_ids", []), "attempt": s.get("attempt", 1),
            "start_time_s": s.get("start_time_s"), "end_s": s.get("end_s"),
            "inspection_altitude_m": s.get("inspection_altitude_m"),
            "waypoints": [{"x": w.get("x_m"), "y": w.get("y_m"), "z": w.get("z_m"),
                           "t": w.get("timestamp_s")} for w in s.get("waypoints", [])],
        })
    ground = [{"task_id": g.get("task_id"), "asset_id": g.get("asset_id"),
               "status": g.get("status"), "start_s": g.get("start_s"),
               "end_s": g.get("end_s")}
              for g in plan.get("ground_tasks", [])]
    return {
        "scenario_id": scenario.get("scenario_id"),
        "plan_id": plan.get("plan_id"),
        "plan_status": plan.get("plan_status"),
        "closure": plan.get("closed_loop", {}),
        "metrics": plan.get("metrics", {}),
        "assets": [{"asset_id": a["asset_id"], "polygon_xy_m": a["polygon_xy_m"],
                    "center_xy_m": a.get("center_xy_m")}
                   for a in scenario.get("assets", [])],
        "roads": [{"road_id": r["road_id"], "polyline_xy_m": r["polyline_xy_m"]}
                  for r in scenario.get("roads", [])],
        "stops": [{"stop_id": s["stop_id"], "asset_id": s["asset_id"],
                   "position_m": s["position_m"]} for s in scenario.get("stops", [])],
        "depot": scenario.get("depot"),
        "alarm_assets": alarm_assets,
        "alarms": alarms,
        "tasks": plan.get("tasks", []),
        "execution_tasks": plan.get("execution_tasks", plan.get("tasks", [])),
        "task_splits": plan.get("task_splits", []),
        "vehicles": vehicles,
        "sorties": sorties,
        "ground_tasks": ground,
        "evidence": evidence,
        "events": plan.get("events", []),
        "replan_event": plan.get("replan_event"),
    }


_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>__TITLE__</title>
<style>
 body{font-family:system-ui,Segoe UI,Arial,sans-serif;margin:16px;color:#17202a;background:#f7f9fb}
 h1{font-size:18px;margin:0 0 4px} .sub{color:#52606d;font-size:13px;margin-bottom:10px}
 #wrap{display:flex;gap:16px;flex-wrap:wrap} #map{background:#fff;border:1px solid #cbd5e1}
 #panel{flex:1;min-width:280px;max-width:420px;font-size:13px}
 .row{margin:8px 0} button{margin-right:6px;padding:5px 10px}
 input[type=range]{width:100%} canvas{display:block;max-width:100%;height:auto}
 #wrap>div:first-child{min-width:0;max-width:100%;flex:1 1 560px}
 .legend{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:4px}
 .legend span{white-space:nowrap}
 .k{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:-1px}
 table{border-collapse:collapse;width:100%} td,th{border-bottom:1px solid #e2e8f0;padding:3px 4px;text-align:left}
</style></head><body>
<h1>__TITLE__</h1>
<div class="sub">Synthetic air-ground replay &mdash; planned / executed / accepted evidence are shown separately. Not field data.</div>
<div id="wrap">
 <div><canvas id="map" width="900" height="675"></canvas>
 <div class="row"><button id="play">Play</button><button id="pause">Pause</button>
 <label>Speed <select id="speed"><option>0.5</option><option selected>1</option><option>2</option><option>5</option><option>20</option></select> s/s</label>
 <span id="clock"></span></div>
 <div class="row"><input id="time" type="range" min="0" max="1000" value="0"></div></div>
 <div id="panel">
  <div class="row"><b>Legend</b>
   <div class="legend">
    <span><i class="k" style="background:#94a3b8"></i>Road</span>
    <span><i class="k" style="background:#3b82f6"></i>Vehicle</span>
    <span><i class="k" style="background:#f97316"></i>UAV</span>
    <span><i class="k" style="background:#fecaca"></i>Screened alarm asset</span>
    <span><i class="k" style="background:#bbf7d0"></i>Accepted evidence asset</span>
   </div>
  </div>
  <div class="row" id="summary"></div>
  <div class="row"><b>Active at time</b><div id="active"></div></div>
  <div class="row"><b>Evidence (latest attempt)</b><table id="evtable"></table></div>
  <div class="row"><b>Rework / replan</b><div id="rework"></div></div>
 </div>
</div>
<script>
const DATA = __DATA__;
const cv=document.getElementById('map'), ctx=cv.getContext('2d');
let W=900,H=675, minX=0,minY=0,maxX=1600,maxY=1200;
function fit(){
  let pts=[]; DATA.assets.forEach(a=>a.polygon_xy_m.forEach(p=>pts.push(p)));
  DATA.roads.forEach(r=>r.polyline_xy_m.forEach(p=>pts.push(p)));
  if(pts.length){minX=Math.min(...pts.map(p=>p[0]));maxX=Math.max(...pts.map(p=>p[0]));
    minY=Math.min(...pts.map(p=>p[1]));maxY=Math.max(...pts.map(p=>p[1]));}
  const pad=40; minX-=pad;minY-=pad;maxX+=pad;maxY+=pad;
  const sc=Math.min(W/(maxX-minX),H/(maxY-minY)); cv._sc=sc;
}
function X(x){return (x-minX)*cv._sc;} function Y(y){return H-(y-minY)*cv._sc;}
function poly(pts){ if(!pts.length)return; ctx.beginPath(); pts.forEach((p,i)=> i?ctx.lineTo(X(p[0]),Y(p[1])):ctx.moveTo(X(p[0]),Y(p[1]))); ctx.stroke(); }
function interpPoly(pts,t0,t1,t){
  if(!pts.length||t<t0)return null; if(t>=t1)return pts[pts.length-1];
  let L=[0]; for(let i=1;i<pts.length;i++){const dx=pts[i][0]-pts[i-1][0],dy=pts[i][1]-pts[i-1][1];L.push(L[i-1]+Math.hypot(dx,dy));}
  const total=L[L.length-1]||1, d=total*((t-t0)/Math.max(1e-9,(t1-t0)));
  for(let i=1;i<pts.length;i++){ if(L[i]>=d){const f=(d-L[i-1])/Math.max(1e-9,(L[i]-L[i-1])); return [pts[i-1][0]+f*(pts[i][0]-pts[i-1][0]),pts[i-1][1]+f*(pts[i][1]-pts[i-1][1])];}}
  return pts[pts.length-1];
}
function interpWps(wps,t){
  if(!wps.length||t<wps[0].t)return null;
  for(let i=1;i<wps.length;i++){ if(wps[i].t>=t){const a=wps[i-1],b=wps[i];const f=(t-a.t)/Math.max(1e-9,(b.t-a.t));return [a.x+f*(b.x-a.x),a.y+f*(b.y-a.y)];}}
  const l=wps[wps.length-1]; return [l.x,l.y];
}
const assets=new Map(DATA.assets.map(a=>[a.asset_id,a]));
const acceptedAssets=new Set();
Object.entries(DATA.evidence).forEach(([tid,e])=>{ if(e.accepted){const task=DATA.tasks.find(x=>x.task_id===tid); if(task&&task.asset_ids) task.asset_ids.forEach(a=>acceptedAssets.add(a));}});
function draw(t){
  ctx.clearRect(0,0,W,H); ctx.fillStyle='#ffffff'; ctx.fillRect(0,0,W,H);
  // arrays
  DATA.assets.forEach(a=>{
    ctx.beginPath(); a.polygon_xy_m.forEach((p,i)=> i?ctx.lineTo(X(p[0]),Y(p[1])):ctx.moveTo(X(p[0]),Y(p[1]))); ctx.closePath();
    ctx.fillStyle = DATA.alarm_assets.includes(a.asset_id)?'#fecaca':(acceptedAssets.has(a.asset_id)?'#bbf7d0':'#e2e8f0');
    ctx.fill(); ctx.strokeStyle='#64748b'; ctx.stroke();
    const c=a.center_xy_m||a.polygon_xy_m[0]; ctx.fillStyle='#0f172a'; ctx.font='11px sans-serif'; ctx.fillText(a.asset_id,X(c[0])-10,Y(c[1])+4);
  });
  // roads
  ctx.strokeStyle='#94a3b8'; ctx.lineWidth=2; DATA.roads.forEach(r=>poly(r.polyline_xy_m));
  // stops
  ctx.fillStyle='#111827'; DATA.stops.forEach(s=>{ctx.beginPath();ctx.arc(X(s.position_m[0]),Y(s.position_m[1]),3,0,7);ctx.fill();});
  if(DATA.depot){const p=DATA.depot.position_m;ctx.fillStyle='#7c3aed';ctx.fillRect(X(p[0])-5,Y(p[1])-5,10,10);ctx.fillText('depot',X(p[0])+7,Y(p[1]));}
  // travelled vehicle legs faint + current position
  let active=[];
  DATA.vehicles.forEach(v=>{
    if(t>=v.start_s){ctx.strokeStyle='rgba(59,130,246,.35)';ctx.lineWidth=2;poly(v.polyline_xy_m.filter((_,i)=>true));}
    const p=interpPoly(v.polyline_xy_m,v.start_s,v.end_s,t);
    if(p){ctx.fillStyle='#2563eb';ctx.beginPath();ctx.arc(X(p[0]),Y(p[1]),6,0,7);ctx.fill();
      if(t>=v.start_s&&t<=v.end_s)active.push('Vehicle '+v.vehicle_id+' -> '+(v.target_asset_id||v.stop_id));}
  });
  // uav paths faint + current
  DATA.sorties.forEach(s=>{
    if(t>=s.start_time_s){ctx.strokeStyle='rgba(249,115,22,.35)';ctx.lineWidth=1.5;ctx.beginPath();
      s.waypoints.forEach((w,i)=> i?ctx.lineTo(X(w.x),Y(w.y)):ctx.moveTo(X(w.x),Y(w.y)));ctx.stroke();}
    if(t>=s.start_time_s&&t<=s.end_s){const p=interpWps(s.waypoints,t);
      if(p){ctx.fillStyle='#ea580c';ctx.beginPath();ctx.arc(X(p[0]),Y(p[1]),6,0,7);ctx.fill();}
      active.push('UAV '+s.uav_id+' ('+s.platform+', attempt '+s.attempt+'): '+s.task_ids.join(','));}
  });
  document.getElementById('clock').textContent='t = '+Math.round(t)+' s';
  document.getElementById('active').innerHTML=active.length?active.map(a=>'<div>'+a+'</div>').join(''):'<div>none</div>';
}
let maxT=0; DATA.vehicles.forEach(v=>maxT=Math.max(maxT,v.end_s||0)); DATA.sorties.forEach(s=>maxT=Math.max(maxT,s.end_s||0));
DATA.ground_tasks.forEach(g=>{if(g.end_s)maxT=Math.max(maxT,g.end_s);});
const slider=document.getElementById('time'); slider.max=maxT||1;
let playing=false,last=null,cur=0;
function frame(ts){ if(!playing)return; if(last===null)last=ts; const dt=(ts-last)/1000; last=ts;
  cur=Math.min(maxT,cur+dt*parseFloat(document.getElementById('speed').value)); slider.value=cur; draw(cur);
  if(cur<maxT)requestAnimationFrame(frame); else playing=false; }
document.getElementById('play').onclick=()=>{playing=true;last=null;requestAnimationFrame(frame);};
document.getElementById('pause').onclick=()=>{playing=false;};
slider.oninput=()=>{cur=parseFloat(slider.value);draw(cur);};
fit(); draw(0);
document.getElementById('summary').innerHTML =
  '<b>Plan</b> '+DATA.plan_id+' ('+DATA.plan_status+')<br>Closure: '+(DATA.closure.closure_status||'-')+
  '<br>Sorties: '+DATA.sorties.length+' &nbsp; Alarm assets: '+DATA.alarm_assets.join(', ')+
  '<br>Makespan: '+(DATA.metrics.makespan_s||'-')+' s &nbsp; Flight: '+(DATA.metrics.flight_distance_m||'-')+' m';
document.getElementById('evtable').innerHTML='<tr><th>Task</th><th>Attempt</th><th>Accepted</th><th>Reasons</th></tr>'+
  Object.entries(DATA.evidence).map(([tid,e])=>'<tr><td>'+tid+'</td><td>'+e.attempt+'</td><td>'+(e.accepted?'yes':'no')+'</td><td>'+e.reasons.join(', ')+'</td></tr>').join('');
document.getElementById('rework').textContent = DATA.replan_event?('Replan event: '+JSON.stringify(DATA.replan_event)):'No replan event in this plan.';
</script></body></html>
"""


def render_replay_html(scenario, plan, title=None):
    title = title or f"Air-ground replay — {plan.get('plan_id', 'plan')}"
    payload = json.dumps(replay_data(scenario, plan), allow_nan=False).replace("<", "\\u003c")
    return (_TEMPLATE.replace("__TITLE__", html.escape(title))
            .replace("__DATA__", payload))


def write_replay(path, scenario, plan, title=None):
    text = render_replay_html(scenario, plan, title=title)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path
