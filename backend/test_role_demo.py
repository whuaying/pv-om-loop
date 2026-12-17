"""仅在本机启动独立进程，验证路演账号与常规登录隔离。"""
import http.client
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PRESET = "/api/demo/preset"


class RoleDemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="pvom-role-test-")
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name)
        cls.inherited_db = cls.tmp / "must-stay-absent.db"
        cls.inherited_password = secrets.token_urlsafe(20)
        cls.demo = cls.start("role_demo.py", cls.inherited_db)

    @classmethod
    def start(cls, script, db):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PVOM_")}
        env.update(NO_BROWSER="1", PYTHONIOENCODING="utf-8", PVOM_HOST="127.0.0.1",
                   PVOM_DB=str(db), PVOM_ADMIN=cls.inherited_password,
                   PVOM_OPERATOR=secrets.token_urlsafe(20), PVOM_VIEWER=secrets.token_urlsafe(20),
                   TMPDIR=str(cls.tmp), TEMP=str(cls.tmp), TMP=str(cls.tmp))
        proc = subprocess.Popen(
            [sys.executable, "-B", "-u", str(ROOT / "backend" / script)],
            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace",
        )

        def stop():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            proc.stdout.close()

        cls.addClassCleanup(stop)
        lines = queue.Queue()

        def capture():
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=capture, daemon=True).start()
        deadline = time.monotonic() + 25
        suffix = r"/login" if script == "role_demo.py" else ""
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=0.25)
            except queue.Empty:
                continue
            if line is None:
                break
            match = re.search(r"http://127\.0\.0\.1:(\d+)" + suffix, line)
            if match:
                port = int(match.group(1))
                # 启动程序可能先输出网址、随后再监听。
                while time.monotonic() < deadline:
                    try:
                        if cls.request(port, "/api/auth/info")[0] == 200:
                            return port
                    except ConnectionRefusedError:
                        pass
                    time.sleep(0.05)
                break
        raise AssertionError(f"{script} 未在预期时间内启动本机服务")

    @staticmethod
    def request(port, path, data=None, token=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        hdr = dict(headers or {})
        if token:
            hdr["Authorization"] = "Bearer " + token
        if data is not None:
            hdr["Content-Type"] = "application/json"
        try:
            conn.request("POST" if data is not None else "GET", path,
                         body=json.dumps(data) if data is not None else None, headers=hdr)
            response = conn.getresponse()
            return response.status, response.read(), response.getheader("Cache-Control", "")
        finally:
            conn.close()

    @staticmethod
    def headers(port):
        return {"Origin": f"http://127.0.0.1:{port}", "X-PV-Demo": "1"}

    def call(self, port, path, data=None, token=None):
        status, raw, cache = self.request(port, path, data, token, self.headers(port))
        self.assertEqual(status, 200, path)
        result = json.loads(raw)
        self.assertEqual(result.get("code"), 0, path)
        if path == PRESET:
            self.assertIn("no-store", cache)
        return result["data"]

    def test_preset_is_local_to_dedicated_launch(self):
        self.assertFalse(self.inherited_db.exists())
        self.assertIn(b"pv-role-demo", self.request(self.demo, "/login")[1])
        self.assertTrue(self.call(self.demo, "/api/auth/info")["loginRequired"])
        standard = self.start("server.py", self.tmp / "normal.db")
        self.assertNotIn(b"pv-role-demo", self.request(standard, "/login")[1])
        login = {"username": "admin", "password": self.inherited_password}
        self.assertEqual(self.request(self.demo, "/api/auth/login", login)[0], 400)
        token = self.call(standard, "/api/auth/login", login)["token"]
        for auth in (None, token):
            status, raw, _ = self.request(standard, PRESET, {"username": "admin"},
                                          auth, self.headers(standard))
            self.assertIn(status, (401, 403, 404))
            self.assertNotIn(b'"password"', raw)

    def test_reject_invalid_presets_and_foreign_origins(self):
        good = self.headers(self.demo)
        for headers, username in (
            ({"X-PV-Demo": "1"}, "admin"),
            ({"Origin": good["Origin"]}, "admin"),
            ({**good, "Origin": "https://example.invalid"}, "admin"),
            ({**good, "Origin": "http://127.0.0.1:1"}, "admin"),
            ({**good, "X-PV-Demo": "0"}, "admin"),
            (good, "local"),
            (good, "unlisted"),
        ):
            with self.subTest(headers=headers, username=username):
                status, raw, _ = self.request(self.demo, PRESET, {"username": username}, headers=headers)
                self.assertIn(status, (400, 403, 404))
                self.assertNotIn(b'"password"', raw)

    def test_real_sessions_permissions_and_logout(self):
        port = self.demo
        for role in ("admin", "operator", "viewer"):
            with self.subTest(role=role):
                form = self.call(port, PRESET, {"username": role})
                self.assertEqual(set(form), {"username", "password"})
                self.assertEqual(form["username"], role)
                self.assertTrue(form["password"] and form["password"] != self.inherited_password)
                token = self.call(port, "/api/auth/login", form)["token"]
                info = self.call(port, "/api/auth/info", token=token)
                self.assertEqual(info["user"]["role"], role)
                self.assertEqual(self.request(port, "/api/state", token=token)[0], 200)
                admin_status = 200 if role == "admin" else 403
                self.assertEqual(self.request(port, "/api/system/users", token=token)[0], admin_status)
                self.assertEqual(self.request(port, "/api/sim/trigger", {"scenario": "fuse"}, token)[0],
                                 admin_status)
                if role != "admin":
                    mission = {"type": "inspect", "target": "A03"}
                    self.assertEqual(self.request(port, "/api/missions", mission, token)[0],
                                     200 if role == "operator" else 403)
                self.call(port, "/api/auth/logout", {}, token)
                self.assertEqual(self.request(port, "/api/state", token=token)[0], 401)
                self.assertIsNone(self.call(port, "/api/auth/info", token=token)["user"])

    def test_preset_passwords_rotate_on_new_launch(self):
        other = self.start("role_demo.py", self.inherited_db)
        for role in ("admin", "operator", "viewer"):
            first = self.call(self.demo, PRESET, {"username": role})
            second = self.call(other, PRESET, {"username": role})
            self.assertFalse(first["password"] == second["password"], role)
        self.assertFalse(self.inherited_db.exists())


if __name__ == "__main__":
    unittest.main()
