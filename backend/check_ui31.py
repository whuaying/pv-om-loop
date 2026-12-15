from pathlib import Path
import os,sys,threading,tempfile
from playwright.sync_api import sync_playwright
out=Path(__file__).resolve().parents[1]/'docs/preview-v31'
out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
 for k in list(os.environ):
  if k.startswith("PVOM_"):del os.environ[k]
 os.environ["PVOM_DB"]=t+"/sample.db"
 sys.path.insert(0,str(Path(__file__).resolve().parent))
 import server as s
 s.reset_state()
 s.trigger_scenario("fuse")
 s.create_mission({"target":"A03"})
 for _ in range(16):s.advance_missions()
 w=s.create_work_order({"defectId":s.STATE["defects"][0]["id"]})
 for a in ("dispatch","accept","arrive","process"):s.transition_work_order(w["id"],a)
 s.trigger_scenario("dust")
 h=s.ThreadingHTTPServer(("127.0.0.1",0),s.Handler)
 threading.Thread(target=h.serve_forever,daemon=True).start()
 with sync_playwright() as pw:
  b=pw.chromium.launch(channel="chrome")
  p=b.new_page(service_workers="block")
  p.goto("http://127.0.0.1:"+str(h.server_port)+"/legacy/")
  p.wait_for_selector("main")
  errors=[]
  layouts=[]
  p.on("pageerror",lambda e:errors.append(str(e)))
  js=p.evaluate
  for width,height in [(1440,900),(1366,768),(1280,720),(1920,1080),(390,844),(360,800)]:
   p.set_viewport_size({"width":width,"height":height})
   for mode in ["standard","show","large","night"]:
    js("m=>App.display(m)",mode)
    for view in 'overview assets lab pilot gis monitor missions ai orders mobile integrations report console'.split():
     js("v=>App.setView(v)",view)
     result=js("""()=>{let m=document.querySelector('main');return [m.scrollWidth-m.clientWidth,document.documentElement.scrollWidth-innerWidth,document.querySelector('header').scrollWidth-innerWidth,m.innerText.length]}""")
     if max(result[:3])>2 or result[3]<30: layouts.append((width,mode,view,result))
     if (width,mode,view) in [(1440,'standard','overview'),(1440,'standard','lab'),(390,'standard','mobile'),(1440,'night','overview'),(1440,'standard','gis'),(390,'standard','overview')]:
      p.screenshot(path=out/(view+str(width)+mode+".png"))
  print('layout', layouts, 'errors',errors)
  assert not layouts
  p.set_viewport_size(dict(width=1440,height=900))
  js("App.display('standard');App.setView('overview')")
  p.locator('nav summary').first.click()
  p.locator('nav button[data-view=gis]').click()
  p.get_by_text('放大地图',exact=True).click()
  assert p.locator('.expanded').is_visible()
  p.keyboard.press("Escape")
  assert not p.locator('.expanded').count()
  js("App.setView('orders')")
  p.get_by_text('列表视图',exact=True).click()
  assert p.locator('.linear').count()
  p.locator('select[aria-label="筛选状态"]').select_option(label="处理中")
  assert p.locator('.order-card').count()==1
  js("App.setView('report')")
  p.emulate_media(media="print")
  assert not p.locator("header").is_visible()
  assert len(p.pdf(format='A4'))>5000
  p.emulate_media(media="screen")
  p.set_viewport_size(dict(width=390,height=844))
  p.locator('.compact summary').click()
  p.locator('.compact [data-view=mobile]').click()
  button=p.locator('.mobile-actions > .btn')
  box=button.bounding_box()
  assert box['y']+box['height']<=844 and box['height']>=50
  p.locator('.mobile-actions summary').click()
  assert p.get_by_text("模拟复飞不通过",exact=True).is_visible()
  p.keyboard.press("Escape")
  p.locator('.topbar select').select_option('night')
  p.reload()
  p.wait_for_selector('main')
  assert js("document.documentElement.dataset.mode")== 'night'
  print('NAVIGATION_MOBILE_PRINT_OK')
  assert not errors
  js("App.display('standard');App.setView('overview')")
  with s.LOCK:
   s.STATE["kpi"].update(capacityMw=317.5,estimatedLossKwh=68.4,todayGenerationMwh=800.2)
   s.STATE["workOrders"][0]["ts"]="2030-04-05 06:08:11"
   s.STATE["events"][-1]["ts"]="2030-04-05 06:07:08"
   s.STATE["alarms"][0]["ts"]="2030-04-05 06:07:09"
  p.wait_for_function("document.querySelector('main').innerText.includes('317.5')")
  body=p.inner_text('main')
  for value in ('317.5','68.4','800.2','2030-04-05 06:08:11','2030-04-05 06:07:08','2030-04-05 06:07:09'):assert value in body,value
  assert p.locator('.created').inner_text()=='2030-04-05 06:08:11'
  js("App.resetDemo()")
  assert '317.5' not in p.inner_text('main') and '2030-04-05' not in p.inner_text('main')
  assert p.locator('.summary .value').nth(0).inner_text().startswith('0')
  js("App.trigger('dust')")
  assert '178.0' in p.inner_text('main')
  p.locator('.zone').nth(4).click()
  assert 'A05' in p.inner_text('main') and '暂无历史采样' in p.inner_text('main')
  assert not errors,errors
  print('STATE_BINDING_OK')
  b.close()
 h.shutdown();h.server_close();s.DB.conn.close()
