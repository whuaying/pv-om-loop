# -*- coding: utf-8 -*-
"""平台管理集成测试：会话鉴权、用户、公告、参数、日志与静态托管。进程内启动临时服务，不影响演示库。"""
import atexit
import base64
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# server 在导入时就会打开 PVOM_DB（默认 data/demo.db），必须先指向临时库，避免污染演示数据
_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-admin-db-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "admin.db")

_SAVED_PVOM_ADMIN = os.environ.get("PVOM_ADMIN")
import server as s  # noqa: E402


def _cleanup():
    try:
        s.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)


class RawResponse:
    """静态资源响应：call() 返回前已读完响应体，避免连接关闭后读不到内容。"""

    def __init__(self, headers, body):
        self.headers, self._body = headers, body

    def read(self):
        return self._body


class PlatformAdminTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="pvom-admin-")
        cls.saved_admin, cls.saved_roles, cls.saved_dist = s.ADMIN, dict(s.ROLES), s.WEB_DIST
        cls.saved_env_admin = os.environ.get("PVOM_ADMIN")
        os.environ["PVOM_ADMIN"] = "test-admin"
        s.ADMIN = "test-admin"
        s.ROLES.update(admin="test-admin", operator="test-operator", viewer="test-viewer")
        s.admin.sync_env_accounts(s.ROLES)
        s.reset_state()
        cls.srv = s.ThreadingHTTPServer(("127.0.0.1", 0), s.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_port

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        s.ADMIN, s.WEB_DIST = cls.saved_admin, cls.saved_dist
        if cls.saved_env_admin is None: os.environ.pop("PVOM_ADMIN", None)
        else: os.environ["PVOM_ADMIN"] = cls.saved_env_admin
        s.ROLES.clear()
        s.ROLES.update(cls.saved_roles)
        cls.tmp.cleanup()

    def setUp(self):
        s.admin._FAILURES.clear()
        s.admin._SESSIONS.clear()

    @staticmethod
    def _decode(payload):
        """接口返回 JSON；静态资源的 404 是 HTML，原样返回便于断言。"""
        try:
            return json.loads(payload) if payload else None
        except ValueError:
            return payload.decode("utf-8", "replace")

    def call(self, path, data=None, auth=None, expected=200, raw=False):
        body = json.dumps(data).encode() if data is not None else None
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = auth
        try:
            with urlopen(Request(self.base + path, data=body, headers=headers), timeout=5) as res:
                self.assertEqual(res.status, expected)
                payload = res.read()
                return RawResponse(res.headers, payload) if raw else self._decode(payload)
        except HTTPError as exc:
            if exc.code != expected:
                raise
            return self._decode(exc.read())

    @staticmethod
    def basic(role):
        return "Basic " + base64.b64encode(("%s:test-%s" % (role, role)).encode()).decode()

    def login(self, username, password, expected=200):
        return self.call("/api/auth/login", {"username": username, "password": password}, expected=expected)

    def test_session_auth_and_basic_compatibility(self):
        info = self.call("/api/auth/info")["data"]
        self.assertTrue(info["loginRequired"])
        self.assertIsNone(info["user"])
        self.assertFalse(info["captchaEnabled"])
        self.call("/api/state", expected=401)
        self.call("/api/system/users", expected=401)

    def test_dataset_samples_require_login_and_viewer_remains_read_only(self):
        self.assertEqual(self.call("/api/evidence-datasets")["data"][0]["id"], "raptor_infrared")
        self.call("/api/evidence-datasets/status", expected=401)
        self.call("/api/evidence-datasets/samples?dataset_id=raptor_infrared", expected=401)
        viewer = self.basic("viewer")
        status = self.call("/api/evidence-datasets/status", auth=viewer, expected=200)
        self.assertNotIn("raw_manifest", json.dumps(status))
        self.assertNotIn("normalized_manifest", json.dumps(status))
        self.call("/api/evidence-datasets/prepare", {"dataset_id": "dm_pv", "source_path": "missing"},
                  auth=viewer, expected=403)
        self.call("/api/tokendance/auth-url", {}, auth=self.basic("operator"), expected=403)
        self.call("/api/tokendance/auth-url", {}, auth=self.basic("admin"), expected=400)
        # 兑换码属于管理员能力：operator/viewer 即使能做研判也不能调用。
        self.call("/api/tokendance/redeem", {"code": "PROMO"}, auth=self.basic("operator"), expected=403)
        self.call("/api/tokendance/redeem", {"code": "PROMO"}, auth=self.basic("viewer"), expected=403)
        self.call("/api/tokendance/status", expected=401)
        self.call("/api/tokendance/status", auth=viewer, expected=200)
        self.call("/api/tokendance/chat", {"confirm_context": True}, auth=viewer, expected=403)
        self.call("/api/tokendance/status", expected=401)
        self.call("/api/tokendance/status", auth=self.basic("viewer"), expected=200)
        old_service = s.TOKENDANCE_API
        old_td_app = os.environ.get("PVOM_TOKENDANCE_APP_URL")
        old_td_callback = os.environ.get("PVOM_TOKENDANCE_CALLBACK_URL")
        import tokendance
        old_origin_resolver = tokendance.app_url_for_origin
        tokendance.app_url_for_origin = lambda origin=None: "app://pvom-desktop"
        os.environ["PVOM_TOKENDANCE_APP_URL"] = "app://pvom-desktop"
        os.environ["PVOM_TOKENDANCE_CALLBACK_URL"] = "https://ops.example.com/api/tokendance/callback"
        class MockTokenService:
            def chat(self, payload, app_url=None, **kwargs):
                self.payload = payload
                return {"status": "completed", "request_id": "request-12345678", "model": payload["model"],
                        "app_url": app_url, "content": "仅供人工复核", "cost": 1, "reference_cost": 2}
        mock = MockTokenService()
        s.TOKENDANCE_API = mock
        try:
            s.admin._SESSIONS.clear()
            operator = "Bearer " + self.login("operator", "test-operator")["data"]["token"]
            context_preview = self.call("/api/tokendance/chat", {"kind": "fuse", "question": "分析当前证据",
                "confirm_context": False}, auth=operator, expected=200)
            self.assertEqual(context_preview["data"]["status"], "preview")
            self.call("/api/tokendance/chat", {"kind":"fuse","confirm_context":True,"evidence_snapshot_sha256":"stale"}, auth=operator, expected=409)
            preview = self.call("/api/tokendance/chat", {"evidence_snapshot_sha256":context_preview["data"]["evidence_snapshot_sha256"],"kind": "fuse", "question": "分析当前证据",
                "confirm_context": True}, auth=operator, expected=200)
            self.assertEqual(preview["data"]["content"], "仅供人工复核")
            self.assertEqual(preview["data"]["app_url"], "app://pvom-desktop")
        finally:
            s.TOKENDANCE_API = old_service
            tokendance.app_url_for_origin = old_origin_resolver
            if old_td_app is None: os.environ.pop("PVOM_TOKENDANCE_APP_URL", None)
            else: os.environ["PVOM_TOKENDANCE_APP_URL"] = old_td_app
            if old_td_callback is None: os.environ.pop("PVOM_TOKENDANCE_CALLBACK_URL", None)
            else: os.environ["PVOM_TOKENDANCE_CALLBACK_URL"] = old_td_callback

        # 401 只对旧版前端（/legacy/，依赖浏览器 Basic 弹窗）发起质询；新前端的 401 不能带
        # WWW-Authenticate，否则浏览器会弹出认证框并阻塞后续请求
        def challenge(referer):
            req = Request(self.base + "/api/state", headers={"Referer": self.base + referer})
            try:
                with urlopen(req, timeout=5) as res:
                    return res.headers.get("WWW-Authenticate")
            except HTTPError as exc:
                return exc.headers.get("WWW-Authenticate")

        self.assertIsNone(challenge("/index"))
        self.assertIn("Basic", challenge("/legacy/"))
        wrong = self.login("operator", "wrong-pass1", expected=400)
        self.assertEqual(wrong["message"], "账号或密码错误")

        bearer = "Bearer " + self.login("operator", "test-operator")["data"]["token"]
        info = self.call("/api/auth/info", auth=bearer)["data"]
        self.assertEqual(info["user"]["role"], "operator")
        self.assertIn("order:transition", info["permissions"])
        self.assertEqual(self.call("/api/state", auth=bearer)["code"], 0)
        # 操作员不能重置演示、注入场景或管理平台
        self.call("/api/sim/trigger", {"scenario": "fuse"}, auth=bearer, expected=403)
        self.call("/api/sim/reset", {}, auth=bearer, expected=403)
        self.call("/api/system/users", auth=bearer, expected=403)
        self.call("/api/system/notices", {"action": "delete", "id": "n-x"}, auth=bearer, expected=403)
        self.call("/api/missions", {"type": "inspect", "target": "A03"}, auth=bearer)

        self.call("/api/auth/logout", {}, auth=bearer)
        self.call("/api/state", auth=bearer, expected=401)
        self.call("/api/state", auth="Bearer not-a-session", expected=401)
        # 环境变量 Basic 认证保持可用
        self.assertEqual(self.call("/api/state", auth=self.basic("admin"))["code"], 0)
        self.call("/api/sim/reset", {}, auth=self.basic("viewer"), expected=403)

    def test_login_lockout_after_repeated_failures(self):
        for _ in range(5):
            self.login("viewer", "bad-password", expected=400)
        locked = self.login("viewer", "test-viewer", expected=400)
        self.assertIn("失败次数过多", locked["message"])

    def test_user_management_guards(self):
        admin = "Bearer " + self.login("admin", "test-admin")["data"]["token"]
        rows = self.call("/api/system/users", auth=admin)["data"]["rows"]
        self.assertEqual({u["username"] for u in rows}, {"admin", "operator", "viewer"})
        self.assertTrue(all("password" not in u for u in rows))
        self.assertEqual(self.call("/api/system/users?role=viewer", auth=admin)["data"]["total"], 1)

        form = {"username": "zhang_san", "name": "张三", "role": "operator", "status": "0"}
        self.call("/api/system/users", {"action": "create", "user": dict(form, password="short")}, auth=admin, expected=400)
        self.call("/api/system/users", {"action": "create", "user": dict(form, username="bad name", password="Secret1234")}, auth=admin, expected=400)
        created = self.call("/api/system/users", {"action": "create", "user": dict(form, password="Secret1234")}, auth=admin)["data"]
        self.assertEqual(created["source"], "db")
        self.call("/api/system/users", {"action": "create", "user": dict(form, password="Secret1234")}, auth=admin, expected=400)
        uid = created["id"]

        user = "Bearer " + self.login("zhang_san", "Secret1234")["data"]["token"]
        self.call("/api/system/auth-does-not-exist", expected=401)
        self.call("/api/system/auth-does-not-exist", auth=user, expected=404)
        self.call("/api/auth/password", {"oldPassword": "Secret1234", "newPassword": "Another123"}, auth=user)
        self.login("zhang_san", "Secret1234", expected=400)
        self.assertEqual(self.call("/api/auth/password", {"oldPassword": "Another123", "newPassword": "Another123"}, auth=user, expected=400)["code"], 400)

        rename = dict(form, username="other_name")
        self.call("/api/system/users", {"action": "update", "userId": uid, "user": rename}, auth=admin, expected=400)
        env_role = {"action": "update", "userId": rows[[u["username"] for u in rows].index("viewer")]["id"],
                    "user": {"username": "viewer", "name": "只读用户", "role": "admin", "status": "0"}}
        self.call("/api/system/users", env_role, auth=admin, expected=400)
        self.call("/api/system/users", {"action": "resetPassword", "userId": rows[0]["id"], "password": "Secret1234"}, auth=admin, expected=400)
        admin_id = next(u["id"] for u in rows if u["username"] == "admin")
        self.call("/api/system/users", {"action": "delete", "userId": admin_id}, auth=admin, expected=400)
        self.call("/api/system/users", {"action": "changeStatus", "userId": admin_id, "status": "1"}, auth=admin, expected=400)
        self.call("/api/system/users", {"action": "update", "userId": admin_id, "user": {"username": "admin", "name": "管理员", "role": "admin", "status": "1"}}, auth=admin, expected=400)

        # 停用后该账号的会话立即失效
        self.call("/api/system/users", {"action": "changeStatus", "userId": uid, "status": "1"}, auth=admin)
        self.call("/api/state", auth=user, expected=401)
        self.login("zhang_san", "Another123", expected=400)
        self.call("/api/system/users", {"action": "changeStatus", "userId": uid, "status": "0"}, auth=admin)
        self.call("/api/system/users", {"action": "resetPassword", "userId": uid, "password": "Reset12345"}, auth=admin)
        self.login("zhang_san", "Reset12345")
        self.assertTrue(self.call("/api/system/users", {"action": "delete", "userId": uid}, auth=admin)["data"])
        self.login("zhang_san", "Reset12345", expected=400)

        roles = self.call("/api/system/roles", auth=admin)["data"]
        self.assertEqual([r["key"] for r in roles], ["admin", "operator", "viewer", "local"])
        self.assertFalse(next(x for x in roles[2]["scopes"] if x["key"] == "order.handle")["allowed"])
        self.assertTrue(next(x for x in roles[1]["scopes"] if x["key"] == "order.handle")["allowed"])

    def test_local_mode_needs_no_login(self):
        s.ADMIN = ""
        try:
            info = self.call("/api/auth/info")["data"]
            self.assertFalse(info["loginRequired"])
            self.assertEqual(info["roles"], ["local"])
            self.assertEqual(info["permissions"], ["*:*:*"])
            self.assertEqual(self.call("/api/system/users")["code"], 0)
            self.assertEqual(self.call("/api/sim/reset", {})["code"], 0)
        finally:
            s.ADMIN = "test-admin"

    def test_notices_visible_by_status(self):
        admin = "Bearer " + self.login("admin", "test-admin")["data"]["token"]
        notice = self.call("/api/system/notices", {"action": "create", "notice": {"title": "计划检修", "type": "公告", "content": "明日 10 点升压站检修", "status": "0"}}, auth=admin)["data"]
        self.call("/api/system/notices", {"action": "create", "notice": {"title": "", "type": "公告", "content": "x", "status": "0"}}, auth=admin, expected=400)
        viewer = self.basic("viewer")
        visible = lambda auth=None: [n["id"] for n in self.call("/api/system/notices", auth=auth)["data"]]
        # 用例间共用一个库：只断言本条公告的可见性
        self.assertIn(notice["id"], visible(viewer))
        self.call("/api/system/notices", {"action": "update", "id": notice["id"], "notice": {"title": "计划检修", "type": "通知", "content": "检修完成", "status": "1"}}, auth=admin)
        self.assertNotIn(notice["id"], visible(viewer))
        self.assertIn(notice["id"], visible(admin))
        managed = self.call("/api/system/notices", auth=admin)["data"]
        self.assertEqual(next(n for n in managed if n["id"] == notice["id"])["type"], "通知")
        self.assertTrue(self.call("/api/system/notices", {"action": "delete", "id": notice["id"]}, auth=admin)["data"])

    def test_any_role_can_change_own_password(self):
        admin = "Bearer " + self.login("admin", "test-admin")["data"]["token"]
        created = self.call("/api/system/users", {"action": "create", "user": {
            "username": "reader_one", "name": "只读账号", "role": "viewer", "status": "0", "password": "Reader1234"}}, auth=admin)["data"]
        reader = "Bearer " + self.login("reader_one", "Reader1234")["data"]["token"]
        # 只读用户没有业务写权限，但本人改密属于自助操作
        self.call("/api/missions", {"type": "inspect", "target": "A03"}, auth=reader, expected=403)
        self.call("/api/auth/password", {"oldPassword": "Reader1234", "newPassword": "Reader5678"}, auth=reader)
        self.login("reader_one", "Reader5678")
        self.call("/api/system/users", {"action": "delete", "userId": created["id"]}, auth=admin)

    def test_session_follows_password_and_role_changes(self):
        admin = "Bearer " + self.login("admin", "test-admin")["data"]["token"]
        created = self.call("/api/system/users", {"action": "create", "user": {
            "username": "sess_user", "name": "会话测试", "role": "operator", "status": "0", "password": "Sess12345"}}, auth=admin)["data"]
        uid = created["id"]
        token_a = self.login("sess_user", "Sess12345")["data"]["token"]
        token_b = self.login("sess_user", "Sess12345")["data"]["token"]
        a, b = "Bearer " + token_a, "Bearer " + token_b

        # 本人改密：当前会话继续可用，其余设备上的旧会话立即失效
        self.call("/api/auth/password", {"oldPassword": "Sess12345", "newPassword": "Sess67890"}, auth=a)
        self.assertEqual(self.call("/api/auth/info", auth=a)["data"]["user"]["username"], "sess_user")
        self.call("/api/state", auth=b, expected=401)
        self.login("sess_user", "Sess12345", expected=400)

        # 管理员调低角色：已有会话立即按新角色鉴权，不必等过期或重新登录
        self.call("/api/system/users", {"action": "update", "userId": uid, "user": {
            "username": "sess_user", "name": "会话测试", "role": "viewer", "status": "0"}}, auth=admin)
        self.assertEqual(self.call("/api/auth/info", auth=a)["data"]["user"]["role"], "viewer")
        self.call("/api/missions", {"type": "inspect", "target": "A01"}, auth=a, expected=403)

        # 管理员重置密码：该账号所有会话失效
        self.call("/api/system/users", {"action": "resetPassword", "userId": uid, "password": "Reset12345"}, auth=admin)
        self.call("/api/state", auth=a, expected=401)
        token_c = "Bearer " + self.login("sess_user", "Reset12345")["data"]["token"]
        self.call("/api/system/users", {"action": "delete", "userId": uid}, auth=admin)
        self.call("/api/state", auth=token_c, expected=401)

    def test_configs_drive_simulation_and_rule(self):
        admin = self.basic("admin")
        defaults = self.call("/api/system/configs", auth=admin)["data"]
        self.assertEqual({c["key"]: c["value"] for c in defaults},
                         {"sim.inspectDuration": 13, "sim.verifyDuration": 9, "rule.lowCurrentPercent": 20,
                          "weather.source": "sim", "weather.lat": 40.656908, "weather.lon": 107.677878,
                          "weather.coordSource": "007 公开遥感估算场界中心（未测绘校准）",
                          "weather.ecUrl": "https://api.open-meteo.com/v1/forecast",
                          "weather.model": "ecmwf_ifs", "weather.replayNow": "",
                          "weather.flightWind": 8, "weather.flightGust": 12,
                          "weather.flightRain": 0.1, "weather.flightVis": 1, "weather.autoDust": False})
        # 气象参数校验：select 取值受限
        self.call("/api/system/configs", {"items": [{"key": "weather.source", "value": "bogus"}]}, auth=admin, expected=400)
        self.call("/api/system/configs", {"items": [{"key": "weather.model", "value": "ecmwf_aifs"}]}, auth=admin, expected=400)
        self.call("/api/system/configs", {"items": [{"key": "sim.inspectDuration", "value": 500}]}, auth=admin, expected=400)
        saved = self.call("/api/system/configs", {"items": [{"key": "sim.inspectDuration", "value": 25}, {"key": "rule.lowCurrentPercent", "value": 30}]}, auth=admin)["data"]
        try:
            self.assertEqual({c["key"]: c["value"] for c in saved}["sim.inspectDuration"], 25)
            self.assertEqual(s.create_mission({"type": "inspect", "target": "A01"})["duration"], 25)
            self.assertEqual(s.create_mission({"type": "verify", "workOrderId": "WO-X"}, internal=True)["duration"], 9)
            evidence = s.current_evidence()
            self.assertEqual((evidence["thresholdPct"], evidence["cutoff"]), (30, evidence["median"] * 0.3))
        finally:
            self.call("/api/system/configs", {"items": [{"key": "sim.inspectDuration", "value": 13}, {"key": "rule.lowCurrentPercent", "value": 20}]}, auth=admin)
        self.call("/api/system/configs", {"items": [{"key": "sim.verifyDuration", "value": 5}]}, auth=self.basic("operator"), expected=403)

    def test_logs_listing_and_reset_keeps_platform_data(self):
        admin = "Bearer " + self.login("admin", "test-admin")["data"]["token"]
        s.DB.audit("request", "viewer /api/legacy-row")
        s.DB.audit("api_error", json.dumps({"user": "管理员", "role": "admin", "ip": "127.0.0.1", "detail": "boom"}))
        legacy = self.call("/api/system/logs?action=request&keyword=legacy-row", auth=admin)["data"]["rows"][0]
        self.assertEqual((legacy["role"], legacy["path"], legacy["title"]), ("viewer", "/api/legacy-row", "接口请求"))
        errors = self.call("/api/system/logs?action=api_error", auth=admin)["data"]["rows"][0]
        self.assertEqual((errors["status"], errors["detail"], errors["user"]), ("异常", "boom", "管理员"))
        self.call("/api/sim/reset", {}, auth=admin)
        reset = self.call("/api/system/logs?action=reset", auth=admin)["data"]["rows"][0]
        # 业务操作行带操作者：管理员重置演示
        self.assertEqual((reset["role"], reset["detail"]), ("admin", "demo state"))
        self.assertTrue(reset["user"])
        self.assertEqual(self.call("/api/system/logs?role=viewer&action=reset", auth=admin)["data"]["total"], 0)
        page = self.call("/api/system/logs?size=2&page=2", auth=admin)["data"]
        self.assertEqual((len(page["rows"]), page["total"] > 2), (2, True))

        self.call("/api/system/notices", {"action": "create", "notice": {"title": "保留", "type": "通知", "content": "平台配置", "status": "0"}}, auth=admin)
        self.call("/api/system/configs", {"items": [{"key": "sim.verifyDuration", "value": 15}]}, auth=admin)
        s.reset_state()
        self.assertEqual(len(self.call("/api/system/notices", auth=admin)["data"]), 1)
        self.assertEqual(s.admin.setting("sim.verifyDuration"), 15)
        self.assertEqual(len(self.call("/api/system/users", auth=admin)["data"]["rows"]), 3)
        self.call("/api/system/configs", {"items": [{"key": "sim.verifyDuration", "value": 9}]}, auth=admin)

        self.assertTrue(self.call("/api/system/logs/clear", {}, auth=admin)["data"])
        remaining = self.call("/api/system/logs", auth=admin)["data"]
        self.assertEqual((remaining["total"], remaining["rows"][0]["action"]), (1, "log_clear"))

    def test_static_routes_serve_new_and_legacy(self):
        res = self.call("/legacy/", raw=True)
        html = res.read().decode("utf-8")
        self.assertIn("系统加载中", html)
        self.assertIn("/app.js", html)
        self.assertIn("javascript", self.call("/app.js", raw=True).headers["Content-Type"])
        self.assertIn("text/css", self.call("/styles.css", raw=True).headers["Content-Type"])

        dist = Path(self.tmp.name) / "dist"
        (dist / "static" / "js").mkdir(parents=True)
        (dist / "index.html").write_text("<html>new-ui</html>", encoding="utf-8")
        (dist / "static" / "js" / "app-abc.js").write_text("console.log(1)", encoding="utf-8")
        s.WEB_DIST = dist
        try:
            self.assertIn("new-ui", self.call("/", raw=True).read().decode("utf-8"))
            self.assertIn("new-ui", self.call("/diagnosis/orders", raw=True).read().decode("utf-8"))
            asset = self.call("/static/js/app-abc.js", raw=True)
            self.assertIn("immutable", asset.headers["Cache-Control"])
            self.assertIn("javascript", asset.headers["Content-Type"])
            self.call("/../server.py", expected=404)
            self.call("/static/js/missing.js", expected=404)
        finally:
            s.WEB_DIST = self.saved_dist
        self.assertIn("系统加载中", self.call("/", raw=True).read().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
