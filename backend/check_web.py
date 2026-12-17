# -*- coding: utf-8 -*-
"""新版前端（web/dist）托管冒烟：入口页与静态资源、SPA 回退、旧版 /legacy/ 兼容、接口闭环与登录模式。
安装了 Python Playwright 与 Chrome 时，再逐页打开新版界面检查路由与页面报错。
使用临时数据库与进程内服务，不影响演示数据。用法：python -B backend/check_web.py
"""
import atexit
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "web" / "dist"
if not (DIST / "index.html").is_file():
    sys.exit("未找到 web/dist，请先在 web/ 目录执行 npm run build")

# server 在导入时就会打开 PVOM_DB（默认 data/demo.db），必须先指向临时库
_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-web-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "web.db")
os.environ["PVOM_WEATHER_NOW"] = "2026-12-16T05:00:00Z"  # 固定冬季白天回放，验收与运行时间无关
sys.path.insert(0, str(ROOT / "backend"))

import server as s  # noqa: E402


def _cleanup():
    try:
        s.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)

ROUTES = {
    "/index": "光伏基地运行总览",
    "/inspection/weather": "气象监测",
    "/inspection/scene": "六方阵 · 三维跟踪",
    "/inspection/gis": "六方阵 · 场区作业",
    "/inspection/monitor": "组串级发电监测",
    "/inspection/missions": "任务中心",
    "/diagnosis/ai": "AI 缺陷诊断",
    "/diagnosis/orders": "工单中心",
    "/diagnosis/mobile": "移动端运维视图",
    "/analysis/decision": "智能巡检决策",
    "/analysis/cleaning": "积灰清洗决策",
    "/analysis/value": "降本增效驾驶舱",
    "/analysis/lab": "巡检调度与经济性",
    "/analysis/report": "运维分析报告",
    "/system/assets": "设备台账",
    "/system/pilot": "数据接入",
    "/system/integrations": "集成中心",
    "/system/console": "演示控制台",
    "/platform/user": "用户管理",
    "/platform/role": "角色权限",
    "/platform/notice": "通知公告",
    "/platform/config": "参数设置",
    "/platform/log": "操作日志",
}


class Client:
    def __init__(self, base):
        self.base = base
        self.token = ""

    def request(self, path, payload=None, method=None, headers=None):
        data, hdrs = None, dict(headers or {})
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
            method = method or "POST"
        if self.token:
            hdrs["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def call(self, path, payload=None, method=None):
        """接口调用：返回 data；非 0 code 视为失败"""
        status, _, body = self.request(path, payload, method)
        data = json.loads(body) if body else None
        if status != 200 or not isinstance(data, dict) or data.get("code") != 0:
            raise AssertionError(f"{path} -> HTTP {status} {data}")
        return data["data"]

    def login(self, username, password):
        self.token = self.call("/api/auth/login", {"username": username, "password": password})["token"]


def check_static(c):
    status, headers, body = c.request("/")
    html = body.decode("utf-8")
    assert status == 200 and "text/html" in headers.get("Content-Type", ""), "入口页"
    assert 'id="app"' in html and "/static/js/" in html, "入口页应为新版前端构建产物"
    assert "/app.js" not in html, "入口页不应是旧版页面"
    assets = sorted(set(re.findall(r'(?:src|href)="(/static/[^"]+)"', html)))
    assert assets, "入口页未引用任何构建资源"
    for asset in assets:
        status, headers, body = c.request(asset)
        assert status == 200 and len(body) > 100, f"静态资源 {asset}"
        assert "immutable" in headers.get("Cache-Control", ""), f"带哈希资源应长期缓存：{asset}"
        kind = headers.get("Content-Type", "")
        assert ("javascript" in kind) if asset.endswith(".js") else ("text/css" in kind), f"{asset} 的 Content-Type：{kind}"
    status, headers, body = c.request("/pv-sw.js")
    assert status == 200 and b"pvom-web-" in body, "离线外壳 Service Worker"
    assert "no-cache" in headers.get("Cache-Control", ""), "Service Worker 需每次校验更新"
    # history 路由回退到入口页
    for route in ("/inspection/monitor", "/platform/log"):
        status, headers, body = c.request(route)
        assert status == 200 and body == html.encode("utf-8"), f"SPA 回退 {route}"
    # 旧版前端仍可用
    status, headers, body = c.request("/legacy/")
    assert status == 200 and "/app.js" in body.decode("utf-8"), "旧版入口 /legacy/"
    status, headers, body = c.request("/app.js")
    assert status == 200 and "javascript" in headers.get("Content-Type", ""), "旧版脚本"
    # 未知接口与越界路径
    status, _, body = c.request("/api/not-exist")
    assert status == 404 and json.loads(body)["code"] == 404, "未知接口应返回 JSON 404"
    assert c.request("/static/js/missing.js")[0] == 404
    assert c.request("/../server.py")[0] == 404, "越界路径"
    print(f"static ok: {len(assets)} 个入口资源")


def wait_until(c, pick, timeout=40):
    end, last = time.time() + timeout, None
    while time.time() < end:
        last = pick(c.call("/api/state", method="GET"))
        if last:
            return last
        time.sleep(0.6)
    raise AssertionError(f"wait timeout, last={last}")


def check_loop(c):
    c.call("/api/sim/reset", {})
    c.call("/api/sim/trigger", {"scenario": "fuse"})
    wait_until(c, lambda st: next((a for a in st["alarms"] if a["status"] == "活动"), None))
    c.call("/api/missions", {"type": "inspect", "target": "A03"})
    defect = wait_until(c, lambda st: st["defects"][0] if st["defects"] else None)
    assert defect["stringId"] == "A03-S11", "缺陷应定位到台账目标组串"
    wo = c.call(f"/api/defects/{defect['id']}/confirm", {})
    wo_id = wo["id"]
    for action in ["dispatch", "accept", "arrive", "process", "complete"]:
        wo = c.call(f"/api/work-orders/{wo_id}/transition", {"action": action})
    done = wait_until(c, lambda st: next((w for w in st["workOrders"] if w["id"] == wo_id and w.get("verifyPassed")), None))
    wo = c.call(f"/api/work-orders/{wo_id}/transition", {"action": "close"})
    report = c.call("/api/report", method="GET")
    assert wo["status"] == "已关闭" and report["closedCount"] >= 1 and report["kpi"]["recoveredKwh"] > 0
    # 业务操作日志带操作者
    assert s.admin.setting("sim.inspectDuration") == 13, "参数默认值"
    print(f"loop ok: {wo['code']} 已关闭，日恢复 {report['kpi']['recoveredKwh']} kWh")


def check_login_mode(c):
    saved_admin, saved_roles = s.ADMIN, dict(s.ROLES)
    s.ADMIN = "check-admin"
    s.ROLES.update(admin="check-admin", operator="check-operator", viewer="check-viewer")
    s.admin.sync_env_accounts(s.ROLES)
    try:
        info = c.call("/api/auth/info")
        assert info["loginRequired"] and info["user"] is None, "设置 PVOM_ADMIN 后应要求登录"
        status, _, body = c.request("/")
        assert status == 200 and 'id="app"' in body.decode("utf-8"), "登录页入口不能被登录拦住"
        # 新前端的 401 不发起 Basic 质询（否则浏览器弹认证框）；旧版前端仍需要
        status, headers, _ = c.request("/api/state", headers={"Referer": c.base + "/index"})
        assert status == 401 and "WWW-Authenticate" not in headers, "新前端的 401 不应带 Basic 质询"
        status, headers, _ = c.request("/api/state", headers={"Referer": c.base + "/legacy/"})
        assert status == 401 and headers.get("WWW-Authenticate", "").startswith("Basic"), "旧版前端依赖 Basic 质询"
        assert c.request("/legacy/")[0] == 200, "旧版页面公开访问"

        c.login("operator", "check-operator")
        assert c.request("/api/state")[0] == 200
        assert c.request("/api/sim/reset", {})[0] == 403, "操作员不能重置演示"
        assert c.request("/api/system/users")[0] == 403, "操作员不能管理平台"

        c.login("admin", "check-admin")
        rows = c.call("/api/system/users")["rows"]
        assert {u["username"] for u in rows} >= {"admin", "operator", "viewer"}, "环境变量账号应出现在用户管理"
        created = c.call("/api/system/users", {"action": "create", "user": {
            "username": "check_user", "name": "自检账号", "role": "viewer", "status": "0", "password": "Check12345"}})
        c.login("check_user", "Check12345")
        c.call("/api/auth/password", {"oldPassword": "Check12345", "newPassword": "Check67890"})
        c.login("check_user", "Check67890")
        assert c.call("/api/auth/info")["user"]["role"] == "viewer"
        assert c.request("/api/missions", {"type": "inspect", "target": "A03"})[0] == 403, "只读用户不能创建任务"

        c.login("admin", "check-admin")
        notice = c.call("/api/system/notices", {"action": "create", "notice": {
            "title": "自检公告", "type": "公告", "content": "平台功能自检", "status": "0"}})
        c.call("/api/system/configs", {"items": [{"key": "sim.inspectDuration", "value": 25}]})
        assert s.admin.setting("sim.inspectDuration") == 25, "参数应即时生效"
        c.call("/api/system/configs", {"items": [{"key": "sim.inspectDuration", "value": 13}]})
        logs = c.call("/api/system/logs?keyword=check_user")["rows"]
        assert logs, "日志关键字搜索"
        c.call("/api/system/users", {"action": "delete", "userId": created["id"]})
        c.call("/api/system/notices", {"action": "delete", "id": notice["id"]})
        c.call("/api/auth/logout", {})
        assert c.request("/api/state")[0] == 401, "退出后令牌应失效"
        print("login mode ok: 登录 / 角色权限 / 用户 / 公告 / 参数 / 日志 / 退出")
    finally:
        c.token = ""
        s.ADMIN, s.WEB_DIST = saved_admin, s.WEB_DIST
        s.ROLES.clear()
        s.ROLES.update(saved_roles)


def check_pages(base):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("pages skipped: 未安装 Python Playwright（pip install playwright 后可逐页检查）")
        return
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(base + "/index")
        page.wait_for_selector(".pv-page", timeout=8000)
        push = "path => document.querySelector('#app').__vue_app__.config.globalProperties.$router.push(path)"
        for route, title in ROUTES.items():
            page.evaluate(push, route)
            # 等路由与首屏标题真正出现再断言，不用固定 sleep（懒加载 + 数据请求的耗时随机器浮动）
            try:
                page.wait_for_function(
                    "t => { const r = document.querySelector('#app').__vue_app__.config.globalProperties.$route;"
                    " const el = document.querySelector('.app-main');"
                    " return r.fullPath === t.path && el && el.innerText.slice(0, 160).includes(t.title); }",
                    arg={"path": route, "title": title}, timeout=8000)
            except Exception:
                pass  # 超时交给下面的断言报告实际内容与当前路由
            text = page.inner_text(".app-main")
            current = page.evaluate("() => document.querySelector('#app').__vue_app__.config.globalProperties.$route.fullPath")
            assert title in text[:120], f"{route} 应显示“{title}”，实际路由 {current}，内容：{text[:60]!r}"
            assert "页面迁移中" not in text, f"{route} 仍是占位页"
        # 暗色主题与窄屏下入口页可用
        page.evaluate(push, "/index")
        page.wait_for_function("() => { const el = document.querySelector('.app-main'); return el && el.innerText.includes('光伏基地运行总览'); }", timeout=8000)
        page.evaluate("() => document.querySelector('#app').__vue_app__.config.globalProperties.$pinia._s.get('settings').toggleTheme()")
        page.wait_for_function("() => document.documentElement.className.includes('dark')", timeout=4000)
        assert "dark" in page.evaluate("() => document.documentElement.className")
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_function("() => document.documentElement.scrollWidth <= window.innerWidth + 1", timeout=4000)
        assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), "窄屏不应出现横向滚动"
        browser.close()
    assert not errors, f"页面报错：{errors}"
    print(f"pages ok: {len(ROUTES)} 个路由无页面报错，暗色与窄屏可用")


def main():
    s.recalc_electrical()
    s.save_state()
    threading.Thread(target=s.simulation_loop, daemon=True).start()
    http = s.ThreadingHTTPServer(("127.0.0.1", 0), s.Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % http.server_port
    c = Client(base)
    try:
        check_static(c)
        check_loop(c)
        check_pages(base)
        check_login_mode(c)
    finally:
        http.shutdown()
        http.server_close()
    print("CHECK_WEB_OK")


if __name__ == "__main__":
    main()
