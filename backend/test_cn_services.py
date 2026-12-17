# -*- coding: utf-8 -*-
"""国内可选 Key 适配器测试：未配置 Key 降级样例、响应归一化、URL 构造、mock 在线与失败回退。"""
import atexit
import gzip
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-cn-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "test.db")
os.environ["PVOM_AQ_MODE"] = "sample"
os.environ["PVOM_WEATHER_NOW"] = "2026-12-16T05:00:00Z"
for _k in ("PVOM_QWEATHER_KEY", "PVOM_QWEATHER_BASE", "PVOM_TIANDITU_KEY", "PVOM_TIANDITU_BASE", "PVOM_AMAP_KEY", "PVOM_AMAP_BASE", "PVOM_CN_MODE"):
    os.environ.pop(_k, None)

import server  # noqa: E402
import cn_services as cn  # noqa: E402


def _cleanup():
    try:
        server.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)


def _sample(provider):
    return json.loads(cn.SAMPLE_FILE.read_text(encoding="utf-8"))[provider]


class CnServicesModelTest(unittest.TestCase):
    def setUp(self):
        for k in ("PVOM_QWEATHER_KEY", "PVOM_QWEATHER_BASE", "PVOM_TIANDITU_KEY", "PVOM_TIANDITU_BASE", "PVOM_AMAP_KEY", "PVOM_AMAP_BASE", "PVOM_CN_MODE"):
            os.environ.pop(k, None)
        cn.CACHE_FILE = _TMP_DIR / "cn-cache.json"
        if cn.CACHE_FILE.exists():
            cn.CACHE_FILE.unlink()
        cn.reset_runtime()

    def tearDown(self):
        cn.CACHE_FILE = _TMP_DIR / "cn-cache.json"
        if cn.CACHE_FILE.exists():
            cn.CACHE_FILE.unlink()

    def test_without_keys_all_sample_and_never_fetch(self):
        with mock.patch.object(cn, "_fetch", side_effect=AssertionError("无 Key 不应联网")):
            data = cn.summary(allow_fetch=True, force=True)
        self.assertEqual(data["configuredCount"], 0)
        self.assertFalse(data["anyLive"])
        for p in cn.PROVIDERS:
            item = data["providers"][p]
            self.assertEqual(item["source"], "sample")
            self.assertEqual(item["status"], "sample")
            self.assertFalse(item["configured"])
            self.assertIn("非实时", item["note"])
            self.assertIn("不替代", item["boundary"])
        self.assertEqual(data["providers"]["qweather"]["temperatureC"], -6.0)
        self.assertIn("鄂尔多斯市", data["providers"]["tianditu"]["address"])
        self.assertEqual(data["providers"]["amap"]["condition"], "晴")

    def test_mode_off_disables(self):
        os.environ["PVOM_CN_MODE"] = "off"
        data = cn.get_provider("qweather")
        self.assertEqual(data["source"], "disabled")
        self.assertEqual(data["status"], "disabled")

    def test_normalize_rejects_malformed(self):
        with self.assertRaises(ValueError):
            cn.normalize("qweather", {"code": "401", "now": {}})
        with self.assertRaises(ValueError):
            cn.normalize("tianditu", {"status": "1"})
        with self.assertRaises(ValueError):
            cn.normalize("amap", {"status": "1", "lives": []})
        with self.assertRaises(ValueError):
            cn.normalize("unknown", {})

    def test_build_url_requires_key_and_encodes(self):
        with self.assertRaises(ValueError):
            cn.build_url("qweather")
        os.environ["PVOM_QWEATHER_KEY"] = "qk"
        os.environ["PVOM_TIANDITU_KEY"] = "tk"
        os.environ["PVOM_AMAP_KEY"] = "ak"
        q = cn.build_url("qweather", 40.656908, 107.677878)
        self.assertIn("/v7/weather/now?", q)
        self.assertIn("107.6779%2C40.6569", q)
        self.assertNotIn("key=qk", q)
        t = cn.build_url("tianditu", 40.656908, 107.677878)
        self.assertIn("/geocoder?", t)
        self.assertIn("type=geocode", t)
        self.assertIn("tk=tk", t)
        a = cn.build_url("amap")
        self.assertIn("/v3/weather/weatherInfo?", a)
        self.assertIn("city=150600", a)
        self.assertIn("extensions=base", a)

    def test_qweather_sends_api_key_header(self):
        os.environ["PVOM_QWEATHER_KEY"] = "qk"
        os.environ["PVOM_QWEATHER_BASE"] = "https://qw.xy.qweatherapi.com"
        with mock.patch.object(cn, "_http_json", return_value=_sample("qweather")) as m:
            cn._fetch("qweather", 40.656908, 107.677878)
        url, headers = m.call_args[0]
        self.assertEqual(headers["X-QW-Api-Key"], "qk")
        self.assertNotIn("key=", url)

    def test_live_fetch_mock_normalizes_and_caches(self):
        os.environ["PVOM_QWEATHER_KEY"] = "qk"
        os.environ["PVOM_QWEATHER_BASE"] = "https://qw.xy.qweatherapi.com"
        seen = {}

        def fake_fetch(provider, lat=None, lon=None):
            seen["provider"] = provider
            return _sample(provider)

        with mock.patch.object(cn, "_fetch", side_effect=fake_fetch):
            data = cn.get_provider("qweather", allow_fetch=True, force=True)
        self.assertEqual(seen["provider"], "qweather")
        self.assertEqual(data["source"], "qweather")
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["configured"])
        self.assertEqual(data["temperatureC"], -6.0)
        self.assertEqual(data["windSpeedMs"], 6.11)
        self.assertTrue(cn.CACHE_FILE.exists())
        # 缓存命中：不再联网
        with mock.patch.object(cn, "_fetch", side_effect=AssertionError("缓存命中不应联网")):
            again = cn.get_provider("qweather", allow_fetch=True, force=False)
        self.assertEqual(again["source"], "qweather")
        self.assertEqual(again["cache"], "hit")

    def test_live_fetch_tianditu_and_amap(self):
        os.environ["PVOM_TIANDITU_KEY"] = "tk"
        os.environ["PVOM_AMAP_KEY"] = "ak"
        with mock.patch.object(cn, "_fetch", side_effect=lambda p, lat=None, lon=None: _sample(p)):
            t = cn.get_provider("tianditu", allow_fetch=True, force=True)
            a = cn.get_provider("amap", allow_fetch=True, force=True)
        self.assertEqual(t["source"], "tianditu")
        self.assertEqual(t["county"], "杭锦旗")
        self.assertEqual(a["source"], "amap")
        self.assertEqual(a["city"], "鄂尔多斯市")
        self.assertEqual(a["temperatureC"], -5.0)

    def test_failed_fetch_falls_back_to_sample(self):
        os.environ["PVOM_AMAP_KEY"] = "ak"
        with mock.patch.object(cn, "_fetch", side_effect=RuntimeError("timeout")):
            data = cn.get_provider("amap", allow_fetch=True, force=True)
        self.assertEqual(data["source"], "sample")
        self.assertEqual(data["status"], "fallback")
        self.assertIn("回退内置样例", data["note"])
        self.assertIn("非实时", data["note"])

    def test_qweather_missing_base_keeps_sample_with_config_status(self):
        os.environ["PVOM_QWEATHER_KEY"] = "qk"
        with mock.patch.object(cn, "_fetch", side_effect=AssertionError("缺少专属 Host 不应联网")):
            data = cn.get_provider("qweather", allow_fetch=True, force=True)
        self.assertEqual(data["source"], "config")
        self.assertEqual(data["status"], "config")
        self.assertTrue(data["configured"])
        self.assertIn("PVOM_QWEATHER_BASE", data["note"])

    def test_qweather_invalid_host_error_includes_base_hint(self):
        os.environ["PVOM_QWEATHER_KEY"] = "qk"
        os.environ["PVOM_QWEATHER_BASE"] = "https://qw.xy.qweatherapi.com"
        with mock.patch.object(cn, "_fetch", side_effect=RuntimeError("HTTP 403: Invalid Host: An invalid or unauthorized API Host.")):
            data = cn.get_provider("qweather", allow_fetch=True, force=True)
        self.assertEqual(data["status"], "fallback")
        self.assertIn("PVOM_QWEATHER_BASE", data["note"])

    def test_tianditu_browser_key_error_includes_server_key_hint(self):
        os.environ["PVOM_TIANDITU_KEY"] = "tdt"
        with mock.patch.object(cn, "_fetch", side_effect=RuntimeError('HTTP 403: {"code":301012,"msg":"权限类型错误","resolve":"Key权限类型为:浏览器端，请使用浏览器访问！"}')):
            data = cn.get_provider("tianditu", allow_fetch=True, force=True)
        self.assertEqual(data["status"], "fallback")
        self.assertTrue(data["configured"])
        self.assertIn("服务端 Key", data["note"])

    def test_summary_without_fetch_uses_cache_or_sample(self):
        os.environ["PVOM_QWEATHER_KEY"] = "qk"
        os.environ["PVOM_QWEATHER_BASE"] = "https://qw.xy.qweatherapi.com"
        with mock.patch.object(cn, "_fetch", side_effect=AssertionError("默认 summary 不应联网")):
            data = cn.summary()
        self.assertEqual(data["providers"]["qweather"]["source"], "sample")
        self.assertEqual(data["configuredCount"], 1)

    def test_http_json_uses_urlopen_and_parses(self):
        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps(_sample("amap")).encode("utf-8")

        with mock.patch.object(cn.urllib.request, "urlopen", return_value=FakeResp()) as m:
            raw = cn._http_json("http://example.invalid/weather")
        self.assertEqual(raw["lives"][0]["city"], "鄂尔多斯市")
        req = m.call_args[0][0]
        self.assertEqual(req.get_header("User-agent"), "pvom-demo/4.8")

    def test_http_json_decompresses_gzip(self):
        class FakeResp:
            headers = {"Content-Encoding": "gzip"}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return gzip.compress(json.dumps(_sample("amap")).encode("utf-8"))

        with mock.patch.object(cn.urllib.request, "urlopen", return_value=FakeResp()):
            raw = cn._http_json("http://example.invalid/weather")
        self.assertEqual(raw["lives"][0]["city"], "鄂尔多斯市")

    def test_http_json_exposes_problem_detail(self):
        class FakeFP:
            headers = {"Content-Encoding": "gzip"}

            def read(self):
                payload = {"error": {"title": "Invalid Host", "detail": "An invalid or unauthorized API Host."}}
                return gzip.compress(json.dumps(payload).encode("utf-8"))

            def close(self):
                return None

        with mock.patch.object(cn.urllib.request, "urlopen", side_effect=urllib.error.HTTPError("u", 403, "Forbidden", {"Content-Encoding": "gzip"}, FakeFP())):
            with self.assertRaises(RuntimeError) as ctx:
                cn._http_json("http://example.invalid/weather")
        self.assertIn("Invalid Host", str(ctx.exception))
        self.assertIn("API Host", str(ctx.exception))


class CnServicesApiTest(unittest.TestCase):
    def setUp(self):
        for k in ("PVOM_QWEATHER_KEY", "PVOM_QWEATHER_BASE", "PVOM_TIANDITU_KEY", "PVOM_TIANDITU_BASE", "PVOM_AMAP_KEY", "PVOM_AMAP_BASE", "PVOM_CN_MODE"):
            os.environ.pop(k, None)
        cn.CACHE_FILE = _TMP_DIR / "cn-api-cache.json"
        if cn.CACHE_FILE.exists():
            cn.CACHE_FILE.unlink()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:" + str(self.httpd.server_port)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def test_cn_services_route_and_state(self):
        with urllib.request.urlopen(self.base + "/api/cn-services", timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(body["code"], 0)
        self.assertEqual(body["data"]["configuredCount"], 0)
        for p in cn.PROVIDERS:
            self.assertEqual(body["data"]["providers"][p]["source"], "sample")
        with urllib.request.urlopen(self.base + "/api/state", timeout=5) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        self.assertIn("cnServices", state["data"]["station"])
        self.assertEqual(state["data"]["station"]["cnServices"]["configuredCount"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)