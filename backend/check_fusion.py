"""Chrome acceptance against a disposable database, with no live integrations."""
import os
import threading
from playwright.sync_api import sync_playwright
from check_web import s

s.reset_state()
s.trigger_scenario("fuse")
initial_ids=[m["id"] for m in s.STATE["missions"]]
http=s.ThreadingHTTPServer(("127.0.0.1",0),s.Handler)
threading.Thread(target=http.serve_forever,daemon=True).start()
base=f"http://127.0.0.1:{http.server_port}"
try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome")
        page=browser.new_page(viewport={"width":1440,"height":950})
        errors=[]
        page.on("pageerror",lambda exc:errors.append(str(exc)))
        page.set_default_timeout(7000)
        page.goto(base+"/diagnosis/ai")
        def click(text):
            page.get_by_text(text,exact=True).first.click()
        def verdict(text):
            page.locator(".verdict").filter(has_text=text).wait_for()
        try:
            verdict("单源初筛")
            page.locator("summary").filter(has_text="数据源设置").click()
            click("全部停用")
            verdict("缺少直接证据")
            click("仅电流")
            verdict("单源初筛")
            click("保存全站配置")
            page.get_by_text("已保存，后续诊断使用新配置").first.wait_for()
            page.reload()
            verdict("单源初筛")
            assert page.locator(".source.off").count()==5
            click("扩展数据源与判读登记")
            page.get_by_placeholder("来源名称，如人工巡检").fill("人工巡检")
            click("添加并启用")
            page.locator("summary").filter(has_text="数据源设置").click()
            page.locator(".source").filter(has_text="人工巡检").wait_for()
            page.locator("details .el-select").nth(0).click()
            page.locator(".el-select-dropdown__item:visible").filter(has_text="人工巡检").click()
            page.locator("details .el-select").nth(1).click()
            page.locator(".el-select-dropdown__item:visible").filter(has_text="断路或接触异常").click()
            page.get_by_placeholder("证据编号或记录号").fill("DEMO-01")
            click("登记本告警证据")
            verdict("多源一致")
            click("扩展数据源与判读登记")
            if os.getenv("FUSION_SCREEN"):
                page.locator(".el-message").first.wait_for(state="hidden")
                page.screenshot(path=os.environ["FUSION_SCREEN"])
            click("归档为待确认缺陷")
            page.locator(".ai-defect").wait_for()
            assert initial_ids==[m["id"] for m in s.STATE["missions"]] and len(s.STATE["defects"])==1
            assert not page.locator(".pv-evidence-box").count()
            assert not s.STATE["defects"][0]["ivCurve"]
            page.set_viewport_size({"width":390,"height":844})
            page.reload()
            verdict("多源一致")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+2")
            click("扩展数据源与判读登记")
            click("移除 人工巡检")
            page.get_by_role("button",name="移除",exact=True).click()
            verdict("单源初筛")
            assert len(s.load_state()["defects"][0]["fusion"]["used"])==2
            assert page.locator(".ai-score-text").filter(has_text="DEMO-01").count()==1
            assert not errors, errors
            print("FUSION_OK")
        except Exception:
            print(page.locator("body").inner_text()[:850],errors,flush=True)
            raise
        finally:
            browser.close()
finally:
    http.shutdown()
    http.server_close()
