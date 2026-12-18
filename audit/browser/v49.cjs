const {chromium}=require('playwright-core'),{spawn}=require('node:child_process'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),assert=require('node:assert/strict')
const root=path.resolve(__dirname,'../..'),tmp=fs.mkdtempSync(path.join(os.tmpdir(),'pv49-')),out=process.env.V49_OUT||tmp
fs.mkdirSync(out,{recursive:true})
let browser,child
async function run(){
 const bundled=path.join(root,'runtime','python.exe')
 child=spawn(process.env.V49_PY||(fs.existsSync(bundled)?bundled:'python'),['-X','utf8','-B','-u','backend/server.py'],{cwd:root,windowsHide:true,env:{...process.env,PVOM_ADMIN:'',NO_BROWSER:'1',PYTHONUTF8:'1',PVOM_HOST:'127.0.0.1',PVOM_DB:path.join(tmp,'audit.db'),PVOM_CN_MODE:'sample',PVOM_AQ_MODE:'sample',PVOM_WEATHER_MODE:'sample'}})
 child.stderr.on('data',b=>{if(/Error|Traceback/.test(b))console.error(String(b).slice(-500))})
 const base=await new Promise((ok,no)=>{child.on('error',no);child.on('exit',()=>no(Error('server exited')));child.stdout.on('data',b=>{const u=String(b).match(/http:\/\/127\.0\.0\.1:\d+/);if(u)ok(u[0])})})
 console.log(base,out)
 browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']})
 const p=await browser.newPage({viewport:{width:1440,height:900}}),err=[]
 p.setDefaultTimeout(16000)
 p.on('pageerror',e=>{err.push(e.message);console.error(e.stack?.slice(0,510))})
 p.on('response',async r=>{if(r.status()>=400){err.push(r.url());console.log('HTTP',r.status(),r.url().slice(0,110),(await r.text().catch(()=>'' )).slice(0,220))}})
 const shot=async(name)=>{await p.waitForTimeout(450);await p.screenshot({path:path.join(out,name+'.png')})}
 try{
 await p.goto(base+'/index');await p.waitForSelector('.command-open');await shot('overview')
 for(const scenario of ['fuse','dust'])assert((await p.request.post(base+'/api/sim/trigger',{data:{scenario}})).ok())
 await p.waitForSelector('.alarm-row');await shot('alerts')
 await p.keyboard.press('Control+k');await p.waitForTimeout(300);await p.keyboard.press('Escape')
 await p.locator('.command-open').click()
 await p.waitForSelector('.gis-dual-frame')
 const frame=()=>p.frames().find(f=>f.url().includes('/sim/command'))
 let f=frame()
 if(!f){await p.waitForTimeout(900);f=frame()}
 await f.waitForFunction(()=>window.__scene3dReady&&env)
 console.log('3D',await f.evaluate(()=>[window.__threeState.glbLoaded,env.siteMatch,env.source,view,selected,current,innerWidth,innerHeight]))
 assert(await f.evaluate(()=>window.__threeState.glbLoaded&&env.siteMatch))
 await shot('follow')
 await f.click('#jumpDual');await f.locator('#flights button').last().click();await f.click('[data-v=pair]')
 await f.waitForFunction(()=>lastMode==='pair')
 const snap=await f.evaluate(()=>[current,selected,view])
 await shot('pair')
 await f.click('#weather');await shot('environment');await f.click('[data-sky=dust]');await f.waitForFunction(()=>envMode==='dust')
 await p.reload();await p.waitForSelector('.gis-dual-frame');await p.waitForTimeout(900);f=frame()
 await f.waitForFunction(()=>window.__scene3dReady)
 assert.deepEqual(await f.evaluate(()=>[current,selected,view]),snap)
 assert.equal(await f.evaluate(()=>envMode),'dust')
 console.log('restored',snap)
 await f.click('#full')
 await p.locator('.gis-tab').first().click()
 await p.waitForSelector('.gis-dual-frame',{state:'hidden'})
 await p.locator('.gis-tab').filter({hasText:'北区巡检'}).click()
 await f.waitForFunction(()=>!suspended)
 assert.deepEqual(await f.evaluate(()=>[current,selected,view]),snap)
 await f.click('#full')
 await p.waitForSelector('.gis-dual-card.is-full')
 await f.click('#weather');await f.click('[data-sky=day]')
 await f.click('#evidenceBtn');await f.locator('[data-ev]').first().click()
 await p.setViewportSize({width:1366,height:768})
 for(const c of ['road_block','evidence_rejected','stage0_filter','baseline']){
  await f.selectOption('#cases',c);if(c!=='stage0_filter')await f.click('#finish')
  await f.waitForFunction(()=>!dirty)
  const evidence=await f.locator('#evidence').innerText()
  assert(evidence.includes(c==='stage0_filter'?'无待复核任务':c==='road_block'?'7 / 7 · 地检 4 / 8':'7 / 7 · 地检 8 / 8'))
  console.log(c,evidence,await f.locator('#fleet').innerText())
 }
 await f.click('#guide');await f.evaluate(()=>tour=29);await f.waitForSelector('dialog[open]');await f.click('dialog button')
 await f.click('#full');await p.waitForTimeout(350);await shot('embed')
 const r=await p.request.post(base+'/api/missions',{data:{type:'inspect',target:'A03'}});console.log('mission',r.status(),(await r.text()).slice(0,230))
 assert(r.ok())
 const id=(await r.json()).data.id
 const mission=async()=>((await (await p.request.get(base+'/api/state')).json()).data.missions.find(m=>m.id===id))
 const until=async predicate=>{for(let i=0;i<35;i++){const m=await mission();if(predicate(m))return m;await p.waitForTimeout(260)}throw Error('mission timeout')}
 await until(m=>m.progress>=15)
 assert((await p.request.post(base+'/api/sim/weather',{data:{action:'inject',kind:'gale',hours:2}})).ok())
 const held=await until(m=>m.weatherHold)
 let label
 for(const dest of ['inspection/gis','inspection/scene','inspection/missions','diagnosis/orders','index']){
  await p.goto(base+'/'+dest)
  const item=p.locator('.flight-strip span[title="'+id+'"]')
  await item.waitFor()
  const value=await item.innerText()
  assert(value.includes('气象暂缓')&&value.includes('A03'))
  if(label)assert.equal(value,label);else label=value
  if(dest==='inspection/gis')await p.locator('.nav-drone-dot').first().waitFor()
  if(dest==='inspection/scene'){await p.locator('.scene-host canvas').waitFor();await shot('paused')}
 }
 assert.equal((await mission()).progress,held.progress)
 assert((await p.request.post(base+'/api/sim/weather',{data:{action:'clear'}})).ok())
 await until(m=>!m.weatherHold&&m.progress>held.progress)
 console.log('HOLD_AND_RESUME_OK',label)
 for(const dest of ['index','inspection/gis','inspection/scene','inspection/missions','inspection/monitor','diagnosis/ai','diagnosis/orders','diagnosis/mobile','analysis/decision','analysis/cleaning','analysis/value','inspection/weather','system/pilot','system/console']){
 await p.goto(base+'/'+dest);await p.waitForSelector('.app-container');await p.waitForTimeout(710)
 console.log(dest,p.url().split(base)[1],(await p.locator('.app-container').first().innerText()).slice(0,67).replace(/\n/g,' '),await p.evaluate(()=>document.documentElement.scrollWidth-innerWidth))
 if(['inspection/scene','inspection/gis','inspection/missions'].includes(dest))await shot(dest.split('/')[1])
 }
 await p.setViewportSize({width:390,height:844});await p.goto(base+'/index');await p.waitForSelector('.command-open');await shot('mobile')
 assert.deepEqual(err,[]);console.log('PASS')
 }catch(e){await shot('failure');throw e}
}
run().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{await browser?.close();child?.kill()})
