# -*- coding: utf-8 -*-
"""本轮对标优化的关键防回归测试：重复凭据、地面里程原点、清洗工艺约束。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("PVOM_DB", str(Path(tempfile.mkdtemp(prefix="pvom-v45-")) / "test.db"))

import decision  # noqa: E402
import fusion  # noqa: E402
import operations  # noqa: E402
import server  # noqa: E402


def _clean_params(**overrides):
    params = dict(
        water=1.0, waterLimit=999.0, labor=1.0, equipment=1.0, power=1.0,
        waterPrice=1.0, transport=1.0, price=1.0, minSun=0.0, heat=999.0,
        minutes=30, shift=480, crews=1, machines=1, days=1,
    )
    params.update(overrides)
    return params


class FusionEvidenceTest(unittest.TestCase):
    def test_same_reference_is_one_independent_credential(self):
        cfg = {"revision": 1, "sources": {"a": "来源A", "b": "来源B"}}

        def provider(ref):
            return lambda: ("dust", "判读一致", ref)

        same = fusion.evaluate(
            cfg, ["a", "b"], "dust",
            {"a": provider("EV-1"), "b": provider("  ev-1  ")},
        )
        self.assertEqual(same["direct"], 2)
        self.assertEqual(same["independentDirect"], 1)
        self.assertEqual(same["duplicateCount"], 1)
        duplicate = next(r for r in same["rows"] if r["id"] == "b")
        self.assertFalse(duplicate["independent"])
        self.assertEqual(duplicate["duplicateOf"], "a")
        self.assertNotIn("多源一致", same["reason"])
        self.assertIn("单源初筛", same["reason"])

        distinct = fusion.evaluate(
            cfg, ["a", "b"], "dust",
            {"a": provider("EV-1"), "b": provider("EV-2")},
        )
        self.assertEqual(distinct["independentDirect"], 2)
        self.assertEqual(distinct["duplicateCount"], 0)


class GroundMileageTest(unittest.TestCase):
    def test_negative_coordinates_use_origin_and_nonnegative_distance(self):
        ctx = {"site": {"arrays": [{"id": "A01", "center": [-400, -400]}],
                        "groundOrigin": [100, 100]}}
        planner = dict(routes=[], pending=[], makespanSec=0)
        with patch("teamkit.terrain.planner.schedule", return_value=planner):
            rows = decision.compare(ctx, [], [], None, 0)
        manual = next(r for r in rows if r["mode"] == "人工全检")
        # 相对出发点 (100, 100) 的曼哈顿往返：2 * (500 + 500) / 1000 = 2 km。
        self.assertEqual(manual["km"], 2.0)
        self.assertTrue(manual["feasible"])

    def test_invalid_origin_rejected(self):
        ctx = {"site": {"arrays": [{"id": "A01", "center": [0, 0]}],
                        "groundOrigin": ["x", 0]}}
        with self.assertRaises(ValueError):
            decision.compare(ctx, [], [], None, 0)


class ProjectProfileTest(unittest.TestCase):
    def test_project_capacity_does_not_replace_demo_model_capacity(self):
        server.reset_state()
        state = server.load_state()
        project = state["station"]["project"]

        self.assertEqual(project["id"], "KUBUQI-INTEGRATED-PROJECT")
        self.assertEqual(project["totalCapacityMw"], 1000)
        self.assertIn("风电/光伏拆分待核实", project["capacityBasis"])
        self.assertEqual(state["kpi"]["capacityMw"], 120)
        self.assertEqual(len(state["arrays"]), 6)


class CleaningMethodGuardTest(unittest.TestCase):
    def setUp(self):
        server.reset_state()
        server.trigger_scenario("dust")
        self.state = server.STATE
        self.ctx = server.decision.context(self.state)
        self.alarm = server.find_open_scenario_alarm("dust")
        dirty = self.state["scenario"].get("dirty", self.state["dustAreas"])
        self.area = dirty[0]

    def _payload(self, params):
        return dict(
            alarmId=self.alarm["id"],
            assetRevision=self.state["assetBook"]["revision"],
            siteRevision=self.ctx["siteRevision"],
            weatherRevision=self.ctx["forecast"]["revision"],
            selected=[{"id": self.area}],
            params=params,
            road=0,
            day=0,
        )

    def test_rain_scenario_cannot_create_field_order(self):
        payload = self._payload(_clean_params(method="rain"))
        with self.assertRaisesRegex(ValueError, "等待降雨"):
            operations.check_batch(self.state, payload, self.alarm, self.ctx)

    def test_negative_optional_process_cost_rejected(self):
        params = _clean_params(method="robot_dry", robotDepreciation=-1)
        payload = self._payload(params)
        with self.assertRaisesRegex(ValueError, "robotDepreciation"):
            operations.check_batch(self.state, payload, self.alarm, self.ctx)


if __name__ == "__main__":
    unittest.main()
