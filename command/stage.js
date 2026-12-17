const $=id=>document.getElementById(id),txt=(id,v)=>$(id).textContent=v;
let D=CASES.baseline, SITE_W=5070,SITE_H=6690,Z0=D.vertical_origin_m,dirty=true,current=400,view='follow',selected='V01-U01',playing=false,thermal=false,tour=null,prior=0;
let LIVE=null,liveBase=null;
const orbitCanvas=$('scene'),ink=$('ink'),satellite=new Image(),ctx=orbitCanvas.getContext('2d'),hud=ink.getContext('2d'),mini=$('minimap').getContext('2d'),sensor=$('sensor').getContext('2d'),T=window.THREE;
satellite.onload=()=>dirty=true;satellite.src=SAT;
/*ENGINE*/
const LIVE_MAP={U01:'V01-U01',U02:'V02-U01'};
const LIVE_ASSET={A01:'BLK-SW',A02:'BLK-CM',A03:'BLK-NC-S',A04:'BLK-NW',A05:'BLK-NC-N',A06:'BLK-NE'};
const LIVE_DEPOT=[3128.9,1677.7];
function liveAsset(target){
 const key=String(target||'').split(/[\/,+\s]/)[0];
 return LIVE_ASSET[key]||'BLK-CM';
}
function liveRoute(target){
 const aid=liveAsset(target),a=(liveBase.assets.find(x=>x.asset_id===aid)||liveBase.assets[0]);
 const ps=a.polygon_xy_m,xs=ps.map(p=>p[0]),ys=ps.map(p=>p[1]);
 const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
 const cx=(x0+x1)/2,cy=(y0+y1)/2,w=(x1-x0),h=(y1-y0);
 const mx=cx-w*.3,my=cy+h*.24,Mx=cx+w*.3,My=cy-h*.24;
 return [LIVE_DEPOT,[(LIVE_DEPOT[0]+cx)/2,(LIVE_DEPOT[1]+cy)/2],[mx,my],[Mx,my],[Mx,My],[mx,My],[mx,my],[cx,cy],LIVE_DEPOT];
}
function liveResample(route,n){
 const seg=[];let total=0;
 for(let i=1;i<route.length;i++){const d=Math.hypot(route[i][0]-route[i-1][0],route[i][1]-route[i-1][1]);seg.push(d);total+=d}
 if(total<1)return route.slice();
 const out=[];const steps=Math.max(40,Math.min(180,n||140));
 for(let k=0;k<=steps;k++){
  const d=total*k/steps;let acc=0,i=0;
  while(i<seg.length-1&&acc+seg[i]<d){acc+=seg[i];i++}
  const f=seg[i]>0?Math.max(0,Math.min(1,(d-acc)/seg[i])):0;
  out.push([route[i][0]+(route[i+1][0]-route[i][0])*f,route[i][1]+(route[i+1][1]-route[i][1])*f]);
 }
 return out;
}
function liveSortie(d){
 const route=liveResample(liveRoute(d.target),140),n=route.length-1;
 const prog=Math.max(0,Math.min(100,Number(d.progress)||0)),f=prog/100;
 const at=k=>{
  const pt=route[Math.round(k*n)];
  let t;
  if(f<=1e-6)t=100+100*k;else if(f>=1-1e-6)t=100*k;else if(k<=f)t=100*k/f;else t=100+100*(k-f)/(1-f);
  const low=k<.06||k>.94;
  return {x:pt[0],y:pt[1],z:terrainAt(pt[0],pt[1])+(low?18:38),t};
 };
 const wp=[];
 for(let k=0;k<=n;k++){if(f>1e-6&&f<1-1e-6&&Math.abs(k/n-f)<1e-9)continue;wp.push(at(k/n))}
 const idx=f*n,i0=Math.min(n-1,Math.floor(idx)),fr=idx-i0;
 const live=[route[i0][0]+(route[i0+1][0]-route[i0][0])*fr,route[i0][1]+(route[i0+1][1]-route[i0][1])*fr];
 wp.push({x:live[0],y:live[1],z:terrainAt(live[0],live[1])+38,t:100});
 wp.sort((a,b)=>a.t-b.t);
 return {mission_id:d.missionId||('LIVE-'+d.id),uav_id:d.vid||LIVE_MAP[d.id]||'V01-U01',asset_ids:[liveAsset(d.target)],platform:'multirotor',stop_id:'STOP-'+liveAsset(d.target),task_ids:[d.target],attempt:1,start_time_s:0,end_s:200,inspection_altitude_m:38,waypoints:wp,executed:true,bundling_mode:'闭环实时',liveStatus:d.status,liveHold:d.hold||''};
}
function setLive(data){
 if(!data||data.schema!==1||data.enabled===false){
  if(LIVE){LIVE=null;document.body.classList.remove('live');txt('simChip','007 · 仿真回放');$('cases').disabled=false;$('guide').disabled=false;D=CASES.baseline;selected='V01-U01';current=400;load('baseline')}
  dirty=true;return;
 }
 if(!liveBase)liveBase=JSON.parse(JSON.stringify(CASES.baseline));
 LIVE=data;
 const ds=(Array.isArray(data.drones)?data.drones:[]).map(x=>({...x,vid:x.vid||LIVE_MAP[x.id]||'V01-U01'}));
 const sorties=ds.filter(x=>x.missionId||x.target).map(liveSortie);
 D={...liveBase,case_id:'live',case_label:'闭环实时',case_banner:data.note||'闭环实时联动',
  sorties,events:[],history:[],vehicles:[],ground_tasks:[],interrupted_sorties:[],pending_l3_pool:[],bundled_l3_tasks:[],deferred:[],
  metrics:{...liveBase.metrics,makespan_s:200,flight_sorties:sorties.length},
  closure:{...(liveBase.closure||{}),planned_tasks:(data.missions??sorties.length)},
  hotspots:[],alarm_assets:[]};
 document.body.classList.add('live');txt('simChip','闭环实时 · 主站联动');
 $('cases').disabled=true;$('guide').disabled=true;
 current=100;playing=false;tour=null;thermal=false;
 if(sorties.length&&!sorties.some(x=>x.uav_id===selected))selected=sorties[0].uav_id;
 if(data.view&&cameras.includes(data.view))view=data.view;
 lastMode='';dirty=true;
}
const fmt=t=>[Math.floor(t/60),Math.floor(t%60)].map(n=>String(n).padStart(2,'0')).join(':');
const ids=['V01-U01','V02-U01'],active=id=>D.sorties.find(s=>s.uav_id===id&&flying(s,current)),focus=()=>active(selected);
const end=()=>D.metrics.makespan_s||0;
const to3=(x,y,z)=>new T.Vector3(x,z-Z0,-y);
const xy=w=>to3(w.x,w.y,w.z);
const tag=s=>s.replace('BLK-','');
const cameras=['sat','all','follow','pair'];
function overhead(w){
 let match=D.assets.filter(a=>{let inside=false,ps=a.polygon_xy_m;for(let i=0,j=ps.length-1;i<ps.length;j=i++){
 let [x,y]=ps[i],[u,v]=ps[j];if((y>w.y)!==(v>w.y)&&w.x<(u-x)*(w.y-y)/(v-y)+x)inside=!inside
 }return inside});
 return match.length===1?tag(match[0].asset_id)+' 上空':match.length?'分区待核':'方阵外'
}
function rebuildDynamic3DFleet(){
 if(!fleetGroup)return;
 if(fleetGroup.children.length)return;
 for(const id of ids){
 const g=new T.Group();
 function part(geo,clr,x,y,z){const m=new T.Mesh(geo,new T.MeshStandardMaterial({color:clr,roughness:.54,metalness:.22}));m.position.set(x,y,z);g.add(m);return m}
 const box=(x,y,z,c,a,b,d)=>part(new T.BoxGeometry(x,y,z),c,a,b,d);
 box(.62,.18,.34,0x343f4d,0,0,0);box(.51,.12,.32,0xeaf2f1,-.04,.12,0);
 box(.14,.105,.27,0xf18c20,.27,.04,0);part(new T.SphereGeometry(.098,12,8),0x17222c,.244,-.151,0);
 for(let i of [-1,1])for(let j of [-1,1]){
 const x=i*.45,z=j*.42;
 box(.62,.057,.05,0x162331,x/2,.01,z/2).rotation.y=-Math.atan2(z,x);
 part(new T.CylinderGeometry(.068,.064,.09,12),0x343f4d,x,.06,z);
 let rotor=part(new T.CylinderGeometry(.303,.303,.012,28),0x0c2432,x,.128,z);rotor.material.transparent=true;rotor.material.opacity=.35;
 let blade=box(.60,.012,.034,0x26313b,x,.136,z);blade.name='blade';
 part(new T.SphereGeometry(.037,8,6),i>0?0xff7645:0x36ffd2,x,.003,z);
 box(.022,.245,.022,0x152431,i*.135,-.148,j*.15)
 }
 for(let j of [-1,1])box(.46,.026,.034,0x182536,0,-.268,j*.15);
 fleetGroup.add(g);uavMeshes.set(id,g)
 }
}
let daylight;
function styleScene(model,sun){
 daylight=sun;sun.intensity=2.32;
 sun.shadow.mapSize.set(1536,1536);Object.assign(sun.shadow.camera,{left:-168,right:168,top:168,bottom:-168,near:2,far:1200});sun.shadow.camera.updateProjectionMatrix();sun.shadow.normalBias=.12;sun.shadow.bias=-.00015;
 renderer3d.shadowMap.type=T.PCFShadowMap;renderer3d.shadowMap.autoUpdate=false;
 model.traverse(o=>{
 if(!o.isMesh)return;
 const name=o.material.name,panel=name==='MonoSi_PV_Panel_PBR';
 o.castShadow=name!=='Kubuqi_Sand_Gravel_PBR';o.receiveShadow=true;
 if(panel){o.material.roughness=.78;o.material.metalness=.09;o.material.roughnessMap=null;o.material.color.setRGB(1.2,1.38,1.6);if(o.material.map)o.material.map.anisotropy=4}
 if(name==='Anodized_Aluminium_Frame'){o.material.roughness=.78;o.material.metalness=.23;o.material.color.setRGB(.28,.32,.36)}
 o.onBeforeRender=(renderer,scene,camera,geo,mat)=>{if(mat===thermalMat){mat.uniforms.uPanel.value=panel?1:0;mat.uniformsNeedUpdate=true}}
 });
}
function followCamera(s,w){
 const pos=xy(w);orbitCamera.position.copy(pos).add(new T.Vector3(28,29,56));orbitCamera.lookAt(pos.x,pos.y-3,pos.z-8);
}
function overview(){
 if(!orbitControls)return;
 let k=Math.max(1,1.48*ink.height/ink.width);
 orbitControls.target.set(2370,0,-3530);orbitCamera.position.copy(orbitControls.target).add(new T.Vector3(-3580,4180,1030).multiplyScalar(k));orbitControls.update()
}
function resize(){
 let W=$('stage').clientWidth,H=$('stage').clientHeight;
 for(let c of [ink,orbitCanvas]){if(c.width!==W||c.height!==H){c.width=W;c.height=H}}
 dirty=true
}
function path(c,p,col,w,dash=[]){
 if(!p.length)return;c.beginPath();let begin=true;for(let a of p){if(!a){begin=true;continue}if(begin)c.moveTo(...a);else c.lineTo(...a);begin=false}
 c.strokeStyle=col;c.lineWidth=w;c.lineJoin='round';c.setLineDash(dash);c.stroke();c.setLineDash([])
}
function badge(c,x,y,text,color,center=false){
 c.save();c.font='600 13px "Microsoft YaHei UI",sans-serif';const w=c.measureText(text).width+20;
 x=Math.min(c.canvas.width-w-5,Math.max(5,x-(center?w/2:0)));y=Math.min(c.canvas.height-31,Math.max(5,y));
 c.fillStyle='#091724ed';c.beginPath();c.roundRect(x,y,w,27,5);c.fill();c.fillStyle=color;c.fillText(text,x+10,y+18);c.restore()
}
function point(c,x,y,r,col){c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fillStyle=col;c.fill();c.strokeStyle='#102330';c.lineWidth=2;c.stroke()}
function routes(c,project,small,near){
 const col='#65ffe1';
 for(const leg of D.vehicles){
 if(leg.start_s>current||near)continue;
 const a=leg.polyline_xy_m.map(([x,y])=>project(x,y,terrainAt(x,y)+1));path(c,a,'#35211ca0',small?4:5);path(c,a,'#ffbe64',small?2:2.5)
 }
 for(const r of D.roads.filter(r=>D.blocked_road_ids.includes(r.road_id)))path(c,r.polyline_xy_m.map(([x,y])=>project(x,y,terrainAt(x,y)+2)),'#ff5e56',small?4:6,[9,6]);
 for(const s of D.sorties){
 const on=flying(s,current);if(!on&&s.end_s<=current&&current<end())continue; if(!on&&s!==D.sorties.find(a=>a.start_time_s>current)&&current<end())continue;
 const sel=s.uav_id===selected;if(near&&!sel)continue;
 const w=on?waypoint(s,current):null;
 const before=[],after=[];
 for(const a of s.waypoints){
 if(near&&w&&(Math.hypot(w.x-a.x,w.y-a.y)>210||Math.abs(a.t-current)>28)){let ar=a.t<=current?before:after;if(ar.at(-1))ar.push(null);continue}
 (a.t<=current?before:after).push(project(a.x,a.y,a.z))
 }
 const p=w?project(w.x,w.y,w.z):null;if(p){before.push(p);after.unshift(p)}
 c.globalAlpha=sel||!on?.98:.6;
 path(c,after,'#0a1c2b99',small?2:3.5,[6,5]);path(c,after,'#f5fbff',small?1.2:1.65,[6,5]);
 path(c,before,'#0a1c2ba8',small?3:5);path(c,before,col,small?2:sel?3.3:2);
 c.globalAlpha=1;
 if(p){let [x,y]=p;if(small||!near)point(c,x,y,small?6:8,sel?col:'#fff');
 if(!small&&x>0&&x<c.canvas.width&&y>0&&y<c.canvas.height){
 if(near){const foot=project(w.x,w.y,terrainAt(w.x,w.y));if(foot){path(c,[p,foot],'#ffffffcf',1.5,[4,5]);point(c,...foot,4,col)}}
 badge(c,x,y-(near?69:41),s.uav_id,sel?col:'#fff',true)
 }}
 }
 if(!near)for(const {v,id} of carStates(current)){if(!v)continue;let [x,y]=interp(v.polyline_xy_m,v.start_s,v.end_s,current);let p=project(x,y,terrainAt(x,y)+2);if(p&&p[0]>0&&p[1]>0&&p[0]<c.canvas.width&&p[1]<c.canvas.height){let a=active(id+'-U01'),w=a?waypoint(a,current):null,b=w?project(w.x,w.y,w.z):null;if(b&&Math.abs(b[0]-p[0])<68&&Math.abs(b[1]-p[1])<72){if(!small){path(c,[p,[p[0]+50,p[1]-52]],'#ffd17e',1.5);badge(c,p[0]+48,p[1]-72,id,'#ffce88')}continue}point(c,...p,small?4:6,'#ffbe64');if(!small)badge(c,p[0]+9,p[1]+6,id,'#ffce88')}}
}
function map(c,small){
 const {width:W,height:H}=c.canvas;c.clearRect(0,0,W,H);c.fillStyle='#0c1b27';c.fillRect(0,0,W,H);
 let k=Math.min((W-18)/SITE_W,(H-(small?16:95))/SITE_H),left=(W-SITE_W*k)/2,top=(H-SITE_H*k)/2+(small?0:8);
 const proj=(x,y)=>[left+x*k,top+(SITE_H-y)*k];
 if(satellite.naturalWidth)c.drawImage(satellite,left,top,k*SITE_W,k*SITE_H);
 c.fillStyle=small?'#06192480':'#0715262e';c.fillRect(left,top,k*SITE_W,k*SITE_H);
 let ring=D.station_boundary_xy_m.map(a=>proj(...a));path(c,[...ring,ring[0]],'#96e2d4',small?2:1.8);
 for(const a of D.assets){let pp=a.polygon_xy_m.map(p=>proj(...p));path(c,[...pp,pp[0]],'#f4faff73',1)}
 routes(c,proj,small,false);
 if(!small){for(const h of D.hotspots){
 const a=proj(h.x_m,h.y_m);c.strokeStyle='#ffa971';c.lineWidth=2;c.beginPath();c.arc(...a,Math.max(5,h.radius_m*k*.55),0,Math.PI*2);c.stroke()
 }badge(c,left+15,top+28,'↑ 北','#fff');let x=left+SITE_W*k-100;path(c,[[x,top+48],[x+500*k,top+48]],'#fff',3);badge(c,x,top+17,'500 m','#fff')}
 else{c.font='bold 22px Segoe UI';c.fillStyle='#edf5ff';c.fillText('↑ N',12,32)}
}
function renderCam(s,w,ir,c,width,height){
 const a=cam3d;a.aspect=width/height;a.fov=54;a.up.set(0,1,0);a.position.copy(xy(w));a.lookAt(w.x+Math.cos(w.heading)*40,w.z-Z0-69.282,-w.y-Math.sin(w.heading)*40);a.updateProjectionMatrix();
 scene3d.overrideMaterial=ir?thermalMat:null;scene3d.background=ir?thermalBg:rgbBg;fleetGroup.visible=false;thermalMat.uniforms.uTime.value=current;
 renderer3d.setSize(width,height,false);renderer3d.render(scene3d,a);c.drawImage(renderer3d.domElement,0,0,width,height);
 c.strokeStyle='#ffffffa0';c.lineWidth=1.5;path(c,[[width/2-12,height/2],[width/2+12,height/2]],'#fff',1.4);path(c,[[width/2,height/2-12],[width/2,height/2+12]],'#fff',1.4)
}
function visual(s,w){
 const W=ink.width,H=ink.height,ok=window.__threeState.glbLoaded,actual=ok?view:'sat';
 const mode=!s&&['follow','pair'].includes(actual)?'all':actual;
 hud.clearRect(0,0,W,H);$('minimap').hidden=mode!=='follow';$('legend').style.display=mode==='pair'?'none':'flex';
 if(orbitControls)orbitControls.enabled=mode==='all';
 if(ok&&daylight){
 let local=!!w&&mode==='follow';
 renderer3d.shadowMap.enabled=local;daylight.castShadow=local;
 daylight.target.position.copy(local?xy(w):new T.Vector3(2400,0,-3500));
 applyLighting(mode,w);
 renderer3d.shadowMap.needsUpdate=local&&mode==='follow';
 }
 if(mode==='sat')map(ctx,false);
 else if(mode==='pair'){
 ctx.fillStyle='#09151e';ctx.fillRect(0,0,W,H);
 const side=W/H>1.2,ww=Math.floor(side?(W-8)/2:Math.min(W,(H-150)*.87)),hh=Math.floor(Math.min(ww*.76,(H-148)/(side?1:2)));
 for(let i=0;i<2;i++){
 let x=side?i*(ww+8):(W-ww)/2,y=side?(H-hh)/2:(H-2*hh-6)/2+i*(hh+6);ctx.save();ctx.translate(x,y);renderCam(s,w,!!i,ctx,ww,hh);ctx.restore();badge(hud,x+10,y+9,i?'模拟热像 · SIMULATED THERMAL':'可见光 · 模拟',i?'#ffce80':'#a9ffea')
 }
 }else{
 if(mode==='follow')followCamera(s,w);else if(lastMode!=='all')overview();
 if(mode==='all'&&tour!==null&&tour>=4&&tour<9&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
   const k=(tour-4)/5,pos=xy(w),p=new T.Vector3(-1210,4180,-2500);
   orbitCamera.position.lerpVectors(p,pos.clone().add(new T.Vector3(28,29,56)),k*k*(3-2*k))
   orbitCamera.lookAt(new T.Vector3(2370,0,-3530).lerp(pos.clone().add(new T.Vector3(0,-3,-8)),k*k*(3-2*k)))
 }
 orbitCamera.aspect=W/H;orbitCamera.updateProjectionMatrix();fleetGroup.visible=true;
 for(let [id,obj] of uavMeshes){let a=active(id);obj.visible=!!a;if(a){let b=waypoint(a,current);obj.position.copy(xy(b));obj.rotation.y=b.heading;obj.scale.setScalar(mode==='follow'?Math.min(6.8,1+Math.max(0,b.z-terrainAt(b.x,b.y))):1);obj.children.forEach(m=>{if(m.name==='blade')m.rotation.y=current*25})}}
 scene3d.overrideMaterial=null;scene3d.background=rgbBg;renderer3d.setSize(W,H,false);renderer3d.render(scene3d,orbitCamera);ctx.drawImage(renderer3d.domElement,0,0);
 function proj(x,y,z){let p=to3(x,y,z).project(orbitCamera);return p.z>1||p.z< -1||Math.abs(p.x)>3||Math.abs(p.y)>3?null:[(p.x+1)*W/2,(1-p.y)*H/2]}
 routes(hud,proj,false,mode==='follow');if(mode==='follow')map(mini,true)
 }
 lastMode=mode;
 txt('scale',mode==='sat'?'Copernicus / ESA · Sentinel-2 · 10 m':mode==='pair'?'同机 · 同时 · 同视角':mode==='follow'?'机体放大示意 · 轨迹按米制定位':'拖动旋转 · 滚轮缩放');
 txt('hint',!ok&&view!=='sat'?(window.__scene3dReady?'三维不可用 · 遥感回退':'正在载入三维模型…'):mode==='pair'?selected+'  /  '+fmt(current)+'  /  云台 −60°':mode==='sat'?'2026.11.28  ·  估算边界，待测绘':mode==='follow'?overhead(w)+'  /  估算分区 · 模拟飞行':'11 个估算方阵  /  42 个子簇 · 待测绘');
 if(LIVE){
  const dd=(LIVE.drones||[]).find(x=>((x.vid||LIVE_MAP[x.id])===selected));
  txt('hint',(dd?String(dd.id||'').replace('0','')+' → '+String(dd.target||'—')+' '+Math.round(Number(dd.progress)||0)+'%'+(dd.hold?' · 大风暂缓':''):'全部任务已完成')+'  ·  007 闭环实时联动');
 }
 sensor.fillStyle='#09131c';sensor.fillRect(0,0,640,360);
 if(s&&ok&&mode!=='pair'){renderCam(s,w,thermal,sensor,640,360);badge(sensor,14,14,thermal?'模拟热像 · SIMULATED THERMAL':'模拟可见光',thermal?'#ffd693':'#a5ffea')}
 else if(mode==='pair'){map(sensor,true)}
 else{sensor.fillStyle='#a1b4c5';sensor.textAlign='center';sensor.font='24px Microsoft YaHei';sensor.fillText(s?'三维画面不可用':'当前无机载画面',320,188);sensor.textAlign='left'}
 txt('sensorTitle',mode==='pair'?'航迹定位':thermal?'机载模拟热像':'机载模拟可见光');$('viewCam').hidden=mode==='pair'||!s||!ok;txt('viewCam',thermal?'切换可见光':'切换热像')
}
let lastMode='';
function infoLive(s,w){
 const data=LIVE,ds=Array.isArray(data.drones)?data.drones:[];
 txt('fleet',ds.filter(x=>x.active!==false).length+' 架联动');
 let flightHTML=ids.map(id=>{
  const d=ds.find(x=>(x.vid||LIVE_MAP[x.id])===id);
  const st=d?(d.hold?'大风暂缓':d.status||'执行中'):'未派发';
  return '<button data-id="'+id+'" class="'+(id===selected?'active':'')+'"><span><b>'+id.replace('V0','U')+'</b><br><small>'+(d?String(d.target||'—')+' · '+Math.round(Number(d.progress)||0)+'%':'无任务')+'</small></span><span'+(d&&d.hold?' style="color:#ffca77;font-weight:600"':'')+'>'+st+'</span></button>';
 }).join('');
 if($('flights').dataset.last!==flightHTML){$('flights').innerHTML=flightHTML;$('flights').dataset.last=flightHTML}
 const d=ds.find(x=>(x.vid||LIVE_MAP[x.id])===selected)||ds[0];
 const ph=d?(d.hold?'大风暂缓':d.status==='已完成'?'已完成':d.status==='飞行中'?'航行中':d.status||'待命'):'待命';
 txt('mission',d?('闭环任务 · '+String(d.target||'—')):'闭环演练');
 txt('phase',ph);
 let agl=0;if(w)agl=Math.max(0,w.z-terrainAt(w.x,w.y));
 const prog=d?Math.round(Number(d.progress)||0):0;
 $('stats').innerHTML=[['进度 %',prog],['离地 m',agl.toFixed(1)],['状态',ph]].map(([l,v])=>'<div><small>'+l+'</small><span class="num">'+v+'</span></div>').join('');
 txt('position',w?('E '+w.x.toFixed(0)+'  /  N '+w.y.toFixed(0)+' m'):'ENU · 本地坐标');txt('camera','闭环实时');
 const wx=data.weather||{};
 const note=[d&&d.holdReason?('气象暂缓：'+d.holdReason):'',data.clock?('模拟时间 '+data.clock):'',wx.windSpeed!=null?('风速 '+wx.windSpeed+' m/s'):''].filter(Boolean).join(' · ');
 $('brief').hidden=!note;txt('brief',note);
 txt('evidence',data.alarms!=null?('活动告警 '+data.alarms+' · 未关工单 '+(data.openOrders??'—')):'闭环数据同步中');
 $('mini').innerHTML=ds.map(x=>'<div class="row spread"><span class="mute">'+String(x.id||x.vid)+' · '+String(x.target||'—')+'</span><span'+(x.hold?' style="color:#ffca77;font-weight:600"':'')+'>'+(x.hold?'暂缓 · ':(x.status||'—'))+Math.round(Number(x.progress)||0)+'%</span></div>').join('')||'<div class="mute">等待任务派发…</div>';
 $('timeline').max=200;$('timeline').value=100;txt('time',(data.clock||'实时')+' · 闭环');txt('play','实时');
 document.querySelectorAll('[data-v]').forEach(b=>{b.disabled=false;b.classList.toggle('active',b.dataset.v===view)});
 $('next').disabled=true;
}
function info(s,w){
 if(LIVE)return infoLive(s,w);
 const flyingCount=ids.filter(active).length,empty=!D.sorties.length;
 txt('fleet',empty?'未派飞':flyingCount+' 架在飞');
 let flightHTML=ids.map(id=>{
 let a=active(id),n=D.sorties.find(b=>b.uav_id===id&&b.start_time_s>current);
 let st=a?'飞行中':empty?'未派飞':n?'待起飞':'已结束';
 const rec=D.interrupted_sorties.find(b=>b.uav_id===id&&current>=b.interrupted_at_s);if(rec&&!a&&n)st='已中断';
 return '<button data-id="'+id+'" class="'+(id===selected?'active':'')+'"><span><b>'+id+'</b><br><small>'+(a?a.asset_ids.map(tag).join(' + '):n?'下次 '+fmt(n.start_time_s):'无后续架次')+'</small></span><span>'+st+'</span></button>'
 }).join('');
 if($('flights').dataset.last!==flightHTML){$('flights').innerHTML=flightHTML;$('flights').dataset.last=flightHTML}
 txt('mission',s?(s.interrupted?'中断前航段':'第 '+(D.sorties.indexOf(s)+1)+' 架次  /  '+D.sorties.filter(a=>!a.interrupted).length):'任务总览');
 let speed=0,phase='待命',agl=0;if(w){
 let i=s.waypoints.findIndex(a=>a.t>current);if(i>0){const a=s.waypoints[i-1],b=s.waypoints[i];speed=Math.hypot(b.x-a.x,b.y-a.y)/(b.t-a.t);phase=speed<.1?(b.z-a.z>.05?'爬升':a.z-b.z>.05?'降落':'悬停'):'航行'}
 agl=Math.max(0,w.z-terrainAt(w.x,w.y))
 }
 txt('phase',s?phase:empty?'已拦截':current>=end()?'回放结束':'地面保障');
 let stats=w?[['离地 m',agl.toFixed(1)],['水平 m/s',speed.toFixed(1)],['距降落',fmt(s.end_s-current)]]:[['计划任务',D.closure.planned_tasks],['已降落',D.sorties.filter(b=>b.end_s<=current).length],['总架次',D.sorties.length]];
 if(s?.interrupted)stats[2][0]='距中断';
 if(!s){stats[1][1]=D.sorties.filter(b=>!b.interrupted&&b.end_s<=current).length;stats[2][1]=D.sorties.filter(b=>!b.interrupted).length}
 $('stats').innerHTML=stats.map(([l,v])=>'<div><small>'+l+'</small><span class="num">'+v+'</span></div>').join('');
 txt('position',s?'E '+w.x.toFixed(0)+'  /  N '+w.y.toFixed(0)+' m':'ENU · 本地坐标');txt('camera',s?'航迹角 '+Math.round((90-w.heading*180/Math.PI+360)%360)%360+'°':'仿真回放');
 let history=new Set(D.history.filter(a=>a.captured_s<=current&&((a.accepted&&a.rejected_at_s==null)||a.rejected_at_s>current)).map(a=>a.task_id));
 const ground=D.ground_tasks.filter(a=>a.end_s!=null&&a.end_s<=current&&a.status==='completed').length;
 txt('evidence',empty?'无待复核任务':'模拟采信 '+history.size+' / '+D.closure.planned_tasks+' · 地检 '+ground+' / '+D.metrics.ground_task_required_count);
 $('mini').innerHTML=empty?'限电 2 帧 · 云影 1 帧<br>零派飞，保留筛查记录':carStates(current).map(a=>'<div class="row spread"><span class="mute">'+a.id+' 移动机巢</span><span>'+(a.v?tag(a.v.target_asset_id)+' · ':'')+a.state+'</span></div>').join('');
 const note=D.case_id==='road_block'?'主廊道封闭 · 4 项地检未分配，需人工复核':empty?'云影与限电模拟 · 3 帧被拦截，无需派飞':D.case_id==='evidence_rejected'&&current>=728.215?(current<932.138?'SE-N 证据被驳回 · 等待复飞':current<1186.788?'SE-N 第 2 次复核 · 复飞中':'SE-N 复飞证据已采信 · 仿真'):current>=end()?'模拟证据已齐 · 待人工复核':'';
 $('brief').hidden=!note;txt('brief',note);
 $('timeline').value=current;txt('time',fmt(current)+' / '+fmt(end()));txt('play',playing?'暂停':'播放');
 document.querySelectorAll('[data-v]').forEach(b=>{b.disabled=(!s&&['follow','pair'].includes(b.dataset.v))||(b.dataset.v!=='sat'&&window.__scene3dReady&&!window.__threeState.glbLoaded);b.classList.toggle('active',b.dataset.v===(!s&&['follow','pair'].includes(view)?'all':view))});
 $('next').disabled=current>=end();
}
function paint(){
 const s=focus(),w=s?waypoint(s,current):null;
 visual(s,w); info(s,w); skyOverlay(w); if(!LIVE)publishState(s,w); dirty=false
}
function move(t){if(LIVE){dirty=true;return}current=Math.min(end(),Math.max(0,t));if(!focus()&&ids.some(active))selected=ids.find(active);dirty=true}
function cancelTour(){tour=null;txt('guide','导览')}
function jump(t){if(LIVE)return;cancelTour();playing=false;move(t)}
function load(id){
 if(LIVE)return;
 D=CASES[id];D.terrain=CASES.baseline.terrain;$('cases').value=id;updateThermalUniforms(D);
 if(id==='evidence_rejected'&&!D.sorties.some(s=>s.interrupted)){
 const rec=D.interrupted_sorties[0],original=CASES.baseline.sorties.find(a=>a.mission_id===rec.mission_id);
 let t=rec.interrupted_at_s,w=waypoint(original,t);
 D.sorties.push({...original,interrupted:true,end_s:t,waypoints:[...original.waypoints.filter(a=>a.t<t),{...w,t}]});
 }
 selected='V01-U01';view=id==='baseline'?'follow':'sat';lastMode='';$('timeline').max=end();
 for(let k of ['play','jumpFirst','jumpDual','finish','timeline','rate'])$(k).disabled=!end();
 jump(id==='baseline'?400:D.default_t)
}
$('views').onclick=e=>{let v=e.target.dataset.v;if(v){cancelTour();view=v;dirty=true}};
$('flights').onclick=e=>{let id=e.target.closest('button')?.dataset.id;if(!id)return;cancelTour();let s=active(id)||D.sorties.find(a=>a.uav_id===id&&a.start_time_s>current)||D.sorties.find(a=>a.uav_id===id);if(!s)return;selected=id;if(!active(id))jump(s.start_time_s+15);dirty=true};
$('cases').onchange=e=>load(e.target.value);
$('play').onclick=()=>{if(LIVE)return;cancelTour();if(current>=end())move(0);playing=!playing;dirty=true};
$('timeline').oninput=e=>jump(+e.target.value);
$('jumpFirst').onclick=()=>jump(D.sorties[0].start_time_s);
$('jumpDual').onclick=()=>{let a=D.sorties.find(s=>D.sorties.some(b=>b.uav_id!==s.uav_id&&flying(b,s.start_time_s)));if(a)jump(a.start_time_s+35)};
$('finish').onclick=()=>jump(end());
$('next').onclick=()=>jump(Math.min(end(),...[...D.events.map(e=>e.timestamp_s),...D.history.map(e=>e.rejected_at_s)].filter(t=>t>current+.02)));
$('viewCam').onclick=()=>{thermal=!thermal;dirty=true};
$('full').onclick=()=>document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen();
document.onfullscreenchange=()=>txt('full',document.fullscreenElement?'退出全屏':'全屏');
$('guide').onclick=()=>{if(LIVE)return;if(tour!==null){cancelTour();playing=false;dirty=true;return}load('baseline');tour=0;txt('guide','停止导览');playing=true;view='sat';move(370)};
function loop(t){
 const dt=Math.min(.5,(t-prior)/1000);prior=t;
 if(suspended){requestAnimationFrame(loop);return}
 if(LIVE){if(dirty)paint();requestAnimationFrame(loop);return}
 if(tour!==null&&playing&&window.__scene3dReady){
 tour+=dt;view=tour<4?'sat':tour<9?'all':tour<17?'follow':tour<24?'pair':'all';
 if(tour<24)move(370+tour*1.7);else if(tour<29)move(710+(tour-24)*6);else{jump(end());cost()}
 }else if(playing&&tour===null){move(current+dt*parseInt($('rate').value));if(current>=end())playing=false}
 if(dirty)paint();requestAnimationFrame(loop)
}
function modal(title,html){cancelTour();playing=false;dirty=true;txt('title',title);$('content').innerHTML=html;$('detail').showModal()}
function cost(){
 const [b,d,s]=EX.rows;
 modal('同一批 7 项任务，怎样选机巢？','<p>常规巡检 · 独立方案对照 · 仿真测算</p><table><tr><th>策略</th><th>航程 km</th><th>工期 min</th><th>年成本 万元</th></tr>'+EX.rows.map((r,i)=>'<tr class="'+(i===1?'teal':'')+'"><td>'+['固定基地','移动双车','移动单车'][i]+'</td><td>'+(r.flight_distance_m/1000).toFixed(2)+'</td><td>'+(r.makespan_s/60).toFixed(1)+'</td><td>'+(r.annual_total_cny/10000).toFixed(2)+'</td></tr>').join('')+'</table><h3>移动双车少飞 '+((b.flight_distance_m-d.flight_distance_m)/1000).toFixed(2)+' km，工期增加 '+((d.makespan_s-b.makespan_s)/60).toFixed(1)+' 分钟</h3><p>工期优先选固定基地，预算优先看移动单车。三种方案均完成 7 项空中任务和 8 项地检。年成本按每年 120 次与示意单价计算。</p><small>007 · 策略 B / D / D-Single · 非现场节省额</small>')
}
$('cost').onclick=cost;
resize();initThreeEngine();load('baseline');new ResizeObserver(resize).observe($('stage'));requestAnimationFrame(loop);
