# -*- coding: utf-8 -*-
"""NASA POWER 月度气候态历史基线测试：离线快照、归一化、缓存/回退与接口摘要。"""
import atexit
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-power-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "test.db")
os.environ["PVOM_POWER_MODE"] = "sample"
os.environ["PVOM_WEATHER_NOW"] = "2026-12-16T05:00:00Z"

import server  # noqa: E402
import power_baseline as pb  # noqa: E402


def _cleanup():
    try:
        server.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)

SAMPLE = json.loads(pb.SAMPLE_FILE.read_text(encoding="utf-8"))


class PowerBaselineModelTest(unittest.TestCase):
    def tearDown(self):
        os.environ["PVOM_POWER_MODE"] = "sample"
        pb.reset_runtime()

    def test_sample_snapshot_is_explicitly_offline(self):
        data = pb.latest()
        self.assertEqual(data["source"], "sample")
        self.assertEqual(data["status"], "sample")
        self.assertIn("非实时", data["note"])
        self.assertIn("不能替代", data["boundary"])
        self.assertEqual(len(data["monthly"]), 12)
        self.assertEqual(data["period"], {"start": 2015, "end": 2024, "years": 10})
        month = (datetime.now(timezone.utc) + timedelta(hours=8)).month
        self.assertEqual(data["current"]["month"], month)
        dec = data["monthly"][11]
        self.assertTrue(1.5 < dec["ghiKwhM2Day"] < 4.0)
        self.assertGreater(dec["clearSkyKwhM2Day"], dec["ghiKwhM2Day"])
        self.assertLess(dec["tempC"], 0)
        self.assertIn("annual", data)
        self.assertGreater(data["annual"]["ghiKwhM2Day"], 0)

    def test_normalize_aggregates_ten_year_mean(self):
        norm = pb._normalize(SAMPLE)
        vals = [SAMPLE["properties"]["parameter"]["ALLSKY_SFC_SW_DWN"][f"{y}12"] for y in range(2015, 2025)]
        self.assertAlmostEqual(norm["monthly"][11]["ghiKwhM2Day"], round(sum(vals) / len(vals), 2), places=2)
        self.assertEqual(norm["grid"]["lat"], 40.657)
        self.assertEqual(norm["grid"]["lon"], 107.678)

    def test_normalize_rejects_malformed_payload(self):
        with self.assertRaises(ValueError):
            pb._normalize({"properties": {}})
        with self.assertRaises(ValueError):
            pb._normalize({"properties": {"parameter": {"ALLSKY_SFC_SW_DWN": {}}}})

    def test_fetch_success_then_cache_then_stale_fallback(self):
        cache = _TMP_DIR / "power-cache-ok.json"
        with mock.patch.dict(os.environ, {"PVOM_POWER_MODE": "auto"}), \
                mock.patch.object(pb, "CACHE_FILE", cache), \
                mock.patch.object(pb, "_fetch", return_value=SAMPLE):
            first = pb.latest(allow_fetch=True, force=True)
            self.assertEqual(first["source"], "nasa-power")
            self.assertEqual(first["status"], "ok")
            self.assertFalse(first["cache"])
            self.assertTrue(cache.exists())
            second = pb.latest(allow_fetch=True)
            self.assertTrue(second["cache"])
            self.assertEqual(second["source"], "nasa-power")
            # 在线刷新失败 → 沿用上次缓存并明确标注 fallback/stale
            with mock.patch.object(pb, "_fetch", side_effect=RuntimeError("offline")):
                third = pb.latest(allow_fetch=True, force=True)
            self.assertEqual(third["status"], "fallback")
            self.assertTrue(third["stale"])
            self.assertIn("沿用上次缓存", third["note"])

    def test_failed_fetch_without_cache_falls_back_to_snapshot(self):
        cache = _TMP_DIR / "power-cache-none.json"
        with mock.patch.dict(os.environ, {"PVOM_POWER_MODE": "auto"}), \
                mock.patch.object(pb, "CACHE_FILE", cache), \
                mock.patch.object(pb, "_fetch", side_effect=OSError("reset")):
            data = pb.latest(allow_fetch=True, force=True)
        self.assertEqual(data["source"], "sample")
        self.assertEqual(data["status"], "sample")
        self.assertIn("回退内置离线快照", data["note"])
        self.assertFalse(cache.exists())

    def test_stale_cache_read_without_fetch(self):
        cache = _TMP_DIR / "power-cache-stale.json"
        old = (datetime.now(timezone.utc) - timedelta(days=200)).strftime("%Y-%m-%dT%H:%M:%SZ")
        stale = pb._sample()
        stale.update(fetchedAt=old)
        cache.write_text(json.dumps(stale, ensure_ascii=False), encoding="utf-8")
        with mock.patch.dict(os.environ, {"PVOM_POWER_MODE": "auto"}), \
                mock.patch.object(pb, "CACHE_FILE", cache):
            data = pb.latest(allow_fetch=False)
        self.assertTrue(data["cache"])
        self.assertTrue(data["stale"])

    def test_off_and_sample_modes(self):
        os.environ["PVOM_POWER_MODE"] = "off"
        off = pb.latest(allow_fetch=False)
        self.assertEqual(off["source"], "disabled")
        self.assertEqual(off["status"], "disabled")
        os.environ["PVOM_POWER_MODE"] = "sample"
        self.assertEqual(pb.latest()["source"], "sample")

    def test_summary_never_fetches(self):
        with mock.patch.object(pb, "_fetch", side_effect=AssertionError("summary 不应联网")):
            s = pb.summary()
        self.assertEqual(s["source"], "sample")
        self.assertIn("current", s)
        self.assertIn("annual", s)
        self.assertIn("lastError", s)
        self.assertIn("period", s)

    def test_url_requests_monthly_climatology_period(self):
        url = pb._url(40.6569, 107.6779)
        for token in ("ALLSKY_SFC_SW_DWN", "CLRSKY_SFC_SW_DWN", "T2M", "WS10M", "PRECTOTCORR",
                      "start=2015", "end=2024", "latitude=40.6569", "longitude=107.6779"):
            self.assertIn(token, url)


class PowerBaselineApiTest(unittest.TestCase):
    def setUp(self):
        os.environ["PVOM_POWER_MODE"] = "sample"
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:" + str(self.httpd.server_port)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def test_power_baseline_route_and_state_summary(self):
        with urllib.request.urlopen(self.base + "/api/power-baseline", timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(body["code"], 0)
        self.assertEqual(body["data"]["source"], "sample")
        self.assertEqual(len(body["data"]["monthly"]), 12)
        self.assertIn("boundary", body["data"])

        with urllib.request.urlopen(self.base + "/api/state", timeout=5) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        power = state["data"]["station"]["powerBaseline"]
        self.assertEqual(power["source"], "sample")
        self.assertIn("current", power)
        self.assertIn("period", power)


if __name__ == "__main__":
    unittest.main(verbosity=2)