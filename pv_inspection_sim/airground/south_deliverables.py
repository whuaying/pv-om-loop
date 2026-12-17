"""Generate PV008 Kubuqi South strategy comparison, stress-test matrix, and clean deliverables package."""
from __future__ import annotations

import copy
import json
import shutil
import sys
from pathlib import Path

from . import (
    build_kubuqi_airground,
    compare_strategies,
    plan_mission,
    run_closed_loop,
)
from .airground import _elevation, _stop_slope_deg
from .closure import grade_plan
from .compare import evaluate_capex_opex


def _polyline_max_slope_deg(scenario: dict, segments: list[dict]) -> float:
    import math
    peak = 0.0
    for seg in segments:
        pts = seg.get("polyline_xy_m") or []
        for a, b in zip(pts, pts[1:]):
            d = math.hypot(float(b[0]) - float(a[0]), float(b[1]) - float(a[1]))
            if d < 1.0:
                continue
            steps = max(1, int(math.ceil(d / 30.0)))
            for k in range(steps):
                t0 = k / steps
                t1 = (k + 1) / steps
                x0 = a[0] + t0 * (b[0] - a[0])
                y0 = a[1] + t0 * (b[1] - a[1])
                x1 = a[0] + t1 * (b[0] - a[0])
                y1 = a[1] + t1 * (b[1] - a[1])
                ds = math.hypot(x1 - x0, y1 - y0)
                if ds > 1e-3:
                    dz = abs(_elevation(scenario, x1, y1) - _elevation(scenario, x0, y0))
                    peak = max(peak, math.degrees(math.atan2(dz, ds)))
    return round(peak, 3)


def _summarize_plan(label: str, plan: dict, scenario: dict) -> dict:
    m = plan["metrics"]
    cl = plan.get("closed_loop") or {}
    topt = plan.get("terrain_optimization") or {}
    unit_costs = (scenario.get("site_config") or {}).get("unit_costs")
    econ = evaluate_capex_opex(plan, scenario, unit_costs=unit_costs)
    margins = [
        float((s.get("energy_verification") or {}).get("return_reserve_margin_wh", 0.0))
        for s in plan.get("sorties", [])
        if s.get("executed")
    ]
    return {
        "label": label,
        "launch_mode": plan["launch_mode"],
        "screened": plan["screened"],
        "use_vtol": plan["use_vtol"],
        "slope_routing_enabled": topt.get("slope_routing_enabled"),
        "fleet_route_optimization_enabled": topt.get("fleet_route_optimization_enabled"),
        "plan_status": plan["plan_status"],
        "closure_status": cl.get("closure_status"),
        "original_tasks": m.get("original_task_count", m["planned_task_count"]),
        "accepted_original_tasks": m.get("accepted_task_count", m.get("accepted_evidence_task_count", 0)),
        "execution_tasks": m.get("execution_task_count", m["planned_task_count"]),
        "accepted_execution_tasks": m.get("accepted_execution_task_count", m.get("accepted_evidence_task_count", 0)),
        "split_parent_tasks": m.get("split_parent_task_count", 0),
        "split_subtasks": m.get("split_subtask_count", 0),
        "deferred_tasks": m.get("deferred_task_count", 0),
        "unassigned_tasks": list(plan.get("unassigned_tasks", [])),
        "flight_sorties": m["flight_sorties"],
        "multi_task_sorties": m.get("multi_task_sorties", 0),
        "bundled_l3_count": m.get("bundled_l3_count", 0),
        "flight_distance_m": m["flight_distance_m"],
        "inspection_distance_m": m["inspection_distance_m"],
        "flight_time_s": m["flight_time_s"],
        "hover_service_s": m.get("hover_service_s", 0.0),
        "energy_wh": m["energy_wh"],
        "min_return_reserve_margin_wh": round(min(margins), 3) if margins else None,
        "vehicle_distance_m": m["vehicle_distance_m"],
        "drive_time_s": m.get("drive_time_s", m["vehicle_time_s"]),
        "total_slope_penalty_s": topt.get("total_slope_penalty_s", 0.0),
        "peak_longitudinal_slope_deg": topt.get("peak_longitudinal_slope_deg", 0.0),
        "p95_longitudinal_slope_deg": topt.get("p95_longitudinal_slope_deg", 0.0),
        "mean_longitudinal_slope_deg": topt.get("mean_longitudinal_slope_deg", 0.0),
        "steep_gt3_m": topt.get("steep_gt3_m", 0.0),
        "steep_gt5_m": topt.get("steep_gt5_m", 0.0),
        "excess_gt3_deg_m": topt.get("excess_gt3_deg_m", 0.0),
        "max_parking_slope_used_deg": topt.get("max_parking_slope_used_deg", 0.0),
        "deploy_recover_time_s": m.get("deploy_recover_time_s", 0.0),
        "wait_time_s": m.get("wait_time_s", 0.0),
        "vehicle_total_time_s": m.get("vehicle_total_time_s", m["vehicle_time_s"]),
        "vehicle_stops": m["vehicle_stops"],
        "ground_tasks_completed": m["ground_task_completed_count"],
        "ground_tasks_required": m.get("ground_task_required_count", m["ground_task_count"]),
        "ground_unassigned_task_ids": list(m.get("ground_unassigned_task_ids", [])),
        "makespan_s": m["makespan_s"],
        "blocked_edge_violations": topt.get("blocked_edge_violations", 0),
        "parking_slope_relocations": topt.get("parking_slope_relocations", []),
        "energy_relocations": topt.get("energy_relocations", []),
        "capex_cny": econ["total_capex_cny"],
        "per_mission_opex_cny": econ["per_mission_opex_cny"],
        "annual_total_cny": econ["estimated_annual_total_cny"],
    }


def generate_south_comparison_and_stress_tests(
    data_dir: Path,
    site_config_path: Path,
) -> dict:
    """Compute same-task-scope strategy comparison and explicit PV008 stress tests."""
    scenario = build_kubuqi_airground(str(data_dir), site_config_path=str(site_config_path))
    comp = compare_strategies(scenario, strategy="S4")
    plans = comp["plans"]

    # Additional ablations at identical task scope:
    # 1) Strategy D without soft steep-grade penalty; 2) Strategy D with legacy greedy single-vehicle insertion
    plan_d_noslope = run_closed_loop(
        scenario, launch_mode="mobile", screened=True, strategy="S4", enable_slope_routing=False
    )
    plan_d_greedy = run_closed_loop(
        scenario, launch_mode="mobile", screened=True, strategy="S4", enable_fleet_route_optimization=False
    )

    strategy_rows = {
        "A_fixed_full": _summarize_plan("A fixed base full scan", plans["A"], scenario),
        "B_fixed_screened": _summarize_plan("B fixed base screened (same task scope as D)", plans["B"], scenario),
        "C_mobile_full": _summarize_plan("C mobile nest full scan", plans["C"], scenario),
        "D_mobile_screened_slope": _summarize_plan("D mobile nest screened + 30 m slope routing + fleet opt", plans["D"], scenario),
        "D_mobile_screened_no_slope": _summarize_plan("D mobile nest screened (slope penalty off, fleet opt on)", plan_d_noslope, scenario),
        "D_mobile_screened_greedy": _summarize_plan("D mobile nest screened (30 m slope on, legacy greedy insertion)", plan_d_greedy, scenario),
        "D_single_vehicle": _summarize_plan("D-Single mobile nest screened (1 vehicle)", plans["D-Single"], scenario),
        "D_unbundled": _summarize_plan("D-Unbundled mobile nest screened (no merge/L3)", plans["D-Unbundled"], scenario),
        "D_vtol": _summarize_plan("D-VTOL screened + VTOL coarse", plans["D-VTOL"], scenario),
    }

    # Same-task-scope deltas (strictly comparing equal 10/10 original task scope!)
    b_row = strategy_rows["B_fixed_screened"]
    d_row = strategy_rows["D_mobile_screened_slope"]
    d_ns = strategy_rows["D_mobile_screened_no_slope"]
    d_gr = strategy_rows["D_mobile_screened_greedy"]
    same_scope_deltas = {
        "mobile_D_vs_fixed_B_same_10_tasks": {
            "scope_identical": (
                b_row["original_tasks"] == d_row["original_tasks"]
                and b_row["accepted_original_tasks"] == d_row["accepted_original_tasks"]
                and b_row["ground_tasks_completed"] == d_row["ground_tasks_completed"]
            ),
            "uav_energy_delta_wh": round(d_row["energy_wh"] - b_row["energy_wh"], 3),
            "uav_energy_saving_pct": round(100.0 * (b_row["energy_wh"] - d_row["energy_wh"]) / max(1e-6, b_row["energy_wh"]), 2),
            "flight_distance_delta_m": round(d_row["flight_distance_m"] - b_row["flight_distance_m"], 3),
            "flight_distance_saving_pct": round(100.0 * (b_row["flight_distance_m"] - d_row["flight_distance_m"]) / max(1e-6, b_row["flight_distance_m"]), 2),
            "vehicle_distance_delta_m": round(d_row["vehicle_distance_m"] - b_row["vehicle_distance_m"], 3),
            "vehicle_distance_saving_pct": round(100.0 * (b_row["vehicle_distance_m"] - d_row["vehicle_distance_m"]) / max(1e-6, b_row["vehicle_distance_m"]), 2),
            "makespan_delta_s": round(d_row["makespan_s"] - b_row["makespan_s"], 3),
            "capex_delta_cny": round(d_row["capex_cny"] - b_row["capex_cny"], 2),
            "annual_total_delta_cny": round(d_row["annual_total_cny"] - b_row["annual_total_cny"], 2),
        },
        "slope_routing_vs_no_slope_same_10_tasks": {
            "scope_identical": d_row["accepted_original_tasks"] == d_ns["accepted_original_tasks"],
            "vehicle_distance_delta_m": round(d_row["vehicle_distance_m"] - d_ns["vehicle_distance_m"], 3),
            "drive_time_delta_s": round(d_row["drive_time_s"] - d_ns["drive_time_s"], 3),
            "makespan_delta_s": round(d_row["makespan_s"] - d_ns["makespan_s"], 3),
            "makespan_change_pct": round(100.0 * (d_row["makespan_s"] - d_ns["makespan_s"]) / max(1e-6, d_ns["makespan_s"]), 2),
            "steep_gt3_delta_m": round(d_row["steep_gt3_m"] - d_ns["steep_gt3_m"], 2),
            "steep_gt5_delta_m": round(d_row["steep_gt5_m"] - d_ns["steep_gt5_m"], 2),
            "steep_gt5_reduction_pct": round(100.0 * (d_ns["steep_gt5_m"] - d_row["steep_gt5_m"]) / max(1e-6, d_ns["steep_gt5_m"]), 2),
            "excess_gt3_delta_deg_m": round(d_row["excess_gt3_deg_m"] - d_ns["excess_gt3_deg_m"], 2),
            "d_peak_longitudinal_slope_deg": d_row["peak_longitudinal_slope_deg"],
            "noslope_peak_longitudinal_slope_deg": d_ns["peak_longitudinal_slope_deg"],
        },
        "fleet_opt_vs_greedy_same_10_tasks": {
            "scope_identical": d_row["accepted_original_tasks"] == d_gr["accepted_original_tasks"],
            "vehicle_distance_delta_m": round(d_row["vehicle_distance_m"] - d_gr["vehicle_distance_m"], 3),
            "makespan_delta_s": round(d_row["makespan_s"] - d_gr["makespan_s"], 3),
            "makespan_saving_pct": round(100.0 * (d_gr["makespan_s"] - d_row["makespan_s"]) / max(1e-6, d_gr["makespan_s"]), 2),
            "drive_time_delta_s": round(d_row["drive_time_s"] - d_gr["drive_time_s"], 3),
        },
    }

    # Stress Test 1: Roadblock RD-WEST-CORR detour (zero blocked-edge violations)
    rb_plan = run_closed_loop(
        scenario, launch_mode="mobile", screened=True,
        blocked_road_ids=("RD-WEST-CORR",), strategy="S4",
    )

    # Stress Test 2: Full road isolation (honest road_unreachable + ground_unreachable)
    all_roads = tuple(r["road_id"] for r in scenario["roads"])
    iso_plan = run_closed_loop(
        scenario, launch_mode="mobile", screened=True,
        blocked_road_ids=all_roads, strategy="S4",
    )

    # Stress Test 3: Parking slope limit tightened -> triggers relocation to flatter stop
    active_aids = {t["asset_ids"][0] for t in plans["D"]["tasks"]}
    active_slopes = sorted(
        float(_stop_slope_deg(scenario, s))
        for s in scenario["stops"]
        if s["asset_id"] in active_aids
    )
    slope_thresh = round((active_slopes[0] + active_slopes[-1]) / 2.0, 3) if len(active_slopes) >= 2 else 1.0
    slope_limit_plan = run_closed_loop(
        scenario, launch_mode="mobile", screened=True,
        terrain_constraints_override={"max_parking_slope_deg": slope_thresh},
        strategy="S4",
    )

    # Stress Test 4: Tight battery + splitting disabled -> RECHECK protected, oversized ROUTINE honestly unassigned
    s_tiny = copy.deepcopy(scenario)
    for u in s_tiny["uavs"]:
        u["battery_wh"] = 420.0
        u["reserve_wh"] = 84.0
    s_tiny["assumptions"]["enable_task_splitting_on_energy"] = False
    tiny_plan = run_closed_loop(s_tiny, launch_mode="mobile", screened=True, strategy="S4")

    # Stress Test 5: Tight deadline -> accurate non-energy failure reason
    center_asset = next(a for a in scenario["assets"] if a["asset_id"] == "SBLK-CENTER")
    cl0 = center_asset["clusters"][0]
    tight_dl_plan = plan_mission(
        scenario, launch_mode="mobile", screened=True, strategy="S4",
        task_overrides=[{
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
        }],
        ground_overrides=[],
    )

    # Stress Test 6: Partial split rejection -> parent task fails closure
    p1_id = plans["D"]["task_splits"][0]["sub_task_ids"][0]
    p_bad = copy.deepcopy(plans["D"])
    for ev in p_bad["evidence"]:
        if ev["task_id"] == p1_id:
            ev["accepted"] = False
            ev["reasons"] = ["reviewer_rejected_evidence"]
    p_bad_graded = grade_plan(scenario, p_bad)

    # Stress Test 7: Hard longitudinal peak-grade gate (6.0 deg detours; 1.0 deg cuts off with road_slope_exceeded)
    hard_grade_6_plan = run_closed_loop(
        scenario, launch_mode="mobile", screened=True, strategy="S4",
        terrain_constraints_override={"max_traversable_slope_deg": 6.0},
    )
    hard_grade_1_plan = run_closed_loop(
        scenario, launch_mode="mobile", screened=True, strategy="S4",
        terrain_constraints_override={"max_traversable_slope_deg": 1.0},
    )

    # Stress Test 8: Parking slope cutoff (0.0 deg -> parking_slope_exceeded distinct from road_blocked)
    park_cutoff_plan = run_closed_loop(
        scenario, launch_mode="mobile", screened=True, strategy="S4",
        terrain_constraints_override={"max_parking_slope_deg": 0.0},
    )

    # Stress Test 9: Post-disaster full sweep (13 blocks L0 + L1/L2) -> L1 emergencies MUST NOT be crowded out
    post_disaster_plan = run_closed_loop(
        scenario, launch_mode="mobile", screened=True, strategy="S4",
        post_disaster_sweep=True,
    )
    pd_l1_ids = [t["task_id"] for t in post_disaster_plan["tasks"] if t.get("alarm_level") == "L1"]
    pd_acc = set(post_disaster_plan["closed_loop"]["accepted_task_ids"])

    return {
        "schema_version": "1.0",
        "scenario_id": scenario["scenario_id"],
        "boundary_status": scenario.get("boundary_status", "unverified_boundary"),
        "site_config": str(site_config_path.name),
        "terrain_provenance": scenario["terrain_provenance"],
        "slope_metric_definitions": plans["D"].get("terrain_optimization", {}).get("slope_metric_definitions", {}),
        "configurable_thresholds_and_sources": {
            "terrain_constraints": scenario.get("terrain_constraints", {}),
            "screening": (scenario.get("site_config") or {}).get("screening", {}),
            "dispatch": (scenario.get("site_config") or {}).get("dispatch", {}),
            "unit_costs": comp["unit_cost_table"],
            "source_declaration": "All thresholds and unit costs are configurable simulation assumptions externalized in kubuqi_south_config.json (not field-measured road load limits or vendor quotes).",
        },
        "strategies": strategy_rows,
        "same_task_scope_comparisons": same_scope_deltas,
        "task_splits_in_D": plans["D"].get("task_splits", []),
        "stress_tests": {
            "roadblock_RD_WEST_CORR": _summarize_plan("Roadblock RD-WEST-CORR detour", rb_plan, scenario),
            "all_roads_blocked_unreachable": _summarize_plan("All roads blocked (road_blocked)", iso_plan, scenario),
            "hard_longitudinal_grade_6deg": _summarize_plan("Hard peak longitudinal grade <= 6.0 deg", hard_grade_6_plan, scenario),
            "hard_longitudinal_grade_cutoff_1deg": _summarize_plan("Hard peak longitudinal grade <= 1.0 deg (road_slope_exceeded)", hard_grade_1_plan, scenario),
            "parking_slope_limit_relocation": {
                "threshold_deg": slope_thresh,
                **_summarize_plan(f"Parking slope limit <= {slope_thresh} deg", slope_limit_plan, scenario),
            },
            "parking_slope_cutoff_0deg": _summarize_plan("Parking slope limit <= 0.0 deg (parking_slope_exceeded)", park_cutoff_plan, scenario),
            "tight_battery_no_split_protects_recheck": {
                "recheck_ne_s1_accepted": "RECHECK-SBLK-NE-S1" in tiny_plan["closed_loop"]["accepted_task_ids"],
                **_summarize_plan("Tight battery (420 Wh, no split)", tiny_plan, s_tiny),
            },
            "tight_deadline_non_energy_reason": {
                "unassigned_tasks": tight_dl_plan["unassigned_tasks"],
            },
            "partial_split_rejection": {
                "rejected_subtask_id": p1_id,
                "parent_routine_accepted": "ROUTINE-SBLK-NE-S1" in p_bad_graded["closed_loop"]["accepted_task_ids"],
                "closure_status": p_bad_graded["closed_loop"]["closure_status"],
            },
            "post_disaster_sweep_l1_protected": {
                "l1_task_ids": pd_l1_ids,
                "l1_accepted_task_ids": [tid for tid in pd_l1_ids if tid in pd_acc],
                "all_l1_accepted": all(tid in pd_acc for tid in pd_l1_ids),
                **_summarize_plan("Post-disaster full sweep (L1 priority protected)", post_disaster_plan, scenario),
            },
        },
        "notes": [
            "Aerial tasks and ground tasks (under-panel cable & combiner box) are accounted separately in every row.",
            "Original parent tasks and adaptive energy split execution sub-tasks are reported separately; parent tasks pass ONLY when all sub-parts pass.",
            "Every executed sortie passes complete-return + hover + reserve battery verification and independent core.simulate() replay.",
            "Copernicus DEM GLO-30 reflects 2010-2018 pre-construction elevation; slope routing metrics are simulation-only.",
        ],
    }


def package_kubuqi_south_deliverables(
    repo_root: Path,
    scene_output_dir: Path,
    deliverables_dir: Path,
) -> Path:
    """Copy clean deliverables into deliverables/008_kubuqi_south/ (leaving large .blend/.glb in outputs/)."""
    deliverables_dir.mkdir(parents=True, exist_ok=True)
    data_dir = repo_root / "pv_inspection_sim" / "data"
    cfg_path = repo_root / "pv_inspection_sim" / "configs" / "kubuqi_south_config.json"

    report = generate_south_comparison_and_stress_tests(data_dir, cfg_path)
    comp_out = deliverables_dir / "kubuqi_south_strategy_comparison.json"
    comp_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    shutil.copy2(cfg_path, deliverables_dir / "kubuqi_south_config.json")
    for name in (
        "inspection_console.html",
        "scene_manifest.json",
        "kubuqi_south_road_topology.png",
        "kubuqi_south_render_top.png",
        "kubuqi_south_render_oblique.png",
        "kubuqi_south_render_closeup.png",
    ):
        src = scene_output_dir / name
        if not src.is_file():
            raise FileNotFoundError(f"Expected scene artifact missing: {src}")
        shutil.copy2(src, deliverables_dir / name)

    return comp_out


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    scene_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "outputs" / "kubuqi_south_scene"
    deliv_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else root / "deliverables" / "008_kubuqi_south"
    out_json = package_kubuqi_south_deliverables(root, scene_dir, deliv_dir)
    print(f"Kubuqi South deliverables packaged into {deliv_dir} (comparison -> {out_json.name})")
