"""Tests for the air-ground closed loop (synthetic, task-level evidence)."""
from __future__ import annotations

import copy
import unittest

from pv_inspection_sim.airground import (
    build_scenario, compare_event_cases, cost_drivers, evaluate_alarm_detection,
    plan_mission, replan_closed_loop, run_closed_loop, screen_alarms,
)
from pv_inspection_sim.airground.airground import _graph, _strip_matched_altitude


def _screen(s):
    return screen_alarms(s["telemetry"])


class AirGroundTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenario = build_scenario()
        cls.plan = run_closed_loop(cls.scenario, launch_mode="mobile", screened=True)
        cls.full = run_closed_loop(cls.scenario, launch_mode="mobile", screened=False)

    def test_deterministic(self):
        again = run_closed_loop(build_scenario(), launch_mode="mobile", screened=True)
        self.assertEqual(
            [(s["mission_id"], s["start_time_s"], s["end_s"]) for s in self.plan["sorties"]],
            [(s["mission_id"], s["start_time_s"], s["end_s"]) for s in again["sorties"]])

    def test_screening_finds_fault_assets(self):
        alarms = _screen(self.scenario)["alarms"]
        self.assertEqual({a["asset_id"] for a in alarms}, {"A05", "A10", "A12"})
        self.assertEqual(self.plan["screening"]["stats"]["affected_asset_count"], 3)

    def test_screening_does_not_read_truth(self):
        # Corrupting truth_only must not change observable screening output.
        s = copy.deepcopy(self.scenario)
        s["telemetry"]["truth_only"] = {"faults": []}
        self.assertEqual(
            [a["alarm_id"] for a in _screen(s)["alarms"]],
            [a["alarm_id"] for a in _screen(self.scenario)["alarms"]])

    def test_persistence_gate(self):
        s = copy.deepcopy(self.scenario)
        # Keep only the first snapshot: persistence=2 must yield no alarms.
        s["telemetry"] = {"series": [s["telemetry"]["series"][0]],
                          "truth_only": s["telemetry"].get("truth_only", {})}
        self.assertEqual(screen_alarms(s["telemetry"])["alarms"], [])

    def test_alarm_detection_evaluation(self):
        ev = evaluate_alarm_detection(self.scenario, self.plan["screening"])
        self.assertEqual(ev["true_positive_assets"], ["A05", "A10", "A12"])
        self.assertEqual(ev["false_positive_assets"], [])
        self.assertEqual(ev["missed_fault_assets"], [])

    def test_every_alarm_asset_has_recheck_task(self):
        ids = {t["task_id"] for t in self.plan["tasks"]}
        for aid in ("A05", "A10", "A12"):
            self.assertIn(f"RECHECK-{aid}", ids)
        recheck = next(t for t in self.plan["tasks"] if t["task_id"] == "RECHECK-A05")
        self.assertEqual(len(recheck["alarm_ids"]), 3)

    def test_screened_defers_nondue_noalarm(self):
        deferred = {d["asset_id"] for d in self.plan["deferred_tasks"]}
        self.assertEqual(deferred, {"A01", "A06", "A07", "A11"})
        self.assertEqual(self.plan["metrics"]["deferred_task_count"], 4)
        self.assertEqual(len(self.full["tasks"]), 15)

    def test_road_graph_connected_and_blocking(self):
        graph = _graph(self.scenario)
        for stop in self.scenario["stops"]:
            self.assertIn(stop["node"], graph)
        blocked = _graph(self.scenario, ("RD-H2",))
        # Stops served only by RD-H2 are isolated (their ground work becomes
        # explicitly unassigned); the rest of the network stays connected.
        removed = {s["node"] for s in self.scenario["stops"]} - set(blocked)
        self.assertTrue(removed)
        self.assertIn(self.scenario["depot"]["node"], blocked)

    def test_road_block_ground_unassigned_but_air_flies(self):
        plan = run_closed_loop(self.scenario, launch_mode="mobile", screened=True,
                               blocked_road_ids=("RD-H2",))
        self.assertEqual(plan["plan_status"], "partial")
        self.assertEqual(plan["metrics"]["unassigned_task_ids"], [])
        self.assertTrue(plan["metrics"]["ground_unassigned_task_ids"])
        # All aerial evidence accepted, but closure stays at needs_review
        # because required ground checks are unassigned.
        self.assertEqual(plan["closed_loop"]["closure_status"], "needs_review")
        # Aerial work still launched from alternate reachable stops.
        aids = {s["task_ids"][0] for s in plan["sorties"]}
        self.assertIn("RECHECK-A05", aids)

    def test_strip_altitude_divides_array_height(self):
        asset = next(a for a in self.scenario["assets"] if a["asset_id"] == "A05")
        uav = next(u for u in self.scenario["uavs"] if u.get("platform") == "multirotor")
        import math
        alt, count = _strip_matched_altitude(self.scenario, uav, asset)
        spacing = 2 * alt * math.tan(math.radians(70) / 2) * 0.75
        height = 100.0
        self.assertAlmostEqual(spacing * count, height, places=6)

    def test_endurance_and_independent_replay(self):
        battery = {u["uav_id"]: u["battery_wh"] for u in self.scenario["uavs"]}
        for sortie in self.plan["sorties"]:
            self.assertEqual(
                sortie["independent_replay"]["simulation_hard_constraint_violations"], 0)
            self.assertLessEqual(sortie["estimated_energy_wh"],
                                 battery[sortie["uav_id"]])

    def test_no_vtol_when_disabled(self):
        self.assertEqual({s["platform"] for s in self.plan["sorties"]}, {"multirotor"})
        self.assertEqual({s["platform"] for s in self.full["sorties"]}, {"multirotor"})

    def test_vtol_only_for_routine(self):
        plan = run_closed_loop(self.scenario, launch_mode="mobile", screened=True, use_vtol=True)
        tasks = {t["task_id"]: t for t in plan["tasks"]}
        for s in plan["sorties"]:
            if s["platform"] == "vtol":
                for tid in s["task_ids"]:
                    self.assertEqual(tasks[tid]["type"], "routine_coverage")
        self.assertEqual(plan["closed_loop"]["closure_status"], "ready_for_review")

    def test_ground_tasks_separate_and_complete(self):
        self.assertEqual(self.plan["metrics"]["ground_task_required_count"], 16)
        self.assertEqual(self.plan["metrics"]["ground_task_completed_count"], 16)
        kinds = {g["kind"] for g in self.plan["ground_tasks"]}
        self.assertEqual(kinds, {"under_panel_cable", "combiner_box"})
        self.assertEqual(len(self.plan["ground_tasks"]), len({g["task_id"] for g in self.plan["ground_tasks"]}))

    def test_evidence_closure(self):
        self.assertEqual(self.plan["closed_loop"]["closure_status"], "ready_for_review")
        self.assertEqual(len(self.plan["closed_loop"]["accepted_task_ids"]),
                         self.plan["closed_loop"]["executed_tasks"])

    def test_evidence_rejected_rework_refly(self):
        first = self.plan["sorties"][0]
        target = first["task_ids"][0]
        replanned = replan_closed_loop(self.scenario, self.plan, {
            "type": "evidence_rejected", "timestamp_s": first["end_s"] + 1,
            "task_id": target})
        self.assertEqual(replanned["plan_version"], 2)
        self.assertNotIn(target, replanned["frozen_task_ids"])
        attempts = [s["attempt"] for s in replanned["sorties"] if target in s["task_ids"]]
        self.assertIn(2, attempts)
        self.assertEqual(replanned["metrics"]["ground_task_completed_count"],
                         replanned["metrics"]["ground_task_required_count"])
        self.assertEqual(replanned["closed_loop"]["closure_status"], "ready_for_review")
        # Input plan untouched.
        self.assertEqual(len(self.plan["sorties"]), len(self.plan["ground_tasks"]) // 2)

    def test_replan_road_blocked_freezes_completed(self):
        replanned = replan_closed_loop(self.scenario, self.plan, {
            "type": "road_blocked", "timestamp_s": 400, "road_id": "RD-H2"})
        self.assertEqual(replanned["plan_version"], 2)
        self.assertTrue(replanned["frozen_task_ids"])
        for tid in replanned["frozen_task_ids"]:
            self.assertTrue(any(tid in s["task_ids"] for s in replanned["frozen_sorties"]))
        self.assertEqual(len(replanned["ground_tasks"]),
                         len({g["task_id"] for g in replanned["ground_tasks"]}))

    def test_compare_event_cases(self):
        result = compare_event_cases(self.scenario)
        by_case = {r["case"]: r for r in result["rows"]}
        self.assertEqual(by_case["baseline"]["plan_status"], "feasible")
        self.assertEqual(by_case["road_block"]["plan_status"], "partial")
        self.assertTrue(by_case["road_block"]["ground_unassigned_task_ids"])
        self.assertEqual(by_case["uav_unavailable"]["unassigned_task_ids"], [])
        self.assertEqual(by_case["vehicle_unavailable"]["unassigned_task_ids"], [])

    def test_cost_drivers_no_currency(self):
        drivers = cost_drivers(self.plan, self.scenario)
        self.assertIsNone(drivers["currency"])
        self.assertGreater(drivers["flight_distance_km"], 0)


if __name__ == "__main__":
    unittest.main()
