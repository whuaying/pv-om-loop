# -*- coding: utf-8 -*-
"""V4.6 新工作台入口：验证 /sim/real-station 与 /sim/baseline 可公开访问且返回离线 HTML。"""
import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-sim-entry-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "simentry.db")

import server as s  # noqa: E402


class SimConsoleEntryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s.reset_state()
        cls.srv = s.ThreadingHTTPServer(("127.0.0.1", 0), s.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_port

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def _get(self, path):
        with urlopen(self.base + path, timeout=30) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def test_real_station_console_is_served_publicly(self):
        status, ctype, body = self._get("/sim/real-station")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"<!DOCTYPE HTML>", body[:512].upper())
        self.assertIn(b"SIMULATED THERMAL", body)

    def test_real_station_console_supports_embedded_mode(self):
        """GIS 页内嵌 ?embed=1：隐藏重复标题与底部说明，同时保持无参数独立打开不受影响。"""
        status, ctype, body = self._get("/sim/real-station?embed=1")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"html.embed .top .title{display:none}", body)
        self.assertIn(b"html.embed .bottom{display:none}", body)
        self.assertIn(b"embed=1", body)

    def test_baseline_console_is_served_publicly(self):
        status, ctype, body = self._get("/sim/baseline")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"<!DOCTYPE HTML>", body[:512].upper())

    def test_kubuqi_south_console_is_served_publicly(self):
        with urlopen(self.base + "/sim/kubuqi-south", timeout=30) as resp:
            status = resp.status
            ctype = resp.headers.get("Content-Type", "")
            cache = resp.headers.get("Cache-Control", "")
            body = resp.read()
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertEqual(cache, "no-cache")
        self.assertIn(b"<!DOCTYPE HTML>", body[:512].upper())
        self.assertIn(b"SIMULATED THERMAL", body)
        self.assertIn(b"SIMULATED DOCK CAM", body)
        self.assertIn(b"unverified_boundary", body)
        self.assertIn(b"embed", body)

    def test_kubuqi_south_embed_query_is_served(self):
        status, ctype, body = self._get("/sim/kubuqi-south?embed=1")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"SIMULATED DOCK CAM", body)

    def test_sim_default_redirect_remains_real_station(self):
        import urllib.request

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        with self.assertRaises(HTTPError) as ctx:
            opener.open(self.base + "/sim", timeout=15)
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(ctx.exception.headers.get("Location"), "/sim/real-station")

    def test_unknown_sim_asset_returns_404(self):
        with self.assertRaises(HTTPError) as ctx:
            self._get("/sim/not-a-console.html")
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()