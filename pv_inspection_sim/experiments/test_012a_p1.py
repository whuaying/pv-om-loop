import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import run_012a_p1
from .run_012a_p1 import p11, p12, p13, p14, wind_energy


class P1AlgorithmTests(unittest.TestCase):
    def setUp(self):
        self.output = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(run_012a_p1, "OUT", self.output))

    def test_p11_compares_three_deployments_on_same_targets(self):
        rows=p11()
        self.assertEqual({r["deployment"] for r in rows},{"fixed","mobile","hybrid"})
        self.assertEqual({r["target_count"] for r in rows},{6})
        self.assertTrue(all(r["uav_count"]==2 for r in rows))
        raw=json.loads((self.output / "p1_1_deployment_raw.json").read_text(encoding="utf-8"))
        for case in raw["rows"]:
            schedule=case["joint_schedule"]
            self.assertEqual(len(schedule["missions"]),6)
            self.assertEqual(schedule["launch_window_violations"],0)
            for mission in schedule["missions"]:
                self.assertGreaterEqual(mission["launch_s"],mission["ground_arrival_s"])
                self.assertGreaterEqual(mission["energy_margin_wh"],0)
            for key in ("uav_id","ugv_or_pad_id"):
                by_resource={}
                for mission in schedule["missions"]:
                    by_resource.setdefault(mission[key],[]).append(mission)
                for assigned in by_resource.values():
                    assigned.sort(key=lambda m:m["launch_s"])
                    for prev,current in zip(assigned,assigned[1:]):
                        minimum=prev["recharge_ready_s"] if key=="uav_id" else prev["return_s"]
                        self.assertGreaterEqual(current["launch_s"]+1e-6,minimum)

    def test_p12_wind_direction_changes_energy_and_return_margin(self):
        head=wind_energy(1000,0,[(0,300,-4,0)])
        tail=wind_energy(1000,0,[(0,300,4,0)])
        self.assertGreater(head["estimated_energy_wh"],tail["estimated_energy_wh"])
        self.assertIsInstance(head["return_margin_wh"],float)

    def test_p13_milp_and_independent_alns_are_feasible(self):
        result=p13()
        self.assertEqual(len(result["milp"]["assignment"]),8)
        self.assertEqual(len(result["alns"]["assignment"]),8)
        self.assertGreaterEqual(result["optimality_gap_pct"],0)
        self.assertLessEqual(result["optimality_gap_pct"],100)

    def test_p14_uses_at_least_30_reproducible_trials_and_reshoot(self):
        rows,summary=p14()
        self.assertGreaterEqual(summary["trial_count"],30)
        self.assertEqual(len({r["seed"] for r in rows}),len(rows))
        self.assertGreaterEqual(summary["statistics"]["effective_coverage_after_reshoot"]["mean"],
                                summary["statistics"]["effective_coverage_before_reshoot"]["mean"])
        self.assertTrue(all("wind_profile_mps" in r for r in rows))


if __name__=="__main__": unittest.main()
