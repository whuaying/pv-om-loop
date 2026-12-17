// The scenario owns its clock. Host data never moves an aircraft or approves an action.
const embedded=window.parent!==window, online=/^https?:$/.test(location.protocol)
const key='pvom:007:v49:20261128', sceneId='007'
let suspended=false, env=null, envMode='day', lastSaved=0, lastPayload='', panel='', refreshBusy=false
const send=(kind,extra={})=>{if(embedded&&online)window.parent.postMessage({schema:1,sceneId,kind,...extra},location.origin)}
const clean=value=>String(value??'—').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]))
const cnTime=v=>{const d=new Date(v);return Number.isFinite(+d)?d.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'—'}
function statusOf(s,w){
 return {sceneId,caseId:D.case_id,planId:D.plan_id,id:selected,missionId:s?.mission_id||null,attempt:s?.attempt||null,
  clock:fmt(current),t:current,phase:$('phase').textContent,position:w?[w.x,w.y,w.z]:null,view,thermal,envMode,rate:$('rate').value,playing}
}
function publishState(s,w,force=false){
 if(LIVE)return
 const time=performance.now()
 if(!force && playing && time-lastSaved<250)return
 const state=statusOf(s,w),value=JSON.stringify(state)
 if(value===lastPayload&&!force)return
 lastPayload=value;lastSaved=time
 try{sessionStorage.setItem(key,value)}catch{}
 send('state',{state})
}
function restore(state){
 if(LIVE)return
 if(!state||state.sceneId!==sceneId||!Object.hasOwn(CASES,state.caseId)||!Number.isFinite(state.t)||!ids.includes(state.id)||!cameras.includes(state.view))return
 load(state.caseId);selected=state.id;move(state.t);view=state.view;thermal=!!state.thermal
 if(['1×','4×','12×','60×'].includes(state.rate))$('rate').value=state.rate
 if(['day','cloud','dust','rain','snow','night','api'].includes(state.envMode))envMode=state.envMode
 playing=false;dirty=true
}
try{
 const resume=new URLSearchParams(location.hash.slice(1)).get('resume')
 restore(JSON.parse(resume||sessionStorage.getItem(key)))
 if(resume&&online)history.replaceState(null,'',location.pathname+location.search)
}catch{}
function freeze(){
 if(LIVE)return
 const s=focus();publishState(s,s?waypoint(s,current):null,true)
}
window.addEventListener('pagehide',freeze)
document.addEventListener('visibilitychange',()=>{if(document.hidden)freeze();prior=performance.now()})
function setEnv(data){
 env=data?.schema===1&&data.sceneId===sceneId?data:null;refreshBusy=false
 if((!env?.siteMatch||env.advisory==='待核')&&envMode==='api')envMode='day'
 const m=env?.current
 txt('weather',m?env.source+' · '+m.temperature+'°C / '+m.windSpeed+' m/s':env?'站点不符 · 已隔离':'环境 · 离线仿真')
 if($('detail').open&&panel==='environment')environmentPanel()
 dirty=true
}
async function refresh(force=false){
 if(refreshBusy)return
 if(!online){setEnv(null);return}
 refreshBusy=true
 if(embedded){send('refresh');setTimeout(()=>{if(refreshBusy)setEnv(null)},25000);return}
 try{
  const response=await fetch('/api/command/environment'+(force?'?refresh=1':''),{cache:'no-store',signal:AbortSignal.timeout(24000)})
  setEnv(response.ok?(await response.json()).data:null)
 }catch{setEnv(null)}
}
if(embedded){
 document.body.classList.add('embedded');txt('full','切换全屏')
 $('full').onclick=()=>send('fullscreen')
 addEventListener('message',e=>{
  const m=e.data
  if(e.source!==parent||e.origin!==location.origin||m?.schema!==1||m.sceneId!==sceneId)return
  if(m.kind==='environment')setEnv(m.data)
  if(m.kind==='live')setLive(m.data)
  if(m.kind==='visibility'){suspended=!m.visible;prior=performance.now();if(suspended)freeze();else dirty=true}
  if(m.kind==='restore')restore(m.state)
 })
 addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('detail').open)send('exit')})
 send('ready')
}else if(online){refresh();setInterval(()=>{if(!document.hidden)refresh()},60000)}
else setEnv(null)
const skies={
 day:{name:'日间',sun:1,vis:24,wind:3,dir:305},
 cloud:{name:'云影',sun:.34,vis:13,wind:5,dir:290},
 dust:{name:'沙尘',sun:.28,vis:1.2,wind:12,dir:315},
 rain:{name:'降雨',sun:.27,vis:4,wind:4,dir:255},
 snow:{name:'降雪',sun:.36,vis:3,wind:2,dir:30},
 night:{name:'夜间',sun:0,vis:18,wind:2,dir:30}
}
function conditions(){
 const m=env?.current
 if(envMode!=='api'||!m)return skies[envMode]||skies.day
 const code=Number(m.code)
 const kind=code===30?'dust':code>=71&&code<=77||code===85||code===86?'snow':m.precipRateMmH>0?'rain':'day'
 return {name:m.condition||'—',kind,sun:Math.max(0,Math.min(1,m.irradiance/580)),vis:m.visibilityKm??15,wind:m.windSpeed||0,dir:m.windDirDeg??0}
}
function applyLighting(mode,w){
 const a=conditions(),kind=a.kind||envMode,local=mode==='follow'
 daylight.target.position.copy(local?xy(w):new T.Vector3(2400,0,-3500))
 const v=new T.Vector3(-280,390,210)
 if(envMode==='api'&&env?.current?.tsUtc){
   const stamp=new Date(env.current.tsUtc),rad=Math.PI/180,lat=40.656908*rad
   const n=(stamp-Date.UTC(stamp.getUTCFullYear(),0,0))/86400000
   const b=2*Math.PI*(n-81)/364,delta=23.45*rad*Math.sin(2*Math.PI*(284+n)/365)
   const eot=9.87*Math.sin(2*b)-7.53*Math.cos(b)-1.5*Math.sin(b)
   const hour=rad*(15*(stamp.getUTCHours()+stamp.getUTCMinutes()/60-12)+107.677878+eot/4)
   v.set(-Math.cos(delta)*Math.sin(hour),Math.sin(lat)*Math.sin(delta)+Math.cos(lat)*Math.cos(delta)*Math.cos(hour),
     Math.sin(lat)*Math.cos(delta)*Math.cos(hour)-Math.cos(lat)*Math.sin(delta)).multiplyScalar(510)
   if(v.y<=0)a.sun=0
 }
 daylight.position.copy(daylight.target.position).add(v)
 daylight.intensity=2.32*a.sun
 scene3d.children.forEach(o=>{if(o.isHemisphereLight)o.intensity=.21+.74*Math.min(1,a.sun*3);if(o.isAmbientLight)o.intensity=.07+.17*a.sun})
 scene3d.fog.color.setHex(kind==='dust'?0xc59d67:a.sun===0?0x12233f:0xb9cad4)
 scene3d.fog.density=(mode==='all'?.000035:.00009)*Math.min(11,24/Math.max(.4,a.vis))
 rgbBg.setHex(a.sun===0?0x0b172b:kind==='dust'?0x78604c:0x1a2b38)
}
function skyOverlay(w){
 if(LIVE){
  const wx=LIVE.weather||{};
  txt('wxTag','闭环实时 · '+(wx.condition||'模拟气象')+(wx.windSpeed!=null?' · 风 '+wx.windSpeed+' m/s':'')+(wx.hold?' · 气象暂缓':''));
  return
 }
 const a=conditions(),kind=a.kind||envMode,W=ink.width,H=ink.height
 const mode=envMode==='api'&&env?.current?env.source+' · '+cnTime(env.current.tsUtc):'情景模拟'
 txt('wxTag',envMode==='day'?(D.case_id==='stage0_filter'?'云影与限电 · 注入演练':'') : mode+' / '+a.name+' · '+a.wind+' m/s')
 if(lastMode!=='follow'&&lastMode!=='all')return
 hud.save()
 if(kind==='cloud'){
   const x=W*(.5+.45*Math.sin(current*.028)),z=hud.createRadialGradient(x,H*.5,10,x,H*.5,W*.53)
   z.addColorStop(0,'#12233185');z.addColorStop(1,'#12233100');hud.fillStyle=z;hud.fillRect(0,0,W,H)
 }
 if(['rain','snow','dust'].includes(kind)){
   const wind=-Math.sin(a.dir*Math.PI/180)*a.wind,fall=kind==='snow'?34:kind==='rain'?340:7
   hud.strokeStyle=kind==='dust'?'#e7be8577':'#eff8ff96';hud.lineWidth=kind==='snow'?2:1
   hud.beginPath()
   for(let i=0;i<205;i++){
    const x=((Math.sin(i*30.261)*53147+wind*current*3)%W+W)%W
    const y=((Math.cos(i*72.31)*33775+fall*current*(1+i%9/13))%H+H)%H
    hud.moveTo(x,y);hud.lineTo(x+wind*.5,y+fall*.035)
   }
   hud.stroke()
 }
 hud.restore()
}
function openPanel(id,title,html){
 panel=id
 if($('detail').open){txt('title',title);$('content').innerHTML=html}
 else modal(title,html)
}
$('detail').addEventListener('close',()=>panel='')
function environmentPanel(){
 const m=env?.current,q=env?.observed,air=env?.air,r=env?.remote,op=env?.windows||[]
 const choices=Object.entries(skies).map(([k,a])=>'<button data-sky="'+k+'" class="'+(envMode===k?'active':'')+'">'+a.name+'</button>').join('')
 let html='<div class="bar">'+choices+(m&&env.advisory!=='待核'?'<button data-sky="api" class="'+(envMode==='api'?'active':'')+'">主站环境</button>':'')+'</div>'
 html+='<p class="source">气象只改变场景与窗口提示。历史航迹按原计划回放，不向飞控下发。</p>'
 if(m){
 html+='<hr><h3>'+clean(env.source)+'　'+cnTime(m.tsUtc)+' 北京时　·　'+clean(env.advisory)+'</h3>'
 html+='<p>'+clean(m.condition)+'　'+clean(m.temperature)+' °C　风 '+clean(m.windSpeed)+' m/s　阵风 '+clean(m.gustMs)+' m/s<br>能见度 '+clean(m.visibilityKm)+' km　辐照 '+clean(m.irradiance)+' W/m²　降水 '+clean(m.precipRateMmH)+' mm/h</p>'
 html+='<span class="gold">'+clean(env.reasons.join(' · '))+'</span>'
 if(op.length)html+='<h3>未来 24 小时 · 作业参考</h3><div id="windows">'+op.map((p,i)=>'<button data-hour="'+i+'" class="'+(p.flightOk?'':'hold')+'">'+p.local.slice(-5,-3)+(p.flightOk?' ·':' ×')+'</button>').join('')+'</div><div id="slot" class="source">× 暂缓　· 待确认　点击小时查看清洗条件</div>'
 html+='<hr><h3>区域参考</h3><p>'+(q?'和风 '+cnTime(q.obsTime)+' · '+clean(q.condition)+' '+clean(q.temperatureC)+' °C　'+clean(q.windDir)+' '+clean(q.windSpeedMs)+' m/s':'和风 · 无可用同期观测')+'</p>'
 html+='<p>'+(air?'CAMS '+cnTime(air.ts.endsWith('Z')?air.ts:air.ts+'Z')+' · PM10 '+clean(air.pm10)+'　PM2.5 '+clean(air.pm2_5)+'　沙尘 '+clean(air.dust)+' μg/m³':'空气质量 · 暂无有效区域数据')+'</p>'
 if(air&&env.airHours.length>1)html+='<canvas id="aqplot" width="880" height="150" style="width:100%"></canvas><small>24 小时模式序列 · 青色 PM10 / 琥珀色沙尘　μg/m³</small>'
 }else html+='<p>'+(env?'请求位置不属于 007，禁止叠加。':'未连接主站，使用独立模拟情景。')+'</p>'
 if(env)html+='<p class="source">NDVI　'+clean(r?.overlayReason||'未绑定 007 资产')+'　'+cnTime(r?.datetime)+'<br>高德 '+clean(env.services.amap)+' · 天地图 '+clean(env.services.tianditu)+' · CDSE '+clean(env.services.cdse)+'<br>Open-Meteo / ECMWF / CAMS 全球模式 · CC BY 4.0 · 和风天气</p>'
 if(online)html+='<button id="refreshEnv">刷新区域数据</button>'
 openPanel('environment','环境与作业窗口',html)
 if($('aqplot')){
  const c=$('aqplot').getContext('2d'),hs=env.airHours,max=Math.max(1,...hs.flatMap(h=>[h.pm10||0,h.dust||0]))
  c.font='18px Segoe UI';c.fillStyle='#adbdcb';c.fillText(max.toFixed(0),1,18);c.fillText('0',10,119)
  for(const [k,col] of [['pm10','#66e5d1'],['dust','#ffca77']])path(c,hs.map((h,i)=>h[k]==null?null:[55+800*i/(hs.length-1),118-h[k]*102/max]),col,3)
  for(let i of [0,Math.floor(hs.length/2),hs.length-1])c.fillText(cnTime(hs[i].ts.endsWith('Z')?hs[i].ts:hs[i].ts+'Z').slice(-5),35+800*i/(hs.length-1),146)
 }
}
$('weather').onclick=environmentPanel
function evidencePanel(){
 const hist=D.history.filter(h=>h.captured_s<=current)
 const rows=D.events.map((e,i)=>'<button class="event '+(current>=e.timestamp_s?'active':'')+'" data-ev="'+i+'"><b>'+fmt(e.timestamp_s)+'　'+({vehicle_arrived:'车辆到达',takeoff:'起飞',landed:'降落',vehicle_recovered:'收车',replan:'驳回重排',sortie_interrupted:'中断'}[e.event]||clean(e.event))+'</b><span>'+clean(e.uav_id||e.vehicle_id||'')+'　'+clean(e.target_asset_id||e.stop_id||'')+'</span></button>').join('')
 const list=hist.map(h=>'<tr><td>'+clean(h.task_id)+'</td><td>'+h.attempt+'</td><td>'+(h.rejected_at_s!=null&&current>=h.rejected_at_s?'已驳回':'模拟采信')+'</td></tr>').join('')
 openPanel('evidence','任务证据 · '+fmt(current),'<p>'+clean($('evidence').textContent)+'　'+(D.case_id==='road_block'?'地检缺项 · 需人工复核':D.sorties.length?'待人工复核':'拦截 3 帧 · 未派飞')+'</p><p class="source">007 区域疑点 · 板面目标由几何网格合成。无实测板号和相机覆盖率。</p>'+
 (list?'<table><tr><th>任务</th><th>尝试</th><th>记录</th></tr>'+list+'</table>':'')+'<h3>计划与事件 · 点击定位</h3>'+rows+
 '<hr><small>模型 007 · Sentinel-2 / Copernicus DEM　原始工作台保留机队并看与配置导出</small>'+(online?'<p><a style="color:#66e5d1" href="/sim/real-station" target="_blank" rel="noopener">原版多机监看（独立时钟） ↗</a></p>':''))
}
$('evidenceBtn').onclick=evidencePanel
$('content').onclick=e=>{
 const b=e.target.closest('button');if(!b)return
 if(b.dataset.sky){envMode=b.dataset.sky;dirty=true;$('detail').close()}
 if(b.dataset.ev!=null){const a=D.events[+b.dataset.ev];if(ids.includes(a.uav_id))selected=a.uav_id;jump(a.timestamp_s);$('detail').close()}
 if(b.dataset.hour!=null){const h=env.windows[+b.dataset.hour];txt('slot',h.local+'　飞行 '+(h.flightOk?'待确认':'暂缓')+'　清洗 '+(h.cleaningOk?'待确认':'暂缓'))}
 if(b.id==='refreshEnv'){b.disabled=true;b.textContent='正在刷新…';refresh(true)}
}

