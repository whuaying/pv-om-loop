# -*- coding: utf-8 -*-
"""空气质量/沙尘辅助数据源测试：样例回退、风险阈值、接口与 /api/state 摘要。"""
import atexit
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-aq-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "test.db")
os.environ["PVOM_AQ_MODE"] = "sample"
os.environ["PVOM_WEATHER_NOW"] = "2026-12-16T05:00:00Z"

import server  # noqa: E402
import air_quality as aq  # noqa: E402


def _cleanup():
    try:
        server.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)


class AirQualityModelTest(unittest.TestCase):
    def tearDown(self):
        os.environ["PVOM_AQ_MODE"] = "sample"
        aq.reset_runtime()

    def test_sample_payload_is_explicitly_non_realtime(self):
        data = aq.latest()
        self.assertEqual(data["source"], "sample")
        self.assertEqual(data["status"], "sample")
        self.assertIn("非实时", data["note"])
        self.assertIn("不能替代", data["boundary"])
        self.assertEqual(len(data["hourly"]), 24)
        self.assertEqual(data["current"]["pm10"], 168.5)
        self.assertEqual(data["current"]["dust"], 95.0)

    def test_risk_thresholds(self):
        self.assertEqual(aq.risk_of({"pm10": 100, "dust": 50, "europeanAqi": 40})["level"], "normal")
        self.assertEqual(aq.risk_of({"pm10": 260, "dust": 120, "europeanAqi": 80})["level"], "elevated")
        self.assertEqual(aq.risk_of({"pm10": 610, "dust": 520, "europeanAqi": 150})["level"], "high")
        self.assertEqual(aq.risk_of({})["level"], "unknown")

    def test_normalize_rejects_malformed_payload(self):
        with self.assertRaises(ValueError):
            aq._normalize({"current": {}})
        with self.assertRaises(ValueError):
            aq._normalize({"hourly": {}})

    def test_failed_fetch_falls_back_to_sample_and_marks_reason(self):
        cache = _TMP_DIR / "aq-cache.json"
        with mock.patch.dict(os.environ, {"PVOM_AQ_MODE": "auto"}), \
                mock.patch.object(aq, "CACHE_FILE", cache), \
                mock.patch.object(aq, "_fetch", side_effect=RuntimeError("offline")):
            data = aq.latest(allow_fetch=True, force=True)
        self.assertEqual(data["source"], "sample")
        self.assertIn("回退内置样例", data["note"])
        self.assertFalse(cache.exists())

    def test_off_mode(self):
        os.environ["PVOM_AQ_MODE"] = "off"
        data = aq.latest(allow_fetch=False)
        self.assertEqual(data["source"], "disabled")
        self.assertEqual(data["status"], "disabled")

    def test_summary_reads_without_network(self):
        with mock.patch.object(aq, "_fetch", side_effect=AssertionError("summary 不应联网")):
            s = aq.summary()
        self.assertEqual(s["source"], "sample")
        self.assertIn("risk", s)
        self.assertEqual(s["risk"]["level"], "normal")
        self.assertIn("lastError", s)
        self.assertIn("fetchedAt", s)

    def test_summary_exposes_last_fetch_error_after_failure(self):
        cache = _TMP_DIR / "aq-summary-cache.json"
        with mock.patch.dict(os.environ, {"PVOM_AQ_MODE": "auto"}), \
                mock.patch.object(aq, "CACHE_FILE", cache), \
                mock.patch.object(aq, "_fetch", side_effect=RuntimeError("upstream timeout")):
            aq.latest(allow_fetch=True, force=True)
            s = aq.summary()
        self.assertIn("upstream timeout", s["lastError"])


class AirQualityApiTest(unittest.TestCase):
    def setUp(self):
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:" + str(self.httpd.server_port)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def test_air_quality_route_and_state_summary(self):
        with urllib.request.urlopen(self.base + "/api/air-quality", timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(body["code"], 0)
        self.assertEqual(body["data"]["source"], "sample")
        self.assertEqual(body["data"]["risk"]["level"], "normal")
        self.assertIn("boundary", body["data"])

        with urllib.request.urlopen(self.base + "/api/state", timeout=5) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        air = state["data"]["station"]["airQuality"]
        self.assertEqual(air["source"], "sample")
        self.assertEqual(air["pm10"], 168.5)
        self.assertIn("risk", air)


if __name__ == "__main__":
    unittest.main(verbosity=2)