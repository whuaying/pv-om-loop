"""Unit and regression tests for PV008 Kubuqi South modeling, terrain routing, and energy/closure invariants."""
from __future__ import annotations

import copy
import unittest
from pathlib import Path

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from pv_inspection_sim.airground import (
    build_kubuqi_airground,
    compare_event_cases,
    compare_strategies,
    plan_mission,
    replan_closed_loop,
    run_closed_loop,
)
from pv_inspection_sim.airground.airground import (
    _graph,
    _split_task_for_energy,
    _verify_split_union_coverage,
)
from pv_inspection_sim.airground.closure import grade_plan
from pv_inspection_sim.airground.kubuqi_site import connected_components
from pv_inspection_sim.airground.kubuqi_south import load_kubuqi_south_rasters
from pv_inspection_sim.integration.schemas import validate_airground_plan

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
SOUTH_CONFIG = ROOT / "configs" / "kubuqi_south_config.json"


def _check_vehicle_uav_invariants(plan: dict, scenario: dict) -> list[str]:
    errs: list[str] = []
    vehs = {v["vehicle_id"]: v for v in scenario["vehicles"]}
    by_v: dict[str, list[dict]] = {}
    for seg in plan.get("vehicle_segments", []):
        by_v.setdefault(seg["vehicle_id"], []).append(seg)
    for vid, segs in by_v.items():
        segs.sort(key=lambda x: x["start_s"])
        vcfg = vehs[vid]
        rec_s = float(vcfg["recover_s"])
        max_c = int(vcfg["max_concurrent_uavs"])
        stagger = float(vcfg["launch_stagger_s"])
        turn = float(vcfg["battery_turnaround_s"])
        for i, seg in enumerate(segs):
            if seg.get("recovered_s") is None:
                errs.append(f"{vid} seg {i} missing recovered_s")
            elif not (seg["start_s"] <= seg["end_s"] + 1e-3 <= seg["ready_s"] + 1e-3 <= seg["recovered_s"] + 1e-3):
                errs.append(f"{vid} seg {i} non-monotonic timestamps")
            if i > 0:
                prev = segs[i - 1]
                if prev["recovered_s"] > seg["start_s"] + 1e-2:
                    errs.append(f"{vid} seg {i-1}->{i} overlap")
                if prev["road_node_ids"][-1] != seg["road_node_ids"][0]:
                    errs.append(f"{vid} seg {i-1}->{i} teleport: {prev['road_node_ids'][-1]} != {seg['road_node_ids'][0]}")
        v_sorties = sorted(
            [s for s in plan.get("sorties", []) if s.get("executed") and s.get("carrier_id") == vid],
            key=lambda s: (s["start_time_s"], s["uav_id"]),
        )
        for s in v_sorties:
            matched = [
                seg for seg in segs
                if seg["stop_id"] == s["stop_id"]
                and seg["ready_s"] - 1e-2 <= s["start_time_s"]
                and s["end_s"] <= seg["recovered_s"] - rec_s + 1e-1
            ]
            if not matched:
                errs.append(f"{vid} sortie {s['mission_id']} outside vehicle stop window")
        for idx_s, s in enumerate(v_sorties):
            conc = sum(
                1 for o in v_sorties
                if o["start_time_s"] <= s["start_time_s"] + 1e-6 and o["end_s"] > s["start_time_s"] + 1e-6
            )
            if conc > max_c:
                errs.append(f"{vid} concurrency {conc} > {max_c}")
            if idx_s > 0:
                prev_s = v_sorties[idx_s - 1]
                if prev_s["stop_id"] == s["stop_id"] and s["start_time_s"] - prev_s["start_time_s"] < stagger - 1e-2:
                    errs.append(f"{vid} stagger violated")
        by_u: dict[str, list[dict]] = {}
        for s in v_sorties:
            by_u.setdefault(s["uav_id"], []).append(s)
        for uid, us in by_u.items():
            for a, b in zip(us, us[1:]):
                if b["start_time_s"] < a["end_s"] + turn - 1e-2:
                    errs.append(f"{uid} turnaround violated")
    return errs


class KubuqiSouthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = build_kubuqi_airground(DATA_DIR, site_config_path=SOUTH_CONFIG)
        cls.rasters = load_kubuqi_south_rasters(
            DATA_DIR,
            bounds_utm=cls.scene["site_config"]["site"]["utm_bounds_m"],
            data_subdir=cls.scene["site_config"].get("data_subdir", "kubuqi_south"),
        )
        cls.plan_d = run_closed_loop(cls.scene, launch_mode="mobile", screened=True, strategy="S4")
        cls.plan_b = run_closed_loop(cls.scene, launch_mode="fixed", screened=True, strategy="S4")

    # 1. Self-contained lossless satellite, Copernicus DEM provenance & alignment
    def test_self_contained_lossless_rasters_and_copernicus_dem(self):
        import numpy as np
        import rasterio

        sat_path = DATA_DIR / "kubuqi_south" / "kubuqi_south_satellite.tif"
        dem_path = DATA_DIR / "kubuqi_south" / "kubuqi_south_dem_30m.tif"
        self.assertTrue(sat_path.is_file())
        self.assertTrue(dem_path.is_file())
        with rasterio.open(sat_path) as src:
            self.assertEqual(str(src.crs), "EPSG:32648")
            self.assertEqual((src.width, src.height), (1056, 1155))
            comp = (src.compression.name if src.compression else "NONE").upper()
            self.assertNotIn("JPEG", comp)
        with rasterio.open(dem_path) as dsrc:
            self.assertEqual(str(dsrc.crs), "EPSG:32648")
            arr = dsrc.read(1)
            self.assertTrue(np.all(np.isfinite(arr)))
            self.assertGreater(float(np.min(arr)), 900.0)
            self.assertLess(float(np.max(arr)), 1300.0)

        prov = self.scene["terrain_provenance"]
        self.assertIn("Copernicus", str(prov))
        self.assertFalse(prov.get("extrapolated_from_north_station", False))
        self.assertEqual(self.scene["boundary_status"], "unverified_boundary")
        chk = self.scene["coordinate_system"]["alignment_verification"]
        self.assertTrue(chk["gate_lt_0_001m_passed"])
        self.assertLess(chk["max_alignment_error_m"], 0.001)

    # 2. Multi-polygon geometry, pond exclusion, interior points & zero PV/pond overlap
    def test_multi_polygon_assets_pond_exclusion_and_road_clearance(self):
        self.assertEqual(len(self.scene["assets"]), 13)
        self.assertGreaterEqual(len(self.scene.get("station_boundaries_xy_m", [])), 2)
        pond_poly = Polygon(self.scene["pond_polygon_xy_m"]).buffer(0)
        self.assertGreater(pond_poly.area, 10000.0)

        for asset in self.scene["assets"]:
            poly = Polygon(asset["polygon_xy_m"], asset.get("interior_rings_xy_m", [])).buffer(0)
            self.assertLess(poly.intersection(pond_poly).area, 1.0)
            self.assertTrue(poly.covers(Point(asset["center_xy_m"])), asset["asset_id"])
            for cl in asset["clusters"]:
                self.assertTrue(poly.covers(Point(cl["center_xy_m"])), cl["cluster_id"])
                self.assertTrue(poly.covers(Point(cl["combiner_xy_m"])), cl["cluster_id"])

        graph = _graph(self.scene)
        self.assertEqual(len(connected_components(graph)), 1)
        frame = self.rasters["frame"]
        pv_mask = self.rasters["pv_mask"]
        pond_mask = self.rasters["pond_mask"]
        h, w = pv_mask.shape

        for stop in self.scene["stops"]:
            self.assertIn(stop["node"], graph)
            x, y = stop["position_m"][:2]
            ux, uy = frame.enu_to_utm(x, y)
            col = min(w - 1, max(0, int((ux - frame.utm_bounds[0]) / 10.0)))
            row = min(h - 1, max(0, int((frame.utm_bounds[3] - uy) / 10.0)))
            self.assertEqual(int(pv_mask[row, col]), 0, f"stop {stop['stop_id']} inside PV")
            self.assertEqual(int(pond_mask[row, col]), 0, f"stop {stop['stop_id']} inside pond")

        for road in self.scene["roads"]:
            pts = road["polyline_xy_m"]
            for p0, p1 in zip(pts, pts[1:]):
                steps = max(1, int(((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2) ** 0.5 / 10.0))
                for k in range(steps + 1):
                    t = k / steps
                    x = p0[0] + t * (p1[0] - p0[0])
                    y = p0[1] + t * (p1[1] - p0[1])
                    ux, uy = frame.enu_to_utm(x, y)
                    col = min(w - 1, max(0, int((ux - frame.utm_bounds[0]) / 10.0)))
                    row = min(h - 1, max(0, int((frame.utm_bounds[3] - uy) / 10.0)))
                    self.assertEqual(int(pond_mask[row, col]), 0, f"road {road['road_id']} crosses pond")
                    self.assertEqual(int(pv_mask[row, col]), 0, f"road {road['road_id']} crosses PV")

    def test_mobile_depot_and_roads_clear_main_facility(self):
        hub = next(f for f in self.scene["facilities"] if f["facility_id"] == "HUB-CENTER")
        x0, y0, x1, y1 = hub["bounds_enu_m"]
        x, y = self.scene["depot"]["position_m"][:2]
        self.assertTrue(x < x0 - 35 or x > x1 + 35 or y < y0 - 35 or y > y1 + 35)
        self.assertEqual(self.scene["road_audit"]["hub_compound_crossing_samples_5m"], 0)
        self.assertEqual(self.scene["depot"]["node"], self.scene["fixed_base"]["node"])
        self.assertEqual(self.scene["depot"]["position_m"], self.scene["fixed_base"]["position_m"])
        self.assertIn(self.scene["depot"]["node"], self.scene["road_graph"]["nodes"])

        initial = [s for s in self.plan_d["vehicle_segments"] if s["start_s"] == 0.0]
        self.assertEqual(len(initial), len(self.scene["vehicles"]))
        for segment in initial:
            self.assertAlmostEqual(segment["polyline_xy_m"][0][0], x, places=2)
            self.assertAlmostEqual(segment["polyline_xy_m"][0][1], y, places=2)

    # 3. Strategy D full feasibility, energy margins, adaptive split & Review-2 regression gates
    def test_strategy_d_feasible_split_coverage_and_invariants(self):
        validate_airground_plan(self.plan_d)
        self.assertEqual(self.plan_d["plan_status"], "feasible")
        self.assertEqual(self.plan_d["closed_loop"]["closure_status"], "ready_for_review")
        m = self.plan_d["metrics"]
        self.assertEqual(m["original_task_count"], 10)
        self.assertEqual(m["accepted_task_count"], 10)
        self.assertGreater(m["execution_task_count"], m["original_task_count"])
        self.assertEqual(m["accepted_execution_task_count"], m["execution_task_count"])
        self.assertEqual(m["ground_task_completed_count"], m["ground_task_required_count"])
        self.assertEqual(_check_vehicle_uav_invariants(self.plan_d, self.scene), [])

        # Every sortie passes complete-return + hover + reserve margin and independent replay
        for s in self.plan_d["sorties"]:
            ev = s["energy_verification"]
            self.assertTrue(ev["passed"])
            self.assertTrue(ev["includes_full_return_and_hover"])
            self.assertGreaterEqual(ev["return_reserve_margin_wh"], 0.0)
            self.assertEqual(s["independent_replay"]["simulation_hard_constraint_violations"], 0)

        # Verify ROUTINE-SBLK-NE-S1 split sorties never revert to full cell & cover 100% incl. separated wings
        split_sorties = [s for s in self.plan_d["sorties"] if s.get("split_parent_task_id") == "ROUTINE-SBLK-NE-S1"]
        self.assertGreaterEqual(len(split_sorties), 2)
        exec_by_id = {t["task_id"]: t for t in self.plan_d["execution_tasks"]}
        ne_asset = next(a for a in self.scene["assets"] if a["asset_id"] == "SBLK-NE-S1")
        ne_full = Polygon(ne_asset["polygon_xy_m"], ne_asset.get("interior_rings_xy_m", [])).buffer(0)
        sub_geoms = []
        for s in split_sorties:
            st = exec_by_id[s["task_ids"][0]]
            # Each sub-part flies far less than full-block sweep (~90 km)
            self.assertLess(s["inspection_distance_m"], 45000.0)
            sub_geoms.extend(
                Polygon(p["exterior"], p.get("interiors", [])).buffer(0)
                for p in st["target_polygons_with_holes"]
            )
        union_all = unary_union(sub_geoms)
        ratio = (ne_full.area - ne_full.difference(union_all).area) / ne_full.area
        self.assertGreaterEqual(ratio, 0.999)

        # Mobile nest (D) uses less UAV energy than fixed base (B) at identical task scope
        self.assertEqual(self.plan_b["metrics"]["accepted_task_count"], m["accepted_task_count"])
        self.assertLess(m["energy_wh"], self.plan_b["metrics"]["energy_wh"])

    # 4. Partial split rejection fails parent task & hole-bearing block preserves holes
    def test_partial_split_rejection_and_hole_bearing_split(self):
        p1_id = self.plan_d["task_splits"][0]["sub_task_ids"][0]
        p_bad = copy.deepcopy(self.plan_d)
        for ev in p_bad["evidence"]:
            if ev["task_id"] == p1_id:
                ev["accepted"] = False
                ev["reasons"] = ["reviewer_rejected_evidence"]
        graded = grade_plan(self.scene, p_bad)
        self.assertNotIn("ROUTINE-SBLK-NE-S1", graded["closed_loop"]["accepted_task_ids"])
        self.assertEqual(graded["closed_loop"]["closure_status"], "needs_refly")

        hole_asset = next(a for a in self.scene["assets"] if a.get("interior_rings_xy_m"))
        hole_task = {
            "task_id": f"ROUTINE-{hole_asset['asset_id']}",
            "asset_ids": [hole_asset["asset_id"]],
            "type": "routine_coverage",
            "alarm_level": "L0",
            "priority": 50,
            "release_time_s": 0.0,
            "deadline_s": 86400.0,
            "sensor": "rgb",
            "service_s": 0.0,
        }
        subs = _split_task_for_energy(self.scene, hole_task, parts=4)
        cov = _verify_split_union_coverage(self.scene, hole_task, subs)
        self.assertGreaterEqual(cov["union_coverage_ratio"], 0.999)
        self.assertLess(cov["uncovered_area_m2"], 5.0)

    # 5. Merged-bucket failure protects independent RECHECK
    def test_merged_bucket_failure_never_abandons_recheck(self):
        s_tiny = copy.deepcopy(self.scene)
        for u in s_tiny["uavs"]:
            u["battery_wh"] = 420.0
            u["reserve_wh"] = 84.0
        s_tiny["assumptions"]["enable_task_splitting_on_energy"] = False
        plan = run_closed_loop(s_tiny, launch_mode="mobile", screened=True, strategy="S4")
        self.assertIn("RECHECK-SBLK-NE-S1", plan["closed_loop"]["accepted_task_ids"])
        unass = {u["task_id"]: u["reason"] for u in plan["unassigned_tasks"]}
        self.assertEqual(unass.get("ROUTINE-SBLK-NE-S1"), "energy_exceeds_battery_with_return_and_reserve")
        self.assertEqual(_check_vehicle_uav_invariants(plan, s_tiny), [])

    # 6. Roadblock detour (zero blocked-edge crossing) & unreachable isolation honesty
    def test_roadblock_detour_and_unreachable_honesty(self):
        rb = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            blocked_road_ids=("RD-WEST-CORR",), strategy="S4",
        )
        self.assertEqual(rb["terrain_optimization"]["blocked_edge_violations"], 0)
        self.assertEqual(rb["closed_loop"]["accepted_evidence_tasks"], 10)
        self.assertTrue(rb["metrics"]["ground_unassigned_task_ids"])
        self.assertEqual(rb["closed_loop"]["closure_status"], "needs_review")
        self.assertEqual(_check_vehicle_uav_invariants(rb, self.scene), [])

        # Isolate all road exits from depot -> honest road_blocked + ground_blocked (distinct from parking/slope)
        all_roads = tuple(r["road_id"] for r in self.scene["roads"])
        iso = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            blocked_road_ids=all_roads, strategy="S4",
        )
        self.assertEqual(iso["plan_status"], "partial")
        self.assertEqual(len(iso["sorties"]), 0)
        self.assertTrue(iso["unassigned_tasks"])
        self.assertTrue(all(u["reason"] == "road_blocked" for u in iso["unassigned_tasks"]))
        self.assertEqual(iso["metrics"]["ground_task_completed_count"], 0)
        self.assertEqual(iso["closed_loop"]["closure_status"], "needs_review")

    # 7. Slope routing reduces steep exposure without unnecessary detours, hard peak-grade gate, & distinct reasons
    def test_slope_routing_hard_grade_parking_limit_and_deadline_reason(self):
        no_slope = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            enable_slope_routing=False, strategy="S4",
        )
        self.assertEqual(no_slope["plan_status"], "feasible")
        self.assertEqual(no_slope["terrain_optimization"]["slope_routing_enabled"], False)
        self.assertEqual(no_slope["terrain_optimization"]["total_slope_penalty_s"], 0.0)
        self.assertEqual(self.plan_d["terrain_optimization"]["slope_routing_enabled"], True)
        # Slope-aware routing MUST NOT increase steep >5 deg exposure or vehicle distance vs slope-off
        self.assertLess(
            self.plan_d["terrain_optimization"]["steep_gt5_m"],
            no_slope["terrain_optimization"]["steep_gt5_m"],
        )
        self.assertLess(
            self.plan_d["terrain_optimization"]["excess_gt3_deg_m"],
            no_slope["terrain_optimization"]["excess_gt3_deg_m"],
        )
        self.assertLessEqual(
            self.plan_d["metrics"]["vehicle_distance_m"],
            no_slope["metrics"]["vehicle_distance_m"] + 1.0,
        )
        # Physical travel_s strictly separated from routing_cost_s / slope_penalty_s
        for seg in self.plan_d["vehicle_segments"]:
            self.assertAlmostEqual(
                seg["travel_s"] + seg["slope_penalty_s"], seg["routing_cost_s"], places=2
            )
            self.assertEqual(seg["max_slope_deg"], seg["peak_slope_deg"])
            self.assertGreaterEqual(seg["peak_slope_deg"], seg["p95_slope_deg"])

        # Fleet route optimization reduces makespan & vehicle distance vs greedy single-vehicle insertion
        greedy = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            enable_fleet_route_optimization=False, strategy="S4",
        )
        self.assertLess(self.plan_d["metrics"]["makespan_s"], greedy["metrics"]["makespan_s"])
        self.assertLessEqual(self.plan_d["metrics"]["vehicle_distance_m"], greedy["metrics"]["vehicle_distance_m"])

        # Hard longitudinal peak-grade gate (6.0 deg) enforces true peak <= 6.0 (never leaks short steep grade via P95)
        p_g6 = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            terrain_constraints_override={"max_traversable_slope_deg": 6.0},
            strategy="S4",
        )
        self.assertLessEqual(p_g6["terrain_optimization"]["peak_longitudinal_slope_deg"], 6.0 + 1e-6)
        self.assertEqual(p_g6["closed_loop"]["accepted_evidence_tasks"], 10)
        self.assertEqual(_check_vehicle_uav_invariants(p_g6, self.scene), [])

        # Hard longitudinal cutoff (1.0 deg) reports road_slope_exceeded (distinct from parking & roadblock)
        p_g1 = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            terrain_constraints_override={"max_traversable_slope_deg": 1.0},
            strategy="S4",
        )
        self.assertTrue(p_g1["unassigned_tasks"])
        self.assertTrue(all(u["reason"] == "road_slope_exceeded" for u in p_g1["unassigned_tasks"]))

        # Parking slope cutoff (0.0 deg) reports parking_slope_exceeded (distinct from road_blocked & road_slope_exceeded)
        p_p0 = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            terrain_constraints_override={"max_parking_slope_deg": 0.0},
            strategy="S4",
        )
        self.assertTrue(p_p0["unassigned_tasks"])
        self.assertTrue(all(u["reason"] == "parking_slope_exceeded" for u in p_p0["unassigned_tasks"]))

        # Tighten max_parking_slope_deg below steeper active stops to trigger relocation
        from pv_inspection_sim.airground.airground import _stop_slope_deg
        active_aids = {t["asset_ids"][0] for t in self.plan_d["tasks"]}
        active_slopes = [
            float(_stop_slope_deg(self.scene, s))
            for s in self.scene["stops"]
            if s["asset_id"] in active_aids
        ]
        self.assertGreater(max(active_slopes), min(active_slopes) + 0.05)
        thresh = (max(active_slopes) + min(active_slopes)) / 2.0
        p_slope = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            terrain_constraints_override={"max_parking_slope_deg": thresh},
            strategy="S4",
        )
        self.assertTrue(p_slope["terrain_optimization"]["parking_slope_relocations"])
        self.assertGreater(p_slope["metrics"]["flight_sorties"], 0)
        self.assertEqual(_check_vehicle_uav_invariants(p_slope, self.scene), [])

        # Tight deadline MUST NOT be mislabeled as energy
        center_asset = next(a for a in self.scene["assets"] if a["asset_id"] == "SBLK-CENTER")
        cl0 = center_asset["clusters"][0]
        t_ov = [{
            "task_id": "TIGHT-DEADLINE-CENTER",
            "asset_ids": ["SBLK-CENTER"],
            "type": "anomaly_recheck",
            "alarm_level": "L1",
            "priority": 100,
            "release_time_s": 0.0,
            "deadline_s": 100.0,
            "sensor": "rgb",
            "required_sensors": ["rgb"],
            "service_s": 45.0,
            "target_cluster_ids": [cl0["cluster_id"]],
            "target_cluster_polygons_xy_m": [cl0["polygon_xy_m"]],
            "target_polygon_xy_m": cl0["polygon_xy_m"],
            "target_center_xy_m": cl0["center_xy_m"],
        }]
        p_tight = plan_mission(
            self.scene, launch_mode="mobile", screened=True,
            task_overrides=t_ov, ground_overrides=[], strategy="S4",
        )
        self.assertEqual(len(p_tight["unassigned_tasks"]), 1)
        self.assertEqual(p_tight["unassigned_tasks"][0]["reason"], "deadline_missed_after_release")

    # 8. Post-disaster full sweep MUST NOT crowd out urgent L1 emergencies
    def test_post_disaster_sweep_protects_l1_emergencies(self):
        p_pd = run_closed_loop(
            self.scene, launch_mode="mobile", screened=True,
            post_disaster_sweep=True, strategy="S4",
        )
        l1_ids = [t["task_id"] for t in p_pd["tasks"] if t.get("alarm_level") == "L1"]
        self.assertEqual(len(l1_ids), 2)
        acc = set(p_pd["closed_loop"]["accepted_task_ids"])
        for tid in l1_ids:
            self.assertIn(tid, acc, f"L1 emergency {tid} was crowded out by L0 post-disaster sweep")
        self.assertEqual(_check_vehicle_uav_invariants(p_pd, self.scene), [])


if __name__ == "__main__":
    unittest.main()
