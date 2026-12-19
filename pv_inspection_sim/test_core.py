"""Focused P0 invariants; run with python -m unittest pv_inspection_sim.test_core."""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from .core import Planner, dumps, generate_scenario, optimize_joint, replan, simulate


class SimulatorP0Test(unittest.TestCase):
    def small(self, **overrides):
        cfg = {"seed": 7, "width_m": 150, "height_m": 110, "resolution_m": 5,
               "array_rows": 1, "array_cols": 2, "asset_width_m": 42, "asset_height_m": 32,
               "uav_count": 2, "base_count": 1, "obstacles": False, "fault_count": 1}
        cfg.update(overrides)
        return generate_scenario(cfg)

    def test_seed_reproducibility_and_seed_variation(self):
        self.assertEqual(dumps(self.small()), dumps(self.small()))
        self.assertNotEqual(self.small(seed=7)["terrain"], self.small(seed=8)["terrain"])

    def test_plan_and_replay_have_monotonic_waypoints_and_unique_tasks(self):
        scenario = self.small()
        plan = Planner(scenario).plan()
        self.assertEqual(plan["plan_status"], "feasible")
        assigned = [t for m in plan["missions"] for t in m["task_ids"]]
        self.assertEqual(len(assigned), len(set(assigned)))
        self.assertEqual(set(assigned), {t["task_id"] for t in scenario["tasks"]})
        for mission in plan["missions"]:
            points = mission["waypoints"]
            self.assertGreaterEqual(len(points), 3)  # outbound, coverage, routed return
            self.assertTrue(all(a["timestamp_s"] < b["timestamp_s"] for a,b in zip(points,points[1:])))
            self.assertLessEqual(mission["estimated_energy_wh"] + next(u["reserve_wh"] for u in scenario["uavs"] if u["uav_id"]==mission["uav_id"]),
                                 next(u["battery_wh"] for u in scenario["uavs"] if u["uav_id"]==mission["uav_id"]))
        replay=simulate(scenario,plan)
        self.assertEqual(replay["metrics"]["completed_missions"],len(plan["missions"]))
        self.assertEqual(replay["metrics"]["timestamp_violations"],0)
        self.assertEqual(replay["metrics"]["unexecuted_task_ids"],[])

    def test_executor_counts_duplicate_task_assignments(self):
        s=self.small()
        plan=Planner(s).plan()
        plan["missions"][1]["task_ids"]=list(plan["missions"][0]["task_ids"])
        result=simulate(s,plan)
        self.assertGreater(result["metrics"]["simulation_hard_constraint_violations"],0)
        self.assertLess(result["metrics"]["completed_missions"],len(plan["missions"]))

    def test_obstacle_is_not_crossed_by_any_waypoint_segment(self):
        scenario=self.small(array_cols=1, obstacle_clearance_m=9)
        scenario["obstacles"]=[{"obstacle_id":"O","type":"circle","center_xy_m":[75,55],"radius_m":8,"height_m":5}]
        plan=Planner(scenario).plan()
        planner=Planner(scenario)
        for mission in plan["missions"]:
            pts=mission["waypoints"]
            for a,b in zip(pts,pts[1:]):
                n=max(1,int(((b["x_m"]-a["x_m"])**2+(b["y_m"]-a["y_m"])**2)**.5))
                for i in range(n+1):
                    f=i/n; x=a["x_m"]+f*(b["x_m"]-a["x_m"]); y=a["y_m"]+f*(b["y_m"]-a["y_m"])
                    self.assertFalse(planner.blocked(x,y), (x,y))

    def test_energy_shortage_is_explicit(self):
        scenario=self.small(battery_wh=1,reserve_wh=1)
        plan=Planner(scenario).plan()
        self.assertEqual(plan["plan_status"],"partial")
        self.assertEqual(len(plan["unassigned_tasks"]),len(scenario["tasks"]))

    def test_no_uav_empty_tasks_and_unavailable_base_are_stable(self):
        scenario=self.small(uav_count=0)
        self.assertEqual(Planner(scenario).plan()["plan_status"],"partial")
        scenario=self.small(); scenario["tasks"]=[]
        self.assertEqual(Planner(scenario).plan()["plan_status"],"feasible")
        scenario=self.small(base_unavailable=True)
        self.assertEqual(Planner(scenario).plan()["plan_status"],"partial")

    def test_unreachable_airspace_is_returned_as_unassigned(self):
        s=self.small()
        s["no_fly_zones"]=[{"zone_id":"closed","type":"polygon","polygon_xy_m":[[0,0],[150,0],[150,110],[0,110]]}]
        plan=Planner(s).plan()
        self.assertEqual(plan["plan_status"],"partial")
        self.assertEqual(len(plan["unassigned_tasks"]),len(s["tasks"]))
        self.assertEqual(plan["metrics"]["safety_violations"],0)

    def test_shared_base_serializes_sorties(self):
        scenario=self.small(uav_count=2,array_cols=2)
        plan=Planner(scenario).plan()
        starts=[m["start_time_s"] for m in plan["missions"]]
        self.assertEqual(starts,sorted(starts))
        self.assertEqual(len(set(starts)),len(starts))

    def test_ground_launch_and_landing_waypoints_match_base_height(self):
        scenario=self.small()
        plan=Planner(scenario).plan()
        base={b["base_id"]:b for b in scenario["bases"]}
        for mission in plan["missions"]:
            points=mission["waypoints"]
            self.assertEqual(points[0]["z_m"],base[mission["base_id"]]["position_m"][2])
            self.assertEqual(points[-1]["z_m"],base[mission["base_id"]]["position_m"][2])
            self.assertGreater(points[1]["z_m"],points[0]["z_m"])
            self.assertGreater(points[-2]["z_m"],points[-1]["z_m"])

    def test_fleet_screening_uses_same_scenario_and_has_feasible_candidate(self):
        from .core import optimize_fleet
        result=optimize_fleet(self.small(uav_count=2),[1,2,3])
        self.assertIsNotNone(result["lowest_count_feasible"])
        self.assertEqual([r["uav_count"] for r in result["candidates"]],[1,2,3])

    def test_concave_scanline_splits_at_notch(self):
        scenario=self.small(array_cols=1)
        scenario["assets"][0]["polygon_xy_m"]=[[20,20],[100,20],[100,95],[75,95],[75,45],[45,45],[45,95],[20,95]]
        planner=Planner(scenario)
        spans=planner._scanline_segments(scenario["assets"][0]["polygon_xy_m"],60)
        self.assertEqual(len(spans),2)

    def test_ids_and_geometries_are_unique_and_valid(self):
        from .core import _valid_polygon
        s=self.small(array_rows=2,array_cols=3)
        self.assertEqual(len({a["asset_id"] for a in s["assets"]}),len(s["assets"]))
        self.assertTrue(all(_valid_polygon(a["polygon_xy_m"]) for a in s["assets"]))
        s["assets"][0]["polygon_xy_m"]=[[0,0],[10,10],[0,10],[10,0]]
        with self.assertRaises(ValueError): Planner(s)

    def test_local_enu_vertical_datum_contract_is_enforced(self):
        s=self.small()
        s["coordinate_system"]["type"]="WGS84_lon_lat"
        with self.assertRaises(ValueError): Planner(s)
        s=self.small();s["coordinate_system"]["vertical_datum"]=""
        with self.assertRaises(ValueError): Planner(s)

    def test_astar_avoids_obstacle_midsegment(self):
        s=self.small(array_cols=1,obstacle_clearance_m=0)
        s["obstacles"]=[{"obstacle_id":"mid","type":"circle","center_xy_m":[75,55],"radius_m":12,"height_m":20}]
        p=Planner(s)
        route=p.astar((20,55),(130,55))
        self.assertIsNotNone(route)
        self.assertGreater(len(route),2)
        self.assertTrue(all(p._line_clear(a,b) for a,b in zip(route,route[1:])))

    def test_astar_rejects_diagonal_corner_cut(self):
        s=self.small(resolution_m=10,width_m=100,height_m=100,array_cols=1)
        s["obstacles"]=[{"obstacle_id":"corner","type":"polygon","polygon_xy_m":[[49,39],[51,39],[51,51],[49,51]],"height_m":20}]
        p=Planner(s)
        route=p.astar((40,40),(60,60))
        self.assertIsNotNone(route)
        self.assertTrue(all(p._line_clear(a,b) for a,b in zip(route,route[1:])))
        self.assertGreater(len(route),2)

    def test_s4_multistart_coverage_route_is_not_worse_than_snake_baseline(self):
        scenario=self.small(array_cols=1,asset_width_m=110,asset_height_m=80,
                            width_m=150,height_m=110,obstacles=False)
        asset=scenario["assets"][0]
        start=tuple(scenario["bases"][0]["position_m"][:2])
        snake=Planner(scenario,"S2").coverage_path(asset,start)
        improved=Planner(scenario,"S4").coverage_path(asset,start)
        self.assertIsNotNone(snake[0]);self.assertIsNotNone(improved[0])
        self.assertLessEqual(improved[3]+improved[4],snake[3]+snake[4]+1e-9)
        checker=Planner(scenario,"S4")
        self.assertTrue(all(checker._line_clear(a,b) for a,b in zip(improved[0],improved[0][1:])))

    def test_polygon_obstacle_blocks_and_splits_scanline(self):
        s=self.small(array_cols=1)
        s["obstacles"]=[{"obstacle_id":"poly","type":"polygon","polygon_xy_m":[[25,20],[35,20],[35,40],[25,40]],"height_m":10}]
        p=Planner(s)
        self.assertTrue(p.blocked(30,30))
        spans=p._scanline_segments(s["assets"][0]["polygon_xy_m"],30)
        self.assertEqual(len(spans),2)

    def test_terrain_following_and_segment_clearance(self):
        s=self.small(terrain_type="hills")
        plan=Planner(s).plan()
        self.assertTrue(plan["missions"])
        replay=simulate(s,plan)
        self.assertEqual(replay["metrics"]["simulation_hard_constraint_violations"],0)
        checker=Planner(s)
        for m in plan["missions"]:
            for a,b in zip(m["waypoints"],m["waypoints"][1:]):
                self.assertTrue(checker._line_clear((a["x_m"],a["y_m"]),(b["x_m"],b["y_m"])))

    def test_execution_recomputes_energy_and_violation_count(self):
        s=self.small()
        plan=Planner(s).plan()
        m=plan["missions"][0]
        m["estimated_energy_wh"]=0
        # Make a transit segment violate clearance at its midpoint while keeping
        # the original estimate untouched to ensure the executor checks geometry.
        p=m["waypoints"][2]
        p["z_m"]=Planner(s).elevation(p["x_m"],p["y_m"])
        result=simulate(s,plan)
        self.assertGreater(result["metrics"]["simulation_hard_constraint_violations"],0)
        self.assertGreater(result["metrics"]["estimated_energy_wh"],0)

    def test_task_release_and_capacity_schedule(self):
        s=self.small(uav_count=2,array_cols=2)
        s["tasks"][0]["release_time_s"]=1234
        s["bases"][0]["capacity"]=2
        plan=Planner(s).plan()
        m=next(m for m in plan["missions"] if m["task_ids"]==[s["tasks"][0]["task_id"]])
        self.assertGreaterEqual(m["start_time_s"],1234)

    def test_task_assignment_no_duplicates_or_silent_loss(self):
        s=self.small(array_rows=2,array_cols=3,uav_count=2)
        plan=Planner(s).plan()
        assigned=[task for m in plan["missions"] for task in m["task_ids"]]
        missing=[u["task_id"] for u in plan["unassigned_tasks"]]
        self.assertEqual(len(assigned),len(set(assigned)))
        self.assertEqual(set(assigned)|set(missing),{t["task_id"] for t in s["tasks"]})
        self.assertFalse(set(assigned)&set(missing))

    def test_cli_run_serializes_json_under_temp_directory(self):
        temp_root=Path(tempfile.gettempdir())/"opencode"
        temp_root.mkdir(parents=True,exist_ok=True)
        scenario=self.small()
        with tempfile.TemporaryDirectory(dir=str(temp_root)) as td:
            scenario_path=Path(td)/"scenario.json"
            output_path=Path(td)/"run.json"
            scenario_path.write_text(dumps(scenario),encoding="utf-8")
            result=subprocess.run([sys.executable,"-m","pv_inspection_sim","run","--scenario",str(scenario_path),"--output",str(output_path)],
                                  cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True,check=False)
            self.assertEqual(result.returncode,0,result.stderr)
            artifact=json.loads(output_path.read_text(encoding="utf-8"))
            self.assertIn("simulation",artifact)

    def test_cross_pythonhashseed_determinism(self):
        code="import json; from pv_inspection_sim.core import generate_scenario,dumps; print(dumps(generate_scenario({'seed':73,'width_m':120,'height_m':100,'resolution_m':10,'array_rows':1,'array_cols':2})))"
        outputs=[]
        for hashseed in ("1","98765"):
            env=dict(os.environ,PYTHONHASHSEED=hashseed,PYTHONDONTWRITEBYTECODE="1")
            p=subprocess.run([sys.executable,"-c",code],cwd=str(Path(__file__).resolve().parents[1]),env=env,capture_output=True,text=True,check=False)
            self.assertEqual(p.returncode,0,p.stderr)
            outputs.append(p.stdout)
        self.assertEqual(outputs[0],outputs[1])

    def test_zero_candidate_fleet_and_zero_capacity_results(self):
        from .core import optimize_fleet
        no_uavs=self.small(uav_count=0)
        plan=Planner(no_uavs).plan()
        self.assertEqual(plan["plan_status"],"partial")
        fleet=optimize_fleet(self.small(),[0,1])
        self.assertEqual([r["uav_count"] for r in fleet["candidates"]],[0,1])

    def test_replan_preserves_completed_tasks_and_releases_remaining_at_event_time(self):
        s=self.small(array_cols=3,uav_count=2)
        initial=Planner(s).plan()
        done=initial["missions"][0]["task_ids"]
        result=replan(s,initial,{"type":"uav_unavailable","timestamp_s":500,"uav_id":"UAV-02",
                                 "completed_task_ids":done})
        remaining={t["task_id"] for t in s["tasks"]}-set(done)
        assigned={tid for m in result["missions"] for tid in m["task_ids"]}
        missing={x["task_id"] for x in result["unassigned_tasks"]}
        self.assertEqual(result["plan_version"],2)
        self.assertEqual(result["completed_task_ids"],done)
        self.assertEqual(result["remaining_task_ids"],sorted(remaining))
        self.assertTrue(assigned|missing <= remaining)
        self.assertFalse(assigned & set(done))
        self.assertTrue(all(m["start_time_s"]>=500 for m in result["missions"]))

    def test_replan_alarm_adds_task_without_resetting_completed_work(self):
        s=self.small()
        initial=Planner(s).plan()
        done=initial["missions"][0]["task_ids"]
        asset_id=s["assets"][-1]["asset_id"]
        result=replan(s,initial,{"type":"new_alarm","timestamp_s":300,"asset_id":asset_id,
                                 "task_id":"ALARM-1","completed_task_ids":done})
        task_ids={t["task_id"] for t in s["tasks"]}-set(done)
        task_ids.add("ALARM-1")
        self.assertEqual(set(result["remaining_task_ids"]),task_ids)
        self.assertIn("ALARM-1",{tid for m in result["missions"] for tid in m["task_ids"]})
        self.assertEqual(result["completed_task_ids"],done)

    def test_replan_rejects_unknown_event_references(self):
        s=self.small(); plan=Planner(s).plan()
        with self.assertRaises(ValueError):
            replan(s,plan,{"type":"uav_unavailable","timestamp_s":1,"uav_id":"missing"})
        s["tasks"].append({"task_id":"NOT-IN-OLD-PLAN","asset_ids":[s["assets"][0]["asset_id"]],
                            "type":"routine_coverage","priority":1,"release_time_s":0,"deadline_s":86400,
                            "sensor":"rgb","service_s":0})
        with self.assertRaisesRegex(ValueError,"assigned in previous_plan"):
            replan(s,plan,{"type":"uav_unavailable","timestamp_s":1,"uav_id":"UAV-01",
                           "completed_task_ids":["NOT-IN-OLD-PLAN"]})

    def test_s4_emits_per_uav_metrics_and_route_distance_components(self):
        s=self.small(array_cols=3,uav_count=2)
        plan=Planner(s,"S4").plan()
        baseline=Planner(s,"S2").plan()
        self.assertEqual(plan["plan_status"],baseline["plan_status"])
        self.assertEqual(plan["metrics"]["unassigned_task_count"],baseline["metrics"]["unassigned_task_count"])
        self.assertEqual(len(plan["uav_metrics"]),2)
        for mission in plan["missions"]:
            self.assertAlmostEqual(mission["estimated_distance_m"],mission["inspection_distance_m"]+
                                   mission["transit_distance_m"]+mission["return_distance_m"],places=2)
        self.assertEqual(simulate(s,plan)["metrics"]["simulation_hard_constraint_violations"],0)

    def test_joint_optimizer_only_returns_safe_nonregressing_plan(self):
        s=self.small(array_cols=3,uav_count=2)
        plan=optimize_joint(s,max_iterations=1)
        baseline=Planner(s,"S4").plan()
        self.assertEqual(plan["plan_status"],baseline["plan_status"])
        self.assertLessEqual(plan["optimization"]["final_objective"],plan["optimization"]["initial_objective"])
        self.assertEqual(simulate(s,plan)["metrics"]["simulation_hard_constraint_violations"],0)


if __name__ == "__main__":
    unittest.main()
