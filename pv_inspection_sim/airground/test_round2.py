"""Round 2 unit tests covering M1 ENU alignment, M2 road/alarms/bundling/cost, and M4 v1 contract."""
from __future__ import annotations

import copy
import unittest
from pathlib import Path

from pv_inspection_sim.airground import (
    build_kubuqi_airground,
    compare_event_cases,
    compare_strategies,
    cost_drivers,
    plan_mission,
    replan_closed_loop,
    run_closed_loop,
    screen_alarms,
)
from pv_inspection_sim.airground.airground import _graph, _route
from pv_inspection_sim.airground.compare import DEFAULT_UNIT_COST_TABLE
from pv_inspection_sim.airground.kubuqi_site import connected_components
from pv_inspection_sim.integration.api import PlannerAPI
from pv_inspection_sim.integration.schemas import (
    validate_airground_plan,
    validate_environment,
)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def _make_controlled_telemetry(drop_fraction, *, num_assets=2, strings_per_asset=4,
                               fault_asset="A01", fault_string="A01-S01",
                               snapshots=3, snap_flags=None, all_strings_drop=False):
    """Build deterministic multi-snapshot observable telemetry for unit testing."""
    ref = 7.5
    series = []
    for k in range(snapshots):
        observed = {}
        for a_idx in range(1, num_assets + 1):
            aid = f"A{a_idx:02d}"
            strings = {}
            for s_idx in range(1, strings_per_asset + 1):
                sid = f"{aid}-S{s_idx:02d}"
                cur = ref
                if all_strings_drop or (aid == fault_asset and sid == fault_string):
                    cur = ref * (1.0 - float(drop_fraction))
                strings[sid] = {
                    "current_a": round(cur, 4),
                    "voltage_v": 980.0,
                    "reference_current_a": ref,
                    "irradiance_w_m2": 850.0,
                    "mppt_id": f"{aid}-MPPT01",
                    "timestamp_s": (k - snapshots + 1) * 900,
                }
            observed[aid] = {"mppt_voltage_v": 980.0, "strings": strings}
        snap = {"timestamp_s": (k - snapshots + 1) * 900, "observed": observed}
        if snap_flags:
            snap.update(snap_flags)
        series.append(snap)
    return {"series": series}


class Round2KubuqiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = build_kubuqi_airground(DATA_DIR)
        cls.comparison = compare_strategies(cls.scene, strategy="S4")
        cls.plans = cls.comparison["plans"]
        cls.plan_d = cls.plans["D"]

    # --- M1 Coordinate & ENU Alignment Gates ---
    def test_m1_unified_enu_alignment_under_1mm(self):
        coord = self.scene["coordinate_system"]
        self.assertEqual(coord["type"], "local_ENU_m")
        self.assertEqual(coord["horizontal_crs"], "EPSG:32648")
        self.assertEqual(coord["y_axis"], "north")
        self.assertTrue(coord["legacy_geojson_retired"])
        self.assertEqual(coord["boundary_status"], "unverified_boundary")
        chk = coord["alignment_verification"]
        self.assertTrue(chk["gate_lt_0_001m_passed"])
        self.assertLess(chk["max_alignment_error_m"], 0.001)
        # Verify R11 is South (y in [0,300]) and R12 is North (y in [300,600])
        by_id = {a["asset_id"]: a for a in self.scene["assets"]}
        self.assertEqual(by_id["PV-CAND-R11-C14"]["center_xy_m"], [150.0, 150.0])
        self.assertEqual(by_id["PV-CAND-R12-C15"]["center_xy_m"], [450.0, 450.0])
        self.assertEqual(by_id["PV-CAND-R11-C14"]["utm_center_m"], [726090.0, 4503970.0])
        self.assertEqual(by_id["PV-CAND-R12-C15"]["utm_center_m"], [726390.0, 4504270.0])
        # Verify 36 string-clusters mapped cleanly across 6 cells
        self.assertEqual(sum(len(a["clusters"]) for a in self.scene["assets"]), 36)

    # --- M2 Road Topology, Speed Classes, Fixed Base ---
    def test_m2_road_graph_single_connected_component_and_fixed_base_n001(self):
        graph = _graph(self.scene)
        comps = connected_components(graph)
        self.assertEqual(len(comps), 1)
        self.assertEqual(self.scene["fixed_base"]["node"], "N001")
        nodes = self.scene["road_graph"]["nodes"]
        self.assertEqual(nodes["N001"], [450.0, 0.0])
        self.assertEqual(self.scene["fixed_base"]["position_m"][:2], [450.0, 0.0])

    def test_m2_main_vs_spur_speed_routing_and_road_block_detour(self):
        roads = {r["road_id"]: r for r in self.scene["roads"]}
        self.assertGreaterEqual(roads["SIM-H1"]["speed_mps"], 8.0)
        self.assertLessEqual(roads["SIM-V2"]["speed_mps"], 5.0)
        # Time-weighted route from depot [45,0] to R12-C15 [450,300] prefers fast main roads over slow spur
        graph = _graph(self.scene)
        depot_node = self.scene["depot"]["node"]
        stop_r12_c15 = next(s for s in self.scene["stops"] if s["asset_id"] == "PV-CAND-R12-C15")["node"]
        rt = _route(self.scene, graph, depot_node, stop_r12_c15, vehicle_speed_mps=9.0)
        self.assertIsNotNone(rt)
        self.assertTrue(all(c == "main" for c in rt["road_classes"]))
        # Dynamic detour under SIM-H2 road block still completes all aerial tasks
        ec = compare_event_cases(self.scene, strategy="S4")
        rb = next(r for r in ec["rows"] if r["case"] == "road_block")
        self.assertEqual(rb["unassigned_task_ids"], [])
        self.assertEqual(rb["accepted_evidence_tasks"], rb["planned_tasks"])

    # --- M2 Stage-0 Cleaning + L0-L3 4-Level Alarm Engine ---
    def test_m2_4level_alarm_classification_thresholds(self):
        # 60% drop -> L1 (major, <= 2h SLA)
        r_l1 = screen_alarms(_make_controlled_telemetry(0.60))
        self.assertEqual(len(r_l1["alarms"]), 1)
        self.assertEqual(r_l1["alarms"][0]["alarm_level"], "L1")
        self.assertLessEqual(r_l1["alarms"][0]["deadline_s"], 7200.0)
        self.assertEqual(r_l1["pending_l3_pool"], [])

        # 20% drop -> L2 (warning, 24-48h SLA)
        r_l2 = screen_alarms(_make_controlled_telemetry(0.20))
        self.assertEqual(len(r_l2["alarms"]), 1)
        self.assertEqual(r_l2["alarms"][0]["alarm_level"], "L2")
        self.assertGreaterEqual(r_l2["alarms"][0]["deadline_s"], 86400.0)
        self.assertEqual(r_l2["pending_l3_pool"], [])

        # 10% drop -> pending_l3_pool (L3, ZERO solo flights!)
        r_l3 = screen_alarms(_make_controlled_telemetry(0.10))
        self.assertEqual(r_l3["alarms"], [])
        self.assertEqual(len(r_l3["pending_l3_pool"]), 1)
        self.assertEqual(r_l3["pending_l3_pool"][0]["alarm_level"], "L3")
        self.assertTrue(r_l3["pending_l3_pool"][0]["solo_flight_prohibited"])

    def test_m2_l3_zero_solo_flight_invariant(self):
        # Scene with ONLY a 10% L3 drop and no due L0 assets must launch ZERO solo flights
        s = copy.deepcopy(self.scene)
        for a in s["assets"]:
            a["last_scan_age_days"] = 1.0
        for snap in s["telemetry"]["series"]:
            for aid, asset_obs in snap["observed"].items():
                for sid, sample in asset_obs["strings"].items():
                    ref = sample["reference_current_a"]
                    sample["voltage_v"] = asset_obs["mppt_voltage_v"]
                    sample["current_a"] = round(ref * (0.90 if sid == "PV-CAND-R11-C15-S07" else 1.0), 3)
        plan = run_closed_loop(s, launch_mode="mobile", screened=True)
        self.assertEqual(len(plan["pending_l3_pool"]), 1)
        self.assertEqual(plan["metrics"]["flight_sorties"], 0)
        self.assertEqual(len(plan["unbundled_l3_pool"]), 1)

    def test_m2_stage0_agc_cloud_and_sandstorm_suppress_false_alarms(self):
        # AGC/AVC curtailment suppresses 35% drop
        r_agc = screen_alarms(_make_controlled_telemetry(0.35, snap_flags={"agc_curtailment": True}))
        self.assertEqual(r_agc["alarms"], [])
        self.assertEqual(r_agc["pending_l3_pool"], [])
        self.assertGreater(r_agc["stage0_cleaning"]["reasons"]["agc_avc_curtailment"], 0)

        # Explicit cloud flag suppresses drop
        r_cld_flag = screen_alarms(_make_controlled_telemetry(0.30, snap_flags={"cloud_transient": True}))
        self.assertEqual(r_cld_flag["alarms"], [])
        self.assertGreater(r_cld_flag["stage0_cleaning"]["reasons"]["cloud_common_mode"], 0)

        # Statistical common-mode cloud drop across neighboring inverters suppresses false alarms
        r_cld_stat = screen_alarms(_make_controlled_telemetry(0.30, all_strings_drop=True))
        self.assertEqual(r_cld_stat["alarms"], [])
        self.assertEqual(r_cld_stat["pending_l3_pool"], [])
        self.assertGreater(r_cld_stat["stage0_cleaning"]["reasons"]["cloud_common_mode"], 0)

        # Extreme wind / sandstorm suppresses false alarms & recommends post-disaster L0 sweep
        r_storm = screen_alarms(_make_controlled_telemetry(0.40, snap_flags={"wind_speed_mps": 18.0, "sandstorm": True}))
        self.assertEqual(r_storm["alarms"], [])
        self.assertTrue(r_storm["stage0_cleaning"]["post_disaster_l0_recommended"])

    # --- M2 Spatial Bundling, Multi-UAV Staggered Launch, & Unified Cost Accounting ---
    def test_m2_spatial_bundling_reduces_sorties_and_distance(self):
        d_bundled = self.plans["D"]
        d_unbundled = self.plans["D-Unbundled"]
        self.assertGreater(d_bundled["metrics"]["multi_task_sorties"], 0)
        self.assertGreater(d_bundled["metrics"]["bundled_l3_count"], 0)
        self.assertLess(d_bundled["metrics"]["flight_sorties"], d_unbundled["metrics"]["flight_sorties"])
        self.assertLess(d_bundled["metrics"]["flight_distance_m"], d_unbundled["metrics"]["flight_distance_m"])
        # Multi-UAV staggered launch on V02 in D-Unbundled (2 concurrent UAVs on same vehicle!)
        v02_sorties = [s for s in d_unbundled["sorties"] if s["carrier_id"] == "V02"]
        self.assertGreaterEqual(len({s["uav_id"] for s in v02_sorties}), 2)
        # String-cluster targeted recheck avoids full 3,600 m blind sweep on R11-C16 and R12-C16
        r12_c16 = next(s for s in d_bundled["sorties"] if "RECHECK-PV-CAND-R12-C16" in s["task_ids"])
        self.assertLess(r12_c16["inspection_distance_m"], 2500.0)

    def test_m2_unified_cost_accounting_includes_hover_and_vehicle_breakdown(self):
        m = self.plan_d["metrics"]
        airborne_sum = round(sum(s["end_s"] - s["start_time_s"] for s in self.plan_d["sorties"]), 3)
        self.assertAlmostEqual(m["flight_time_s"], airborne_sum, places=2)
        self.assertGreater(m["hover_service_s"], 0.0)
        self.assertGreater(m["deploy_recover_time_s"], 0.0)
        self.assertGreater(m["wait_time_s"], 0.0)
        self.assertAlmostEqual(
            m["vehicle_total_time_s"],
            m["drive_time_s"] + m["deploy_recover_time_s"] + m["wait_time_s"],
            places=2,
        )
        cd = cost_drivers(self.plan_d, self.scene, unit_costs=DEFAULT_UNIT_COST_TABLE)
        self.assertEqual(cd["currency"], "CNY")
        self.assertAlmostEqual(cd["flight_hours"], m["flight_time_s"] / 3600.0, places=4)
        self.assertIn("D-Single", self.plans)
        self.assertEqual(self.plans["D-Single"]["plan_status"], "feasible")

    # --- M4 Frozen v1.0 Contract & Immutable Event Sourcing ---
    def test_m4_v1_contract_and_immutable_event_sourcing_via_api(self):
        api = PlannerAPI()
        status, schema = api.dispatch("GET", "/api/planner/schema")
        self.assertEqual(status, 200)
        self.assertEqual(schema["schema_version"], "1.0")

        validate_environment(copy.deepcopy(self.scene))
        status, stored = api.dispatch("POST", "/api/planner/environment", copy.deepcopy(self.scene))
        self.assertEqual(status, 201)

        status, plan = api.dispatch("POST", "/api/planner/plan", {
            "environment_id": stored["environment_id"],
            "strategy": "S4",
            "launch_mode": "mobile",
            "screened": True,
        })
        self.assertEqual(status, 200)
        validate_airground_plan(plan)

        # Reject first sortie while second UAV (V02-U01) is still airborne!
        first = plan["sorties"][0]
        ev_s = first["end_s"] + 1.0
        old_takeoffs = [
            e for e in plan["events"]
            if e["event"] == "takeoff" and e["timestamp_s"] <= ev_s
        ]
        self.assertEqual(len(old_takeoffs), 2)

        status, rework = api.dispatch("POST", "/api/planner/replan", {
            "environment_id": stored["environment_id"],
            "plan": plan,
            "event": {
                "type": "evidence_rejected",
                "timestamp_s": ev_s,
                "task_id": first["task_ids"][0],
            },
        })
        self.assertEqual(status, 200)
        validate_airground_plan(rework, previous_plan=plan)
        new_takeoffs = [
            e for e in rework["events"]
            if e["event"] == "takeoff" and e["timestamp_s"] <= ev_s
        ]
        self.assertEqual(len(new_takeoffs), 2)
        self.assertTrue(any(e["event"] == "sortie_interrupted" for e in rework["events"]))
        self.assertEqual(len(rework["interrupted_sorties"]), 1)
        self.assertEqual(rework["closed_loop"]["closure_status"], "ready_for_review")

    # --- Task 006 Rubric V2.0: Externalized JSON Configuration (Zero-Code Replication) ---
    def test_rubric_v2_external_json_config_drives_site_rules_and_costs(self):
        cfg_dir = Path(__file__).resolve().parents[1] / "configs"
        default_cfg = cfg_dir / "kubuqi_site_config.json"
        alt_cfg = cfg_dir / "other_plant_override_example.json"
        self.assertTrue(default_cfg.is_file())
        self.assertTrue(alt_cfg.is_file())

        alt_scene = build_kubuqi_airground(DATA_DIR, site_config_path=alt_cfg)
        self.assertEqual(alt_scene["site_config"]["site_profile_id"], "ORDOS-LOWCOST-SINGLE-VEHICLE-EXAMPLE")
        self.assertEqual(len(alt_scene["vehicles"]), 1)
        roads = {r["road_id"]: r for r in alt_scene["roads"]}
        self.assertEqual(roads["SIM-H1"]["speed_mps"], 8.0)
        self.assertEqual(roads["SIM-V2"]["speed_mps"], 4.0)

        alt_comp = compare_strategies(alt_scene, strategy="S4")
        d_row = next(r for r in alt_comp["rows"] if r["label"] == "D mobile nest screened")
        self.assertEqual(d_row["plan_status"], "feasible")
        # Alternate unit cost table (1 vehicle, 32k kit, 25k UAV) reflects cleanly in CAPEX
        self.assertEqual(d_row["capex_cny"], 91600.0)

    # --- Task 007: Real Jiergalangtu Kubuqi Station Layout (S1-S3) ---
    def test_real_station_s1_enu_alignment_connected_corridors_and_hubs(self):
        cfg_path = Path(__file__).resolve().parents[1] / "configs" / "kubuqi_real_station_config.json"
        self.assertTrue(cfg_path.is_file())
        scene = build_kubuqi_airground(DATA_DIR, site_config_path=cfg_path)
        self.assertEqual(scene.get("profile_mode"), "real_station")
        self.assertEqual(scene.get("boundary_status"), "unverified_boundary")
        # S1 gate 1: ENU alignment error < 0.001 m
        align = scene["coordinate_system"]["alignment_verification"]
        self.assertTrue(align["gate_lt_0_001m_passed"])
        self.assertLess(align["max_alignment_error_m"], 0.001)
        # S1 gate 2: single connected corridor road graph (connected_components == 1)
        self.assertEqual(scene["road_graph"]["connected_components"], 1)
        road_ids = {r["road_id"] for r in scene["roads"]}
        for req in ("CORR-NS-SPINE", "CORR-WEST-STEPPED", "CORR-EAST-STEPPED",
                    "CORR-MID-NORTH-EW", "CORR-SOUTH-EW-1", "CORR-WEST-PERIMETER",
                    "CORR-SOUTH-ENTRANCE"):
            self.assertIn(req, road_ids)
        # S1 gate 3: two real white substation clearings assigned as hubs
        fac_ids = {f["facility_id"] for f in scene.get("facilities", [])}
        self.assertEqual(fac_ids, {"HUB-SOUTH", "HUB-NORTH"})
        self.assertEqual(scene["fixed_base"]["facility_id"], "HUB-SOUTH")
        self.assertEqual(scene["secondary_hub"]["facility_id"], "HUB-NORTH")
        # Natural corridor-partitioned irregular PV blocks
        self.assertGreaterEqual(len(scene["assets"]), 10)
        for asset in scene["assets"]:
            self.assertGreaterEqual(len(asset["clusters"]), 2)
            self.assertGreater(asset["dark_pixel_coverage"], 0.90)

    def test_real_station_s3_strategies_bundling_l3_zero_solo_and_costs(self):
        cfg_path = Path(__file__).resolve().parents[1] / "configs" / "kubuqi_real_station_config.json"
        scene = build_kubuqi_airground(DATA_DIR, site_config_path=cfg_path)
        comp = compare_strategies(scene, strategy="S4")
        by_label = {r["label"]: r for r in comp["rows"]}
        row_b = by_label["B fixed base screened"]
        row_d = by_label["D mobile nest screened"]
        row_ds = by_label["D-Single mobile nest screened (1 vehicle)"]
        row_du = by_label["D mobile nest screened (unbundled baseline)"]

        for r in (row_b, row_d, row_ds, row_du):
            self.assertEqual(r["plan_status"], "feasible")
            self.assertEqual(r["accepted_evidence_tasks"], r["planned_tasks"])
        # Spatial bundling & L3 zero solo flight verified on real station
        self.assertGreater(row_d["multi_task_sorties"], 0)
        self.assertGreater(row_d["bundled_l3_count"], 0)
        self.assertEqual(row_d["unbundled_l3_pool_count"], 0)
        self.assertLess(row_d["flight_sorties"], row_du["flight_sorties"])
        self.assertGreater(row_d["accepted_evidence_tasks"], row_du["accepted_evidence_tasks"])
        # Mobile nest D cuts flight distance, CAPEX, and annual cost vs Fixed Base B
        self.assertLess(row_d["flight_distance_m"], row_b["flight_distance_m"])
        self.assertLess(row_d["capex_cny"], row_b["capex_cny"])
        self.assertLess(row_d["annual_total_cny"], row_b["annual_total_cny"])
        self.assertLess(row_ds["capex_cny"], row_d["capex_cny"])

        plan_d = comp["plans"]["D"]
        validate_airground_plan(plan_d)
        # Verify L3 tasks never fly solo
        for sortie in plan_d["sorties"]:
            if not sortie.get("executed"):
                continue
            task_types = [
                next(t["type"] for t in plan_d["tasks"] if t["task_id"] == tid)
                for tid in sortie["task_ids"]
            ]
            if "l3_rideshare" in task_types:
                self.assertGreater(len(task_types), 1)

    def test_real_station_s3_corridor_roadblock_and_immutable_rework(self):
        cfg_path = Path(__file__).resolve().parents[1] / "configs" / "kubuqi_real_station_config.json"
        scene = build_kubuqi_airground(DATA_DIR, site_config_path=cfg_path)
        plan_d = run_closed_loop(scene, launch_mode="mobile", screened=True, strategy="S4")
        validate_airground_plan(plan_d)

        # Corridor roadblock detour
        rb = run_closed_loop(
            scene, launch_mode="mobile", screened=True,
            blocked_road_ids=("CORR-NS-SPINE",), strategy="S4",
        )
        validate_airground_plan(rb)
        self.assertEqual(rb["closed_loop"]["accepted_evidence_tasks"], rb["closed_loop"]["planned_tasks"])

        # Evidence-rejected immutable rework
        first = plan_d["sorties"][0]
        ev_s = first["end_s"] + 1.0
        old_to = sum(1 for e in plan_d["events"] if e["event"] == "takeoff" and e["timestamp_s"] <= ev_s)
        rework = replan_closed_loop(scene, plan_d, {
            "type": "evidence_rejected", "timestamp_s": ev_s, "task_id": first["task_ids"][0]
        })
        validate_airground_plan(rework, previous_plan=plan_d)
        new_to = sum(1 for e in rework["events"] if e["event"] == "takeoff" and e["timestamp_s"] <= ev_s)
        self.assertEqual(old_to, new_to)
        self.assertEqual(rework["closed_loop"]["closure_status"], "ready_for_review")


if __name__ == "__main__":
    unittest.main()
