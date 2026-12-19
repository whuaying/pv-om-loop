# -*- coding: utf-8 -*-
"""核心状态机与幂等逻辑单元测试：使用临时 SQLite，不影响演示库。"""
import atexit
import os
import shutil
import tempfile
import unittest
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-test-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "test.db")

import server  # noqa: E402


def _cleanup():
    try:
        server.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)


class PvOmStateMachineTest(unittest.TestCase):
    def setUp(self):
        server.reset_state()

    def advance_until_verify_done(self):
        for _ in range(40):
            server.advance_missions()
            verify = next((m for m in server.STATE["missions"] if m["type"] == "verify"), None)
            if verify and verify["status"] == "completed":
                return verify
        self.fail("复飞任务未在预期次数内完成")

    def test_soiling_profiles(self):
        for profile in server.SOILING:
            server.reset_state()
            server.trigger_scenario("dust", profile=profile)
            scenario = server.STATE["scenario"]
            self.assertEqual(scenario["profile"], profile)
            self.assertTrue(scenario["dust"])
            self.assertEqual(scenario["fuse"], profile == "mixed")

    def test_current_rule_and_sample_restore(self):
        def change(**kwargs):
            return server.configure_assets(dict(revision=server.STATE["assetBook"]["revision"], **kwargs))

        self.addCleanup(lambda: change(restoreSample=True))
        change(restoreSample=True)
        target = server.target_string()
        for row in server.same_mppt_strings(target):
            row["current"] = 8
        target["current"] = 1.6
        self.assertFalse(server.current_evidence()["matched"])
        target["current"] = 1.59
        self.assertTrue(server.current_evidence()["matched"])
        server.trigger_scenario("fuse")
        snapshot = server.STATE["alarms"][0]["detail"]
        server.recalc_electrical()
        self.assertEqual(snapshot, server.STATE["alarms"][0]["detail"])
        rows = [dict(server.asset_book.sample_mapping("A03", code), mppt=mppt)
                for code, mppt in [("S11","MPPT99"),("S01","MPPT02")]]
        change(rows=rows)
        self.assertIsNone(server.STATE["currentEvidence"]["matched"])
        self.assertIn("无同组对照", server.STATE["alarms"][0]["detail"])
        server.create_mission({"target":"A03"})
        for _ in range(16):
            server.advance_missions()
        self.assertFalse(server.STATE["defects"])
        server.reset_state()
        self.assertEqual(server.target_string()["mppt"], "MPPT99")
        self.assertEqual(len(change(restoreSample=True, preview=True)["changes"]), 2)
        self.assertEqual(server.target_string()["mppt"], "MPPT99")
        change(restoreSample=True, sampleId=server.TARGET_STRING)
        self.assertEqual(server.target_string()["mppt"], "MPPT03")
        self.assertEqual(len(change(restoreSample=True)["changes"]), 1)
        self.assertEqual(change(restoreSample=True)["changes"], [])

    def test_fusion_combinations(self):
        import fusion
        server.trigger_scenario("fuse")
        self.inspect("A03")
        alarm=server.find_open_scenario_alarm("fuse")
        cfg=fusion.config(server.DB)
        for mask in range(64):
            ids=[k for i,k in enumerate(fusion.SOURCES) if mask & (1<<i)]
            res=server.diagnose_event("fuse",dict(alarmId=alarm["id"],enabled=ids,revision=cfg["revision"]))
            self.assertEqual(res["verdict"],"fuse" if set(ids)&{"iv","visible","electric"} else "review")
            self.assertTrue(set(res["used"]).issubset(ids))
            self.assertEqual(len(res["rows"]),6)
        self.assertEqual(len(server.STATE["defects"]),1)

    def test_fusion_disconnected_and_conflict(self):
        import fusion
        db=server.DB
        self.addCleanup(lambda: self.clear_fusion())
        server.trigger_scenario("dust")
        alarm=server.find_open_scenario_alarm("dust")
        cfg=fusion.configure(db,dict(revision=0,extra={"ext_field":"现场复查"},enabled=["electric","ext_field"]))
        result=server.diagnose_event("dust")
        self.assertEqual(result["used"],["electric"])
        self.assertIsNone(result["missionId"])
        fusion.record(db,dict(source="ext_field",alarmId=alarm["id"],reference="R001",signal="normal"),alarm,"test",server.ts())
        self.assertEqual(server.diagnose_event("dust")["verdict"],"review")
        self.inspect("A05-A06")
        self.assertFalse(server.STATE["defects"])
        with self.assertRaises(ValueError):
            fusion.configure(db,dict(revision=0,enabled=["electric"]))
        with self.assertRaises(ValueError):
            fusion.configure(db,dict(revision=1,enabled=["unknown"]))
        fusion.configure(db,dict(revision=1,enabled=["visible"]))
        self.inspect("A05-A06")
        d=server.STATE["defects"][0]
        self.assertEqual(d["fusion"]["used"],["visible"])
        self.assertEqual(d["ivCurve"],[])
        self.assertNotIn("电流",d["summary"])
        fusion.configure(db,dict(revision=2,enabled=[]))
        self.assertEqual(server.diagnose_event("dust")["verdict"],"review")
        self.assertEqual(server.load_state()["defects"][0]["fusion"]["used"],["visible"])
        server.reset_state()
        self.assertEqual(fusion.config(db)["enabled"],[])
        server.trigger_scenario("fuse")
        self.inspect("A03")
        self.assertFalse(server.STATE["defects"])

    def clear_fusion(self):
        with server.DB.conn:
            server.DB.conn.execute("DELETE FROM meta WHERE k='platform:fusion'")

    def test_fusion_provider_fault_and_permissions(self):
        import fusion,admin
        cfg=fusion.config(server.DB)
        def broken():
            raise RuntimeError("unavailable")
        def disabled():
            self.fail("disabled provider invoked")
        res=fusion.evaluate(cfg,["electric","iv"],"fuse",dict(electric=broken,iv=lambda:("fuse","IV"),visible=disabled))
        self.assertEqual(res["used"],["iv"])
        self.assertEqual(res["rows"][0]["status"],"异常")
        self.assertEqual(res["rows"][1]["status"],"已停用")
        self.assertFalse(admin.can_write("viewer","/api/v1/fusion/record"))
        self.assertTrue(admin.can_write("viewer","/api/v1/fusion/preview"))
        self.assertFalse(admin.can_write("operator","/api/system/fusion"))

    def test_reset_loads_integration_catalog(self):
        self.assertEqual(len(server.STATE["connectors"]), 8)
        self.assertEqual(len(server.STATE["mappings"]), 8)
        self.assertTrue(server.STATE["integrationLogs"])
        self.assertIn("navigation", server.STATE["gis"])
        weather_connector = server.find(server.STATE["connectors"], "weather")
        self.assertEqual(weather_connector["name"], "气象服务 / ECMWF")

    def test_trigger_and_work_order_are_idempotent(self):
        _, first_duplicate = server.trigger_scenario("fuse", "EVT-1")
        _, second_duplicate = server.trigger_scenario("fuse", "EVT-1")
        _, active_duplicate = server.trigger_scenario("fuse")

        self.assertFalse(first_duplicate)
        self.assertTrue(second_duplicate)
        self.assertTrue(active_duplicate)
        self.assertEqual(len([a for a in server.STATE["alarms"] if a.get("scenario") == "fuse"]), 1)

        mission = server.create_mission({"type": "inspect", "target": "A03"})
        for _ in range(30):
            server.advance_missions()
            if server.STATE["defects"]:
                break
        defect = server.STATE["defects"][0]

        wo1 = server.create_work_order({"defectId": defect["id"]})
        wo2 = server.create_work_order({"defectId": defect["id"]})
        self.assertEqual(wo1["id"], wo2["id"])
        self.assertEqual(defect["workOrderId"], wo1["id"])

    def test_fuse_close_requires_passed_verify(self):
        server.trigger_scenario("fuse")
        server.create_mission({"type": "inspect", "target": "A03"})
        for _ in range(30):
            server.advance_missions()
            if server.STATE["defects"]:
                break
        defect = server.STATE["defects"][0]
        wo = server.create_work_order({"defectId": defect["id"]})

        for action in ("dispatch", "accept", "arrive", "process", "complete"):
            wo = server.transition_work_order(wo["id"], action)

        with self.assertRaises(ValueError):
            server.transition_work_order(wo["id"], "close")

        self.advance_until_verify_done()
        wo = server.find(server.STATE["workOrders"], wo["id"])
        self.assertTrue(wo["verifyPassed"])
        wo = server.transition_work_order(wo["id"], "close")
        self.assertEqual(wo["status"], "已关闭")
        self.assertGreater(wo["lossKwhPerDay"], 0)

    def test_failed_verify_returns_order_to_rework(self):
        server.trigger_scenario("dust")
        server.create_mission({"type": "inspect", "target": "A05-A06", "scenario": "dust"})
        for _ in range(30):
            server.advance_missions()
            if server.STATE["defects"]:
                break
        defect = server.STATE["defects"][0]
        wo = server.create_work_order({"defectId": defect["id"]})

        for action in ("dispatch", "accept", "arrive", "process"):
            wo = server.transition_work_order(wo["id"], action)
        wo = server.transition_work_order(
            wo["id"], "complete", options={"verifyOutcome": "fail"}
        )
        self.assertEqual(wo["status"], "待复核")

        self.advance_until_verify_done()
        wo = server.find(server.STATE["workOrders"], wo["id"])
        self.assertFalse(wo["verifyPassed"])
        self.assertEqual(wo["status"], "处理中")
        self.assertTrue(any("不通过" in e["action"] for e in wo["events"]))

    def test_outbox_failure_and_retry(self):
        connector = server.set_connector_outage("eam", True)
        self.assertTrue(connector["simulateOutage"])
        server.sync_connector("eam")
        failed = next(m for m in server.STATE["outbox"] if m["connector"] == "eam")
        self.assertEqual(failed["status"], "待重试")

        still_failed = server.retry_outbox_message(failed["id"])
        self.assertEqual(still_failed["status"], "待重试")

        server.set_connector_outage("eam", False)
        retried = server.retry_outbox_message(failed["id"])
        self.assertEqual(retried["status"], "已送达")
        self.assertGreaterEqual(retried["attempts"], 2)


    def inspect(self, target):
        server.create_mission({"type":"inspect","target":target})
        for _ in range(16):
            server.advance_missions()

    def test_no_false_alarm_and_mppt(self):
        self.inspect("A03")
        self.assertFalse(server.STATE["defects"])
        server.trigger_scenario("fuse")
        self.inspect("A01")
        self.assertFalse(server.STATE["defects"])
        self.inspect("A03")
        target=server.target_string()
        self.assertEqual(len(server.same_mppt_strings(target)),4)
        for row in (server.STATE["alarms"][0],server.STATE["defects"][0]):
            self.assertIn(target["mppt"],row["location"])

    def test_zone_validation_and_persistence(self):
        s=server
        s.trigger_scenario("dust")
        ctx=s.decision.context(s.STATE)
        params=dict(water=5,waterLimit=5,labor=250,equipment=100,power=30,waterPrice=2,transport=100,
                    price=.35,minSun=100,heat=58,minutes=60,shift=120,crews=1,machines=1,days=2,energy=10000)
        req=dict(params=params,requestId="single",siteRevision=ctx["siteRevision"],assetRevision=ctx["assetRevision"],
                 weatherRevision=ctx["forecast"]["revision"],alarmId=s.STATE["scenarioEvents"]["dust"],day=0,road=0,
                 selected=[dict(id="A05",kwh=3000,loss=.3,eff=.8)])
        second=dict(id="A06",kwh=3000,loss=.3,eff=.8)
        for change in [dict(road=2),dict(assetRevision="old"),dict(siteRevision="old"),dict(weatherRevision="old"),
                       dict(selected=req["selected"]+[second]),dict(params=dict(params,crews=0))]:
            with self.assertRaises(ValueError): s.wash_batch(dict(req,**change))
        self.assertFalse(s.STATE["workOrders"])
        ids=s.wash_batch(req)
        self.assertEqual(s.wash_batch(req),ids)
        with self.assertRaises(ValueError):s.wash_batch(dict(req,requestId="second",selected=[second]))
        for a in ("dispatch","accept","arrive","process"):s.transition_work_order(ids[0],a)
        s.transition_work_order(ids[0],"complete",options={"verifyOutcome":"fail"})
        self.advance_until_verify_done()
        self.assertEqual(s.STATE["workOrders"][0]["status"],"处理中")
        self.assertEqual(s.load_state()["scenario"]["dirty"],["A05","A06"])
        self.assertFalse(s.STATE["workOrders"][0].get("settlement"))

    def test_context_replay_and_comparison(self):
        import json
        from unittest.mock import patch
        ctx=server.decision.context(server.STATE)
        path=_TMP_DIR/"site-test.json"
        path.write_text(json.dumps(ctx),encoding="utf8")
        with patch.dict(os.environ,{"PVOM_CONTEXT":str(path)}):
            self.assertEqual(server.decision.context(server.STATE)["siteId"],ctx["siteId"])
            normal=server.preview_plan({"survey":True,"road":0})
            detour=server.preview_plan({"survey":True,"road":1})
            self.assertEqual(len(normal["routes"]),len(server.STATE["arrays"]))
            self.assertGreater(detour["comparison"][0]["km"],normal["comparison"][0]["km"])
            ctx["siteRevision"]="bad"
            path.write_text(json.dumps(ctx),encoding="utf8")
            with self.assertRaises(ValueError):server.preview_plan({"survey":True})

    def test_dust_duplicate_and_credit(self):
        self.assertIsNone(server.STATE["kpi"]["closedOrderRate"])
        server.trigger_scenario("dust")
        self.inspect("A05-A06")
        self.inspect("A05-A06")
        self.assertEqual(len(server.STATE["defects"]),1)
        w=server.create_work_order({"defectId":server.STATE["defects"][0]["id"]})
        self.assertEqual(len(server.STATE["defects"][0]["reviews"]),1)
        for action in ("dispatch","accept","arrive","process","complete"):
            server.transition_work_order(w["id"],action)
        self.advance_until_verify_done()
        server.transition_work_order(w["id"],"close")
        self.inspect("A05-A06")
        self.assertEqual(len(server.STATE["defects"]),1)
        self.assertEqual(server.STATE["kpi"]["recoveredKwh"],178)
        self.assertEqual(server.STATE["kpi"]["closedOrderRate"],100)
        samples=w["recoveryMetrics"]["washSample"]
        self.assertEqual(set(samples),set(server.STATE["dustAreas"]))
        self.assertTrue(all(0 < x["efficiency"] <= 1 and x["after"] > x["before"] for x in samples.values()))
        server.trigger_scenario("dust")
        self.inspect("A05-A06")
        self.assertEqual(len(server.STATE["defects"]),2)

    def test_legacy_wash_rework_restores_all_areas(self):
        server.trigger_scenario("dust")
        self.inspect("A05-A06")
        w=server.create_work_order({"defectId":server.STATE["defects"][0]["id"]})
        for action in ("dispatch","accept","arrive","process","complete","rework"):
            server.transition_work_order(w["id"],action)
        self.advance_until_verify_done()
        self.assertEqual(set(server.STATE["scenario"]["dirty"]),set(server.STATE["dustAreas"]))
        self.assertNotIn("dust",server.STATE["scenario"]["recovered"])
        self.assertFalse(w["verifyPassed"])

    def test_stale_verify_and_callback(self):
        server.trigger_scenario("fuse")
        self.inspect("A03")
        w=server.create_work_order({"defectId":server.STATE["defects"][0]["id"]})
        for a in ("dispatch","accept","arrive","process","complete","rework"):
            server.transition_work_order(w["id"],a)
        self.advance_until_verify_done()
        self.assertEqual(w["status"],"处理中")
        self.assertFalse(w["verifyPassed"])
        for _ in range(2):
            server.receive_eam_callback({"eventId":"ext-1","woCode":w["code"],"status":"ok"})
        self.assertEqual(len(w["externalCallbacks"]),1)
        keys=[x["idempotencyKey"] for x in server.STATE["outbox"]]
        self.assertEqual(len(keys),len(set(keys)))

    def test_retention(self):
        server.set_connector_outage("eam",True)
        item=server.integration_event("eam","first","delayed")
        for _ in range(210):
            log=server.integration_event("message","sync","test")
        server.save_state()
        restored=server.load_state()
        self.assertEqual(restored["integrationLogs"][0],log)
        self.assertTrue(any(m["logId"]==item["id"] for m in restored["outbox"]))

    def test_replay(self):
        rows=[dict(ts=f"2026-12-15T10:00:0{i}",current=v,peers=[8,8,8]) for i,v in enumerate([.1,.1,.1,None])]
        result=server.pilot.diagnose({"samples":rows})["results"]
        self.assertEqual(result[2]["decision"],"疑似断路")
        self.assertEqual(result[3]["decision"],"人工复核")

    def test_fleet_queue(self):
        for name in ("one","one","two"):
            server.create_mission({"drone":name})
        server.advance_missions()
        self.assertEqual([m["status"] for m in server.STATE["missions"][:3]],["飞行中","排队中","飞行中"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
