"""End-to-end mapping check. Uses a fresh database, never the user's demo."""
import os, sys, json, threading, tempfile, subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    for name in list(os.environ):
        if name.startswith("PVOM_"):
            del os.environ[name]
    os.environ["PVOM_DB"]=str(Path(td)/"wiring.db")
    import server as s
    h=s.ThreadingHTTPServer(("127.0.0.1",0),s.Handler)
    threading.Thread(target=h.serve_forever,daemon=True).start()
    try:
        s.reset_state()
        def fault():
            s.trigger_scenario("fuse")
            s.create_mission({"target":"A03"})
            for _ in range(16):
                s.advance_missions()
            return s.create_work_order({"defectId":s.STATE["defects"][0]["id"]})
        fault()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="chrome")
            p=browser.new_page(viewport={"width":1440,"height":900})
            errors=[]
            p.on("pageerror",lambda exc:errors.append(str(exc)))
            p.set_default_timeout(5500)
            p.goto("http://127.0.0.1:"+str(h.server_port)+"/legacy/")
            assert "巡检复核" in p.locator(".current-proof").inner_text()
            p.locator(".asset-notice").click()
            assert p.locator('[name=mppt]').input_value()=="MPPT03"
            p.screenshot(path=root/"docs/preview-v31/asset-book.png")
            version=s.STATE["assetBook"]["revision"]
            p.locator('[name=mppt]').fill("MPPT02")
            p.get_by_text("预览修改",exact=True).click()
            p.wait_for_selector(".changes")
            assert s.target_string()["mppt"]=="MPPT03"
            p.get_by_text("确认保存",exact=True).click()
            p.wait_for_selector("[role=status]")
            code="PVB-A03-INV07-MPPT02-S11"
            assert s.target_string()["deviceCode"]==code
            assert len(s.same_mppt_strings(s.target_string()))==5
            for view in ("overview","monitor","gis","ai","orders","mobile","report"):
                p.evaluate("v=>App.setView(v)",view)
                body=p.inner_text("main")
                if view in ("overview", "monitor"):
                    proof = p.locator(".current-proof").inner_text()
                    assert "同组 5 路" in proof and "中位数 × 20%" in proof and "MPPT02" in proof, proof
                    assert ("台账变更后重算" if view=="overview" else "实时采样") in proof
                assert "MPPT02" in body,view
                if view not in ("monitor",):
                    assert "MPPT03" not in body,view
            with p.expect_download() as d:
                p.get_by_text("导出工单CSV",exact=True).click()
            assert code in d.value.path().read_text(encoding="utf-8-sig")
            p.evaluate("App.setView('assets')")
            p.locator('input[type=file]').set_input_files(dict(name="assets.csv",mimeType="text/csv",buffer=b"id,inverter,mppt,module\nA03-S05,INV-09,MPPT02,M-011"))
            p.wait_for_selector(".changes")
            p.get_by_text("确认保存",exact=True).click()
            p.wait_for_selector("[role=status]")
            assert len(s.same_mppt_strings(s.target_string()))==4
            data=[{"id":"A03-S05","inverter":"INV-07","mppt":"MPPT02","module":"M-011"}]
            p.locator('input[type=file]').set_input_files(dict(name="rows.json",mimeType="application/json",buffer=json.dumps(data).encode()))
            p.wait_for_selector(".changes")
            p.get_by_text("确认保存",exact=True).click()
            p.wait_for_selector("[role=status]")
            assert len(s.same_mppt_strings(s.target_string()))==5
            p.get_by_text("预览恢复全部样例",exact=True).click()
            p.wait_for_selector(".changes")
            p.get_by_text("取消",exact=True).click()
            assert s.target_string()["mppt"]=="MPPT02"
            p.get_by_text("仅恢复本串样例",exact=True).click()
            p.wait_for_selector(".changes")
            p.get_by_text("确认保存",exact=True).click()
            p.wait_for_selector("[role=status]")
            assert s.target_string()["mppt"]=="MPPT03"
            p.locator('[name=mppt]').fill("MPPT02")
            p.get_by_text("预览修改",exact=True).click()
            p.get_by_text("确认保存",exact=True).click()
            p.wait_for_selector("[role=status]")
            for width in (390,1280,1920):
                p.set_viewport_size({"width":width,"height":844})
                assert p.evaluate("document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth")
            assert not errors,errors
            browser.close()
        good={"id":"A03-S11","inverter":"INV-07","mppt":"MPPT03","module":"M-018"}
        for rows,rev in [([good],version),([good,good],None),([good,dict(good,id="x")],None),([dict(good,mppt="0")],None)]:
            try:
                s.configure_assets({"revision":rev or s.STATE["assetBook"]["revision"],"rows":rows})
                raise AssertionError("bad batch accepted")
            except ValueError:
                assert s.target_string()["deviceCode"]==code
        s.reset_state()
        wo=fault()
        assert wo["deviceCode"]==code
        for action in ["dispatch","accept","arrive","process","complete"]:
            s.transition_work_order(wo["id"],action)
        for _ in range(15):s.advance_missions()
        s.transition_work_order(wo["id"],"close")
        s.configure_assets({"revision":s.STATE["assetBook"]["revision"],"rows":[good]})
        assert s.STATE["workOrders"][0]["deviceCode"]==code
        s.configure_assets({"revision":s.STATE["assetBook"]["revision"],"rows":[dict(good,mppt="MPPT02")]})
        s.trigger_scenario("fuse")
        s.STATE["alarms"][0]["location"]="legacy MPPT03"
        s.save_state()
        proc=subprocess.run([sys.executable,"-B","-c","import server as s;assert s.target_string()['mppt']=='MPPT02';assert s.STATE['assetBook']['corrected'];assert 'MPPT02' in s.STATE['alarms'][0]['location']"],cwd=root/"backend",check=True)
        s.target_string()["mppt"]="BAD"
        s.save_state()
        try:
            s.load_state()
            raise AssertionError("invalid stored channel accepted")
        except ValueError as exc:
            assert "mppt" in str(exc)
        print("ASSET_BOOK_OK")
    finally:
        h.shutdown()
        h.server_close()
        s.DB.conn.close()
