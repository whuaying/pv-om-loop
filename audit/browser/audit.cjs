// node audit.cjs path/to/inspection_console.html results-directory [edge-executable]
const { chromium }=require('playwright-core');
const path=require('node:path'),fs=require('node:fs'),crypto=require('node:crypto');
const {pathToFileURL}=require('node:url');
const pageFile=path.resolve(process.argv[2]), dest=path.resolve(process.argv[3]);
const edge=process.argv[4]||process.env.PV_BROWSER||'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const plan=JSON.parse(fs.readFileSync(path.join(path.dirname(pageFile),'plan_D.json'),'utf8'));
const scene=JSON.parse(fs.readFileSync(path.join(path.dirname(pageFile),'scenario.json'),'utf8'));
const hash=b=>crypto.createHash('sha256').update(b).digest('hex');
const log={sha256:hash(fs.readFileSync(pageFile)),errors:[],network:[],samples:[],checks:[],clicks:[],viewport:{},replay:{}};
const check=(label,passed,detail)=>log.checks.push({label,passed:!!passed,detail});
const done=()=>{fs.writeFileSync(path.join(dest,'browser_audit.json'),JSON.stringify(log,null,2)+'\n');};
fs.mkdirSync(dest,{recursive:true});
(async()=>{const b=await chromium.launch({executablePath:edge,headless:true});try{
log.browser=b.version(); log.playwright=require('playwright-core/package.json').version;
const p=await b.newPage({viewport:{width:1440,height:900},offline:true,deviceScaleFactor:1});
p.setDefaultTimeout(12000);
p.on('pageerror',e=>log.errors.push(String(e)));
p.on('request',r=>{if(/^https?:/.test(r.url())) log.network.push(new URL(r.url()).origin)});
await p.addInitScript(()=>{
 const old=CanvasRenderingContext2D.prototype.drawImage;
 window.camSamples=new WeakMap();
 CanvasRenderingContext2D.prototype.drawImage=function(...args){
   if(args.length===9 && args[0].naturalWidth) window.camSamples.set(this.canvas,args.slice(1,5));
   return old.apply(this,args)
 }
});
await p.goto(pathToFileURL(pageFile).href,{waitUntil:'load'});
await p.waitForFunction(()=>document.querySelectorAll('.cam').length>0);
await p.evaluate(()=>Promise.all([...document.images].map(im=>im.decode().catch(()=>{}))));
const state=()=>p.evaluate(()=>{
 const get=n=>document.getElementById(n).textContent;
 return {time:current,clock:get('clock'),extent:maxT,air:get('statAir'),cars:get('statCars'),sorties:get('statSorties'),evidence:get('statEvidence'),units:get('units'),tasks:get('tasks'),events:get('events'),
 cameras:[...document.querySelectorAll('.cam')].map(c=>{const el=c.querySelector('canvas'),box=window.camSamples.get(el);return {id:c.querySelector('b').textContent,state:c.querySelector('.camstate').textContent,hidden:c.hidden,visible:!!c.getClientRects().length,crop:box&&box.map(n=>+n.toFixed(5))}})}
});
const seek=async t=>{await p.locator('#timeline').evaluate((el,t)=>{el.value=String(t);el.dispatchEvent(new Event('input',{bubbles:true}));},t);};
const shot=async (name,fullPage=true)=>{await p.screenshot({path:path.join(dest,name+'.png'),fullPage,animations:'disabled'});};
const original=await state();
const expectedT=Math.max(plan.metrics.makespan_s,...plan.events.map(e=>e.timestamp_s));
for(const t of [0,223,260,400,715,750,815,900,1200,1300,1500,1914,Math.ceil(expectedT)]){
 await seek(t);const a=await state(),r=Math.min(t,expectedT);
 const flights=plan.sorties.filter(s=>s.start_time_s<=r&&r<s.end_s);
 const accepted=plan.evidence.filter(e=>e.accepted&&e.captured_s<=r);
 const e={requested:t,active_ids:flights.map(s=>s.uav_id),evidence_count:accepted.length,
 total_cars:new Set(plan.vehicle_segments.map(s=>s.vehicle_id)).size,
 mobile_uavs:scene.uavs.filter(u=>scene.vehicles.some(v=>u.carrier_id===v.vehicle_id)).length,expected_time:Math.min(t,expectedT),expected_max:expectedT};
 log.samples.push({actual:a,expected:e});
 if([0,260,400,900,1500,Math.ceil(expectedT)].includes(t)) await shot('t'+t);
 if(t===400){
  for(const [w,h] of [[1366,768],[1440,900],[1920,1080]]){
   await p.setViewportSize({width:w,height:h});
   await p.evaluate(()=>window.scrollTo(0,0));
   log.viewport[w+'x'+h]=await p.evaluate(()=>Object.fromEntries(['#map','#timeline','#camGrid','.cam canvas'].map(sel=>{const rect=document.querySelector(sel).getBoundingClientRect();return [sel,{top:Math.round(rect.top),bottom:Math.round(rect.bottom),visibleHeight:Math.round(Math.max(0,Math.min(innerHeight,rect.bottom)-Math.max(0,rect.top)))}]})));
   if(w===1440)await shot('viewport_1440',false);
  }
  await p.setViewportSize({width:1440,height:900});
  for(let i=0;i<2;i++){const tile=p.locator('.cam:visible').nth(i);const source=await tile.locator('b').textContent();
   await tile.locator('canvas').click();await p.locator('#modal').waitFor({state:'visible'});
   const z=await p.locator('#modalTitle').textContent();
   const meta=await p.locator('#modalMeta').textContent();
   const ctrl=await p.evaluate(()=>{const x=document.querySelector('#timeline').getBoundingClientRect();return document.elementFromPoint(x.left+x.width/2,x.top+x.height/2)?.id||null;});
   log.clicks.push({index:i,source,title:z,meta,underTimelinePointer:ctrl});
   await shot('zoom_'+i,false);
   await p.locator('#modalClose').click();await p.locator('#modal').waitFor({state:'hidden'});
   check('click_zoom_and_close_'+i,z===source && (await state()).time===400,log.clicks.at(-1));
  }
  await p.locator('#sceneTab').click();await p.waitForFunction(()=>document.querySelector('#scene').naturalWidth>0);check('static_3d_tab',await p.locator('#scene').isVisible()&&await p.locator('#scene').evaluate(im=>im.naturalWidth>0));
  await p.locator('#mapTab').click();check('back_to_overview',await p.locator('#map').isVisible());
 }
}
check('cameras_at_requested_time',log.samples.every(s=>s.actual.cameras.filter(c=>c.visible&&c.state.includes('在飞')).length===s.expected.active_ids.length));
check('no_credit_at_zero',parseInt(original.evidence,10)===0,original.evidence);
check('evidence_follows_time',log.samples.every(s=>parseInt(s.actual.evidence,10)===s.expected.evidence_count));
check('unique_car_denominator',log.samples.every(s=>parseInt(s.actual.cars.split('/')[1],10)===s.expected.total_cars),original.cars);
check('correct_active_count_at_requested_time',log.samples.every(s=>parseInt(s.actual.air,10)===s.expected.active_ids.length));
check('active_ids_at_requested_time',log.samples.every(s=>s.actual.cameras.filter(c=>c.state.includes('在飞')).map(c=>c.id.split(' ').at(-1)).sort().join()===s.expected.active_ids.slice().sort().join()));
check('timeline_includes_recovery',Math.abs(original.extent-expectedT)<.01,[original.extent,expectedT]);
check('end_reachable',Math.abs(log.samples.at(-1).actual.time-expectedT)<.01,log.samples.at(-1).actual.clock);
check('deferred_marked',original.tasks.includes('暂缓'),original.tasks);
check('routine_task_visible',log.samples.find(s=>s.expected.requested===900).actual.tasks.includes('R12-C15周期补扫'));
check('map_and_cameras_visible_all_desktops',Object.entries(log.viewport).every(([sz,v])=>Object.values(v).every(el=>el.top>=0 && el.bottom<=Number(sz.split('x')[1]))));
await seek(400);await p.locator('#speed').selectOption('8');
await p.locator('#play').click();await p.waitForFunction(()=>current>402);
await p.locator('#pause').click();const pause=(await state()).time;
await p.evaluate(()=>new Promise(res=>requestAnimationFrame(()=>requestAnimationFrame(res))));
log.replay={pause,afterPause:(await state()).time};
check('play_pause',pause>402&&pause===log.replay.afterPause);
await p.locator('#reset').click();check('reset_to_zero',(await state()).time===0);
await seek(400);await p.locator('.cam:visible').first().click();const hashCanvas=()=>p.locator('#modalCanvas').evaluate(el=>el.toDataURL()).then(hash);
const frame=await hashCanvas();
await p.locator('#modalClose').click();await seek(415);await p.locator('.cam:visible').first().click();
const frame2=await hashCanvas();
check('zoom_frame_changes',frame!==frame2,[frame,frame2]);
await p.locator('#modalClose').click();
await seek(Math.floor(expectedT-2));await p.locator('#play').click();
await p.waitForFunction(()=>!playing);log.replay.naturalEnd=await state();
check('ends_no_uav_and_last_vehicle_event',parseInt(log.replay.naturalEnd.air,10)===0&&Math.abs(log.replay.naturalEnd.time-expectedT)<.01,log.replay.naturalEnd.clock);
check('offline_and_no_errors',!log.errors.length&&!log.network.length);
console.log(JSON.stringify({browser:log.browser,checks:log.checks.map(({label,passed})=>[label,passed]),viewport:log.viewport,errors:log.errors}));
} finally {done();await b.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
