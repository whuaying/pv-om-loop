"""V4 regression in a temporary SQLite instance."""
import os, tempfile, threading
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
    for k in list(os.environ):
        if k.startswith("PVOM_"):
            del os.environ[k]
    os.environ["PVOM_DB"]=str(Path(td)/"test.db")
    os.environ["PVOM_WEATHER_NOW"]="2026-12-16T05:00:00Z"  # 冬季白天，回放时刻固定使验收与运行时间无关
    import server as s
    from teamkit.weather import provider
    s.reset_state()
    s.trigger_scenario("dust")
    with patch.object(provider,"build",side_effect=ValueError):
        assert "forecast" not in s.decision.context(s.STATE)
        try:
            s.preview_plan({})
            raise AssertionError("no weather")
        except ValueError: pass
    assert len(s.preview_plan({"available":[]})["pending"])==2
    single=s.preview_plan({"available":["U01"]})
    assert single["routes"][1]["startSec"]==single["routes"][0]["endSec"]
    s.trigger_scenario("fuse")
    try:
        s.commit_plan(dict(single,idempotencyKey="old"))
        raise AssertionError("stale")
    except s.PlanConflict: pass
    h=s.ThreadingHTTPServer(("127.0.0.1",0),s.Handler)
    threading.Thread(target=h.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="chrome")
            page=browser.new_page(viewport={"width":1440,"height":900})
            errors=[]
            page.on("pageerror",lambda exc:errors.append(str(exc)))
            page.set_default_timeout(4000)
            page.goto("http://127.0.0.1:"+str(h.server_port)+"/legacy/")
            def click(label):
                page.get_by_text(label,exact=True).filter(visible=True).first.click()
            page.locator("main [data-view=decision]").click()
            page.wait_for_selector(".dmap svg")
            click("预演排程")
            page.wait_for_selector("text=确认模拟派发")
            p=page.evaluate("Decision.plan")
            assert len(p["routes"])==3 and p["routes"][0]["arrayId"]=="A03"
            assert len({r["droneId"] for r in p["routes"]})==2
            if os.environ.get("V4_SCREEN"):
                page.screenshot(path=os.environ["V4_SCREEN"])
            click("确认模拟派发")
            page.wait_for_selector("text=已派发 · PLAN")
            committed=s.commit_plan(dict(p,idempotencyKey=p["previewId"]))
            assert len(committed["missionIds"])==3
            assert len([m for m in s.STATE["missions"] if m.get("planId")])==3
            assert s.DB.get_meta("plan:"+committed["planId"])==committed
            for view in ("decision","cleaning","value"):
                if view!="decision":page.evaluate("v=>App.setView(v)",view)
                for width in (390,1440):
                    page.set_viewport_size({"width":width,"height":900})
                    assert page.evaluate("document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth"),view
                if view=="cleaning":
                    assert page.inner_text("main").count("建议清洗")==3
                    if os.environ.get("WASH_SCREEN"):
                        page.wait_for_function("!Cleaning.loading")
                        page.wait_for_function("getComputedStyle(document.querySelector('#toast')).opacity==='0'",timeout=6500)
                        page.screenshot(path=os.environ["WASH_SCREEN"])
                    page.locator("#washParams summary").click()
                    page.locator("input[name='13']").fill("1")
                    page.locator("input[name='12']").fill("100")
                    assert "本周期暂缓清洗" in page.inner_text("main")
                    page.locator("input[name='13']").fill("0")
                    page.locator("input[name='4']").fill("50000")
                    assert "暂缓清洗" in page.inner_text("main")
                if view=="value":
                    assert "11,280" in page.inner_text("main")
                    page.locator("input[name='11']").fill("50000")
                    assert "—" in page.inner_text("main")
            assert not errors,errors
            browser.close()
        for _ in range(80):
            s.advance_missions()
            if any(m.get("planId") and m.get("scenario")=="dust" and m["status"]!="completed" for m in s.STATE["missions"]):
                assert not any(d["thermalKind"]=="dust" for d in s.STATE["defects"])
        assert sorted(d["thermalKind"] for d in s.STATE["defects"])==["dust","fuse"]
        print("V4_OK")
    finally:
        h.shutdown()
        h.server_close()
        s.DB.conn.close()
