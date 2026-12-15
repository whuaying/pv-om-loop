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

    def test_reset_loads_integration_catalog(self):
        self.assertEqual(len(server.STATE["connectors"]), 7)
        self.assertEqual(len(server.STATE["mappings"]), 7)
        self.assertTrue(server.STATE["integrationLogs"])
        self.assertIn("navigation", server.STATE["gis"])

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
