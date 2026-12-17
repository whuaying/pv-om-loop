# -*- coding: utf-8 -*-
"""电价与碳因子官方资料表测试。"""
import atexit
import base64
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-ref-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "test.db")
os.environ["PVOM_AQ_MODE"] = "sample"
os.environ["PVOM_WEATHER_NOW"] = "2026-12-16T05:00:00Z"

import server  # noqa: E402
import reference_data as ref  # noqa: E402


def _cleanup():
    try:
        server.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)


class ReferenceDataModelTest(unittest.TestCase):
    def setUp(self):
        with ref._DB.conn:
            ref._DB.set_meta(ref._KEY, ref._defaults())
        server.STATE["kpi"].update(ref.kpi_fields())

    def test_carbon_factor_seed_is_verified_with_hash(self):
        data = ref.list_all()
        carbon = data["carbonFactors"][0]
        self.assertEqual(carbon["id"], "cf-mee-2024-national-average")
        self.assertEqual(carbon["year"], 2024)
        self.assertEqual(carbon["value"], 0.5777)
        self.assertEqual(carbon["unit"], "kgCO2e/kWh")
        self.assertTrue(carbon["verified"])
        self.assertEqual(len(carbon["sourceSha256"]), 64)
        self.assertIn("mee.gov.cn", carbon["sourceUrl"])
        self.assertIn("全国", carbon["scope"])

    def test_tariff_seed_is_unverified_and_blocks_settlement_use(self):
        data = ref.list_all()
        tariff = data["tariffs"][0]
        self.assertEqual(tariff["effectiveMonth"], "2026-12")
        self.assertFalse(tariff["verified"])
        self.assertIsNone(tariff["priceCnyPerKwh"])
        self.assertIsNone(tariff["sourceSha256"])
        self.assertIn("1~10(20)千伏", tariff["voltageLevels"])
        self.assertIn("impc.com.cn", tariff["sourceUrl"])
        self.assertIn("不得直接", tariff["boundary"])
        self.assertIsNone(ref.active_tariff())

    def test_kpi_fields_replace_demo_constant(self):
        fields = ref.kpi_fields()
        self.assertEqual(fields["carbonFactorKgPerKwh"], 0.5777)
        self.assertIsNone(fields["carbonReductionT"])
        self.assertTrue(fields["carbonFactorVerified"])
        kpi = server.STATE["kpi"]
        self.assertEqual(kpi["carbonFactorKgPerKwh"], 0.5777)
        self.assertIsNone(kpi["carbonReductionT"])

    def test_review_requires_price_before_verifying_tariff(self):
        with self.assertRaises(ValueError):
            ref.review("tariff", "tariff-impc-2026-12", {"verified": True}, "tester")
        ref.review("tariff", "tariff-impc-2026-12",
                   {"verified": False, "priceCnyPerKwh": 0.486125,
                    "voltageLevels": ["1~10(20)千伏"], "note": "测试人工录入"}, "tester")
        summary = ref.review("tariff", "tariff-impc-2026-12",
                             {"verified": True, "note": "测试复核通过", "sourceSha256": "a" * 64}, "tester")
        tariff = next(x for x in summary["tariffs"] if x["id"] == "tariff-impc-2026-12")
        self.assertTrue(tariff["verified"])
        self.assertEqual(tariff["priceCnyPerKwh"], 0.486125)
        self.assertEqual(tariff["verifiedBy"], "tester")
        self.assertEqual(summary["computed"]["tariffCnyPerKwh"], 0.486125)
        self.assertTrue(summary["computed"]["tariffVerified"])
        self.assertEqual(len(tariff["reviewHistory"]), 3)

    def test_review_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            ref.review("unknown", "x", {"verified": True}, "tester")
        with self.assertRaises(ValueError):
            ref.review("carbon", "cf-mee-2024-national-average", {"verified": "yes"}, "tester")
        with self.assertRaises(ValueError):
            ref.review("carbon", "cf-mee-2024-national-average", {"verified": True, "value": -1}, "tester")
        with self.assertRaises(ValueError):
            ref.review("carbon", "cf-mee-2024-national-average",
                       {"verified": True, "sourceSha256": "short"}, "tester")


class ReferenceDataApiTest(unittest.TestCase):
    def setUp(self):
        with ref._DB.conn:
            ref._DB.set_meta(ref._KEY, ref._defaults())
        server.STATE["kpi"].update(ref.kpi_fields())
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:" + str(self.httpd.server_port)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def _post(self, path, payload, user=None, password=None):
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        if user:
            req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode())
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_get_reference_data_and_state(self):
        with urllib.request.urlopen(self.base + "/api/reference-data", timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(body["code"], 0)
        self.assertIsNotNone(body["data"]["activeCarbon"])
        self.assertEqual(body["data"]["computed"]["carbonFactorKgPerKwh"], 0.5777)
        self.assertIsNone(body["data"]["activeTariff"])
        with urllib.request.urlopen(self.base + "/api/state", timeout=5) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(state["data"]["kpi"]["carbonFactorKgPerKwh"], 0.5777)
        self.assertIsNone(state["data"]["kpi"]["carbonReductionT"])
        self.assertIn("referenceData", state["data"]["station"])

    def test_review_endpoint_accepts_manager_and_records_actor(self):
        # 本机回环在未设置 PVOM_ADMIN 时为 local 管理身份，可执行复核并记录操作者
        status, body = self._post("/api/reference-data/review",
                                  {"kind": "carbon", "id": "cf-mee-2024-national-average",
                                   "verified": True, "note": "复核确认"})
        self.assertEqual(status, 200)
        self.assertEqual(body["code"], 0)
        self.assertTrue(body["data"]["activeCarbon"]["verified"])
        self.assertEqual(body["data"]["activeCarbon"]["verifiedBy"], "local")


if __name__ == "__main__":
    unittest.main(verbosity=2)