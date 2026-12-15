import tempfile,os,threading,sys
from pathlib import Path
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 for k in list(os.environ):
  if k.startswith("PVOM_"): del os.environ[k]
 os.environ["PVOM_DB"]=td+"/t.db"
 sys.path.insert(0,str(Path(__file__).resolve().parent))
 import server as s
 s.reset_state()
 http=s.ThreadingHTTPServer(("127.0.0.1",0),s.Handler)
 url="http://127.0.0.1:"+str(http.server_port)+"/legacy/"
 threading.Thread(target=http.serve_forever,daemon=True).start()
 threading.Thread(target=s.simulation_loop,daemon=True).start()
 try:
  with sync_playwright() as pw:
   b=pw.chromium.launch(channel="chrome",headless=True)
   c=b.new_context(viewport={"width":1440,"height":900})
   p=c.new_page()
   errors=[]
   p.on("pageerror",lambda e:errors.append(str(e)))
   p.goto(url);p.wait_for_selector("main",timeout=6000)
   js=p.evaluate
   for view in "overview lab pilot gis monitor missions ai orders mobile integrations report console".split():
    js("v=>App.setView(v)",view)
    assert len(p.inner_text("main"))>50,view
   js("App.setView('lab')")
   print(js("Lab.calculate().map(x=>[x.done,x.cost,x.days])"))
   p.locator('[name=road]').select_option("2")
   assert js("Lab.calculate()[0].done")==0
   js("Lab.road=0;App.setView('pilot');Pilot.run('sample')")
   print(js("Pilot.data.results.map(r=>r.decision)"))
   js("App.autoDemo();App.toggleAutoPause()")
   p.wait_for_timeout(1800)
   assert not js('App.state.scenario.fuse')
   js("App.resetDemo()");assert not js("App.auto")
   print("pause reset OK")
   js("App.autoDemo()")
   print(js("({view:App.view,closed:App.state.kpi.closedOrderRate})"))
   assert js("App.view==='report'&&App.state.kpi.closedOrderRate===100")
   js("App.setView('mobile')")
   p.set_viewport_size({"width":390,"height":844})
   print("mobile",js("document.querySelector('main').getBoundingClientRect().toJSON()"))
   js("Pilot.photo(new Blob([Uint8Array.from(atob(document.createElement('canvas').toDataURL().split(',')[1]),x=>x.charCodeAt(0))],{type:'image/png'}),App.selectedWO)")
   print("photo",js("App.state.workOrders[0].hasPhoto"))
   assert js("App.state.workOrders[0].hasPhoto")
   js("navigator.serviceWorker.ready.then(()=>true)")
   c.set_offline(True);p.reload();p.wait_for_timeout(900)
   print('offline',js("App.offline"),js("App.state.workOrders.length"))
   assert js('App.offline && App.state.workOrders.length===1')
   c.set_offline(False)
   p.wait_for_function("!App.offline")
   js("App.api('/api/work-orders',{body:{title:'offline test'}}).then(w=>App.selectWO(w.id))")
   c.set_offline(True);p.wait_for_function("App.offline")
   js("App.transition(App.selectedWO,'dispatch')")
   assert js("Pilot.queue().length===1")
   c.set_offline(False);p.wait_for_function("Pilot.queue().length===0")
   print("synchronized",js("App.state.workOrders[0].status"))
   assert js("App.state.workOrders[0].status==='待接单'")
   print("5000 arrays",js("Lab.calculate({...Lab.params(),mw:1000,n:5000}).map(x=>x.done)"))
   assert not errors,errors
   b.close()
 finally:
  http.shutdown();s.DB.conn.close()
