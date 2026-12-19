import json
import tempfile
import unittest
from pathlib import Path

from .p2_south_joint_benchmark import _p95, _failure_cases, render_report


class P2SouthBenchmarkTests(unittest.TestCase):
    def test_p95_is_deterministic_nearest_rank(self):
        self.assertEqual(_p95([0.4, 0.1, 0.3, 0.2, 0.5]), 0.5)
        self.assertEqual(_p95([]), None)

    def test_failure_report_is_explicit_when_empty(self):
        self.assertEqual(_failure_cases({"unassigned_tasks": [], "deferred_tasks": [], "evidence_rejected": []}),
                         [{"kind": "none", "reason": "no recorded planning/evidence failure"}])

    def test_report_contains_fairness_and_assumption_sections(self):
        result = {
            "scenario_id": "P2-TEST", "seed": 42, "boundary_status": "unverified_boundary",
            "scenario_fingerprint": "scene", "frozen_task_telemetry_sha256": "tasks",
            "arms": {
                "baseline_greedy": {"task_completion_rate": 1, "assignment_rate": 1,
                                    "estimated_energy_wh": 10, "estimated_remaining_energy_wh_total": 5,
                                    "estimated_remaining_energy_wh_min": 5, "makespan_s": 2,
                                    "replan_p95_s": 0.1, "failure_cases": [], "replan_cases": []},
                "joint_fleet_route": {"task_completion_rate": 1, "assignment_rate": 1,
                                      "estimated_energy_wh": 9, "estimated_remaining_energy_wh_total": 6,
                                      "estimated_remaining_energy_wh_min": 6, "makespan_s": 2,
                                      "replan_p95_s": 0.1, "failure_cases": [], "replan_cases": []},
            },
            "assumptions": {
                "uav_count": 1, "vehicle_count": 1, "uav_battery_wh": [1280],
                "uav_reserve_wh": [256], "uav_cruise_speed_mps": [13],
                "uav_cruise_power_w": [240], "uav_hover_power_w": [260],
                "vehicle_speed_mps": [12], "vehicle_deploy_s": [90], "vehicle_recover_s": [90],
                "wind_speed_mps": [4], "missing_measured_fields": ["measured battery curve"],
            },
        }
        report = render_report(result)
        self.assertIn("同一场景/告警任务", report)
        self.assertIn("缺少以下现场实测数据", report)


if __name__ == "__main__":
    unittest.main()
