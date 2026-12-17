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

    def test_tariff_seed_verified_from_gov_reprints(self):
        data = ref.list_all()
        self.assertEqual(data["schemaVersion"], 2)
        tariff = data["tariffs"][0]
        self.assertEqual(tariff["effectiveMonth"], "2026-12")
        self.assertTrue(tariff["verified"])
        self.assertIsNone(tariff["priceCnyPerKwh"])  # 多档电价不使用单一价格
        self.assertEqual(len(tariff["sourceSha256"]), 64)
        self.assertEqual(len(tariff["originalSourceSha256"] or ""), 0)
        self.assertIn("1~10(20)千伏", tariff["voltageLevels"])
        self.assertIn("cyzq.gov.cn", tariff["sourceUrl"])
        self.assertIn("impc.com.cn", tariff["originalSourceUrl"])
        self.assertEqual(len(tariff["reprintSources"]), 2)
        for src in tariff["reprintSources"]:
            self.assertEqual(len(src["imageSha256"]), 64)
            self.assertIn("gov.cn", src["pageUrl"])
        self.assertIn("不得直接", tariff["boundary"])
        active = ref.active_tariff()
        self.assertIsNotNone(active)
        self.assertEqual(active["id"], "tariff-impc-2026-12")
        rows = tariff["rows"]
        self.assertEqual(len(rows), 10)
        pick = {(r["usageType"], r["voltageLevel"]): r for r in rows}
        self.assertEqual(pick[("工商业用电（单一制）", "1~10(20)千伏")]["energyPriceCnyPerKwh"], 0.486125)
        self.assertEqual(pick[("工商业用电（两部制）", "110千伏")]["energyPriceCnyPerKwh"], 0.409225)
        self.assertEqual(pick[("工商业用电（两部制）", "110千伏")]["maxDemandCnyPerKwMonth"], 31.2)
        self.assertEqual(pick[("工商业用电（两部制）", "110千伏")]["transformerCapacityCnyPerKvaMonth"], 19.5)
        self.assertIsNone(pick[("工商业用电（单一制）", "110千伏")]["maxDemandCnyPerKwMonth"])
        self.assertEqual(len(tariff["onePointFiveRows"]), 10)
        pick15 = {(r["usageType"], r["voltageLevel"]): r for r in tariff["onePointFiveRows"]}
        self.assertEqual(pick15[("工商业用电（单一制）", "1~10(20)千伏")]["energyPriceCnyPerKwh"], 0.637625)
        self.assertEqual(pick15[("工商业用电（两部制）", "220千伏及以上")]["energyPriceCnyPerKwh"], 0.551625)
        self.assertEqual(len(tariff["purchasePriceBreakdown"]), 16)

    def test_tariff_rows_are_arithmetically_consistent(self):
        tariff = ref.list_all()["tariffs"][0]
        for name, rows in (("rows", tariff["rows"]), ("onePointFiveRows", tariff["onePointFiveRows"])):
            for r in rows:
                common = (r["agentPurchasePriceCnyPerKwh"] + r["lineLossFeeCnyPerKwh"]
                          + r["transmissionDistributionPriceCnyPerKwh"] + r["systemOperationFeeCnyPerKwh"]
                          + r["govFundFeeCnyPerKwh"])
                self.assertAlmostEqual(common, r["energyPriceCnyPerKwh"], places=6, msg=f"{name} {r['voltageLevel']}")
                self.assertAlmostEqual(r["peakCnyPerKwh"], round(r["agentPurchasePriceCnyPerKwh"] * 1.68 + r["lineLossFeeCnyPerKwh"] + r["transmissionDistributionPriceCnyPerKwh"] + r["systemOperationFeeCnyPerKwh"] + r["govFundFeeCnyPerKwh"], 6), places=5, msg=f"{name} peak {r['voltageLevel']}")
                self.assertAlmostEqual(r["flatCnyPerKwh"], r["energyPriceCnyPerKwh"], places=6)
                self.assertAlmostEqual(r["valleyCnyPerKwh"], round(r["agentPurchasePriceCnyPerKwh"] * 0.48 + r["lineLossFeeCnyPerKwh"] + r["transmissionDistributionPriceCnyPerKwh"] + r["systemOperationFeeCnyPerKwh"] + r["govFundFeeCnyPerKwh"], 6), places=5, msg=f"{name} valley {r['voltageLevel']}")
        breakdown = {x["item"]: x["value"] for x in tariff["purchasePriceBreakdown"]}
        self.assertAlmostEqual(breakdown["工商业代理购电价格"],
                               breakdown["当月平均上网电价"] + breakdown["历史偏差电费折合度电水平"], places=6)
        sys_sum = sum(breakdown[k] for k in (
            "抽水蓄能容量电费度电水平", "上网环节线损代理采购损益度电水平",
            "保障居民农业用电价格稳定的新增损益折合度电水平", "煤电容量电费度电水平",
            "燃气容量电费度电水平", "辅助服务分摊费用度电水平",
            "新能源可持续发展价格结算机制差价结算费用度电水平", "功率因数调整电费损益度电水平"))
        self.assertAlmostEqual(sys_sum, breakdown["系统运行费用折合度电水平"], places=6)

    def test_kpi_fields_replace_demo_constant(self):
        fields = ref.kpi_fields()
        self.assertEqual(fields["carbonFactorKgPerKwh"], 0.5777)
        self.assertIsNone(fields["carbonReductionT"])
        self.assertIsNone(fields["carbonAvoidedEstimateT"])
        self.assertFalse(fields["carbonGenerationEvidence"])
        self.assertTrue(fields["carbonFactorVerified"])
        kpi = server.STATE["kpi"]
        self.assertEqual(kpi["carbonFactorKgPerKwh"], 0.5777)
        self.assertIsNone(kpi["carbonReductionT"])

    def test_verified_generation_baseline_required_before_estimate(self):
        with self.assertRaises(ValueError):
            ref.review("carbon", "cf-mee-2024-national-average",
                       {"verified": True, "verifiedGenerationKwh": 1000000}, "tester")
        summary = ref.review("carbon", "cf-mee-2024-national-average", {
            "verified": True,
            "verifiedGenerationKwh": 1000000,
            "generationEvidence": "电表结算单 DEMO-METER-2026-12",
            "note": "录入测试电量凭证",
        }, "tester")
        carbon = next(x for x in summary["carbonFactors"] if x["id"] == "cf-mee-2024-national-average")
        self.assertEqual(carbon["verifiedGenerationKwh"], 1000000)
        fields = ref.kpi_fields()
        self.assertEqual(fields["carbonAvoidedEstimateT"], 577.7)
        self.assertEqual(fields["carbonGenerationKwh"], 1000000)
        self.assertIn("DEMO-METER", fields["carbonGenerationEvidence"])
        # 即使有估算值，也不自动声明为核证减排量。
        self.assertIsNone(fields["carbonReductionT"])
        self.assertIn("不是 CCER", fields["carbonEstimateBasis"])

    def test_schema_v1_tariff_migration_keeps_review_history(self):
        old = {
            "schemaVersion": 1,
            "carbonFactors": [{"id": "cf-old", "verified": True, "value": 0.5}],
            "tariffs": [{
                "id": "tariff-impc-2026-12",
                "verified": True,
                "priceCnyPerKwh": 0.486125,
                "reviewHistory": [{"ts": "old", "actor": "old-reviewer", "verified": True}],
            }],
        }
        with ref._DB.conn:
            ref._DB.set_meta(ref._KEY, old)
        ref.init(ref._DB)
        migrated = ref.list_all()
        self.assertEqual(migrated["schemaVersion"], 2)
        tariff = migrated["tariffs"][0]
        self.assertEqual(len(tariff["rows"]), 10)
        self.assertEqual(tariff["reviewHistory"][0]["actor"], "old-reviewer")
        self.assertTrue(any(h.get("actor") == "assistant" for h in tariff["reviewHistory"]))

    def test_review_requires_price_before_verifying_tariff(self):
        # 模拟一个尚未录入任何电价数值的条目：不得直接复核通过
        data = ref._load()
        seed = next(x for x in data["tariffs"] if x["id"] == "tariff-impc-2026-12")
        seed["rows"] = []
        seed["priceCnyPerKwh"] = None
        seed["verified"] = False
        before = len(seed.get("reviewHistory") or [])
        ref._save(data)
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
        self.assertEqual(len(tariff["reviewHistory"]), before + 2)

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
        self.assertIsNotNone(body["data"]["activeTariff"])
        self.assertTrue(body["data"]["computed"]["tariffVerified"])
        self.assertEqual(body["data"]["computed"]["tariffTierCount"], 10)
        self.assertEqual(body["data"]["activeTariff"]["effectiveMonth"], "2026-12")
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

    def test_review_endpoint_rejects_non_manager_role(self):
        old_admin, old_roles = server.ADMIN, server.ROLES
        server.ADMIN = "test-admin-password"
        server.ROLES = {"admin": "test-admin-password", "operator": "operator-password",
                        "viewer": "viewer-password"}
        try:
            status, body = self._post(
                "/api/reference-data/review",
                {"kind": "carbon", "id": "cf-mee-2024-national-average", "verified": True},
                user="operator", password="operator-password")
        finally:
            server.ADMIN, server.ROLES = old_admin, old_roles
        self.assertEqual(status, 403)
        self.assertNotEqual(body.get("code"), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)