"""Isolated end-to-end acceptance for the V4.3 release."""
import os
import threading
from playwright.sync_api import sync_playwright
from check_web import s,Client

s.reset_state()
s.trigger_scenario("dust")
http=s.ThreadingHTTPServer(("127.0.0.1",0),s.Handler)
threading.Thread(target=http.serve_forever,daemon=True).start()
base=f"http://127.0.0.1:{http.server_port}"
client=Client(base)
try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome")
        page=browser.new_page(viewport={"width":1440,"height":900})
        errors=[]
        page.on("pageerror",lambda exc:errors.append(str(exc)))
        page.set_default_timeout(9000)
        page.goto(base+"/analysis/cleaning")
        page.locator(".pv-cleaning").wait_for()
        page.locator(".pv-more .el-collapse-item__header").first.click()
        field=page.locator(".el-form-item").filter(has_text="供水上限").locator("input")
        field.wait_for(state="visible")
        field.fill("5")
        field.press("Tab")
        page.get_by_text("本轮立即清洗",exact=False).first.wait_for()
        page.get_by_text("确认当日分区工单",exact=True).click()
        page.locator(".el-message-box .el-button--primary").click()
        page.wait_for_url("**/diagnosis/orders")
        assert len(s.STATE["workOrders"])==1
        w=s.STATE["workOrders"][0]
        area=w["zone"]
        other=next(a for a in s.STATE["dustAreas"] if a!=area)
        assert s.wash_batch(w["snapshot"])==[w["id"]]
        for action in ("dispatch","accept","arrive","process","complete"):
            s.transition_work_order(w["id"],action)
        for _ in range(15):s.advance_missions()
        assert w["verifyPassed"]
        s.transition_work_order(w["id"],"rework")
        assert set(s.STATE["scenario"]["dirty"])=={area,other}
        s.transition_work_order(w["id"],"complete")
        for _ in range(15):s.advance_missions()
        s.transition_work_order(w["id"],"close")
        assert s.STATE["scenario"]["dirty"]==[other] and s.STATE["scenario"]["dust"]
        assert all(x["status"]=="warning" for x in s.STATE["strings"] if x["arrayId"]==other)
        assert s.load_state()["scenario"]["dirty"]==[other]
        post=client.call
        post("/api/v1/cleaning/record",dict(mode="actual",id=w["id"],personHours=2,cost=500,water=4,km=6))
        result=post("/api/v1/cleaning/record",dict(mode="verify",id=w["id"],observed=95,baseline=100,price=.4,source="模拟对照",comparable=True))
        assert result["settlement"]["net"]==-502
        page.goto(base+"/analysis/report")
        page.get_by_text("模拟对照",exact=False).first.wait_for()
        page.goto(base+"/analysis/cleaning")
        page.locator(".pv-cleaning").wait_for()
        page.get_by_text("确认当日分区工单",exact=True).click()
        page.locator(".el-message-box .el-button--primary").click()
        page.wait_for_url("**/diagnosis/orders")
        last=s.STATE["workOrders"][0]
        assert last["zone"]==other
        for action in ("dispatch","accept","arrive","process","complete"):
            s.transition_work_order(last["id"],action)
        for _ in range(15):s.advance_missions()
        s.transition_work_order(last["id"],"close")
        assert not s.STATE["scenario"]["dust"] and not s.find_open_scenario_alarm("dust")
        s.reset_state()
        s.trigger_scenario("fuse")
        s.trigger_scenario("dust")
        page.goto(base+"/analysis/decision")
        page.get_by_text("全站周期普查").click()
        page.get_by_text("预演排程",exact=True).click()
        page.get_by_text("确认模拟派发",exact=True).wait_for()
        page.get_by_text("人工全检",exact=True).first.wait_for()
        page.get_by_text("确认模拟派发",exact=True).click()
        page.get_by_text("已派发 · PLAN",exact=False).first.wait_for()
        for _ in range(100):s.advance_missions()
        ms=[m for m in s.STATE["missions"] if m.get("planId")]
        assert len(ms)==6 and all(m["status"]=="completed" for m in ms)
        assert len(s.STATE["defects"])==2
        required_area=ms[0].get("coverage",{}).get("requiredAreaM2")
        assert required_area and required_area > 0, "计划任务应记录应检面积"
        post("/api/v1/evidence",dict(id=ms[0]["id"],reference="sample-1",accepted=True,
             coverage=dict(requiredAreaM2=required_area,validAreaM2=required_area,footprints=[])))
        assert s.load_state()["missions"][0].get("planId")
        page.goto(base+"/analysis/decision")
        try:
            page.get_by_text("sample-1",exact=False).first.wait_for()
        except Exception:
            print(page.inner_text(".app-main")[:900],errors,flush=True)
            raise
        if os.getenv("V43_SCREEN"):
            page.screenshot(path=os.environ["V43_SCREEN"])
        blocked=post("/api/v1/plans/preview",dict(road=2,available=["U01"],survey=True))
        assert len(blocked["comparison"][0]["missed"])==6 and not blocked["comparison"][2]["missed"]
        assert not errors,errors
        browser.close()
        print("V43_OK")
finally:
    http.shutdown()
    http.server_close()
