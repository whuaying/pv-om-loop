"""A/B/C/D/D-Single/D-Unbundled comparison, unified cost drivers, and CAPEX/OPEX model."""
from __future__ import annotations

from pv_inspection_sim.core import _area

from .closure import run_closed_loop as _run_closed_loop


# Configurable illustrative CNY unit-cost table (explicitly NOT vendor quotes).
DEFAULT_UNIT_COST_TABLE = {
    "currency": "CNY",
    "note": "Configurable illustrative engineering unit-cost table; not enterprise-validated vendor quotes.",
    "fixed_base_capex_cny": 180000.0,         # Fixed automated dock + civil/power/network per base
    "mobile_nest_kit_capex_cny": 35000.0,     # Pickup-bed mobile nest + dual-channel fast charger (reuses existing pickup)
    "ground_vehicle_capex_cny": 0.0,          # Existing O&M pickup reused (0 incremental vehicle purchase)
    "uav_multirotor_capex_cny": 28000.0,      # Light dual-sensor (RGB+Thermal) multirotor
    "uav_vtol_capex_cny": 120000.0,           # Long-endurance VTOL airframe
    "battery_pack_capex_cny": 2400.0,         # Per flight battery pack
    "battery_life_cycles": 400.0,             # Rated charge/discharge cycles per pack
    "depreciation_years": 5.0,                # Hardware depreciation horizon
    "annual_missions": 120.0,                 # Representative annual dispatch cycles for annualized OPEX
    "annual_maintenance_rate": 0.06,          # 6% of CAPEX/year preventive maintenance
    "energy_cny_per_kwh": 0.65,               # Industrial electricity tariff
    "vehicle_opex_cny_per_km": 1.80,          # Pickup fuel/EV energy + tire/wear per km
    "crew_labor_cny_per_hour": 120.0,         # O&M operator labor rate per vehicle-crew hour
    "fixed_monitor_labor_cny_per_hour": 80.0, # Remote dispatch console monitoring rate
}


def _row(label, plan):
    m = plan["metrics"]
    return {
        "label": label,
        "launch_mode": plan["launch_mode"],
        "screened": plan["screened"],
        "use_vtol": plan["use_vtol"],
        "plan_status": plan["plan_status"],
        "planned_tasks": m["planned_task_count"],
        "assigned_tasks": m["assigned_task_count"],
        "executed_tasks": m["executed_task_count"],
        "accepted_evidence_tasks": m.get("accepted_evidence_task_count", 0),
        "rejected_evidence_tasks": m.get("rejected_evidence_task_count", 0),
        "deferred_tasks": m["deferred_task_count"],
        "flight_sorties": m["flight_sorties"],
        "multi_task_sorties": m.get("multi_task_sorties", 0),
        "bundled_l3_count": m.get("bundled_l3_count", 0),
        "unbundled_l3_pool_count": m.get("unbundled_l3_pool_count", 0),
        "flight_distance_m": m["flight_distance_m"],
        "inspection_distance_m": m["inspection_distance_m"],
        "flight_time_s": m["flight_time_s"],
        "hover_service_s": m.get("hover_service_s", 0.0),
        "energy_wh": m["energy_wh"],
        "vehicle_distance_m": m["vehicle_distance_m"],
        "vehicle_time_s": m["vehicle_time_s"],
        "drive_time_s": m.get("drive_time_s", m["vehicle_time_s"]),
        "deploy_recover_time_s": m.get("deploy_recover_time_s", 0.0),
        "wait_time_s": m.get("wait_time_s", 0.0),
        "vehicle_total_time_s": m.get("vehicle_total_time_s", m["vehicle_time_s"]),
        "vehicle_stops": m["vehicle_stops"],
        "battery_swaps": m.get("battery_swaps", 0),
        "battery_turnaround_wait_s": m.get("battery_turnaround_wait_s", 0.0),
        "ground_task_completed_count": m["ground_task_completed_count"],
        "ground_task_count": m["ground_task_count"],
        "ground_unassigned_task_ids": m["ground_unassigned_task_ids"],
        "screened_alarm_count": m["screened_alarm_count"],
        "screened_affected_assets": m["screened_affected_assets"],
        "total_assets": m["total_assets"],
        "makespan_s": m["makespan_s"],
        "unassigned_task_ids": m["unassigned_task_ids"],
        "evidence_rejected_task_ids": m["evidence_rejected_task_ids"],
    }


def _delta(left, right):
    keys = (
        "flight_sorties", "multi_task_sorties", "flight_distance_m", "flight_time_s",
        "hover_service_s", "energy_wh", "vehicle_distance_m", "drive_time_s",
        "deploy_recover_time_s", "wait_time_s", "vehicle_total_time_s",
        "vehicle_time_s", "makespan_s", "planned_tasks", "executed_tasks",
        "accepted_evidence_tasks", "rejected_evidence_tasks",
        "deferred_tasks", "ground_task_completed_count",
    )
    return {key: round(float(left.get(key, 0.0)) - float(right.get(key, 0.0)), 3) for key in keys}


def evaluate_alarm_detection(scenario, screening):
    """Proxy detection check against synthetic truth, evaluation only."""
    truth = scenario["telemetry"]["truth_only"]["faults"]
    truth_by_asset = {}
    l3_truth_assets = set()
    for fault in truth:
        if fault.get("expected_level") == "L3":
            l3_truth_assets.add(fault["asset_id"])
            continue
        truth_by_asset.setdefault(fault["asset_id"], set()).add(fault["type"])
    alarm_assets = {a["asset_id"] for a in screening["alarms"]}
    l3_detected_assets = {a["asset_id"] for a in screening.get("pending_l3_pool", [])}
    assets = {a["asset_id"] for a in scenario["assets"]}
    return {
        "data_source": "synthetic_truth_for_evaluation_only",
        "truth_fault_assets": sorted(truth_by_asset),
        "screened_assets": sorted(alarm_assets),
        "true_positive_assets": sorted(alarm_assets & set(truth_by_asset)),
        "false_positive_assets": sorted(alarm_assets - set(truth_by_asset)),
        "missed_fault_assets": sorted(set(truth_by_asset) - alarm_assets),
        "true_negative_assets": sorted(assets - set(truth_by_asset) - alarm_assets - l3_truth_assets),
        "l3_truth_assets": sorted(l3_truth_assets),
        "l3_pool_detected_assets": sorted(l3_detected_assets),
        "note": "Asset-level simulated screening check only; not field detection rate.",
    }


def evaluate_capex_opex(plan, scenario, *, unit_costs=None):
    """Evaluate configurable CAPEX/OPEX economics from unified physical drivers."""
    table = dict(DEFAULT_UNIT_COST_TABLE)
    if unit_costs:
        table.update(unit_costs)
    m = plan["metrics"]
    is_mobile = plan.get("launch_mode") == "mobile"
    active_vehicles = sorted({v["vehicle_id"] for v in plan.get("vehicle_segments", [])})
    unavailable_v = set(plan.get("planning_assumptions", {}).get("unavailable_vehicles", ()))
    avail_vehicles = [
        v for v in scenario.get("vehicles", [])
        if v.get("available") and v["vehicle_id"] not in unavailable_v
    ]
    vehicle_count = len(avail_vehicles) if is_mobile else max(1, len(active_vehicles))
    if is_mobile:
        deployed_mr = sum(
            1 for u in scenario.get("uavs", [])
            if not u.get("fixed_launch") and u.get("platform") == "multirotor"
            and u.get("carrier_id") in {v["vehicle_id"] for v in avail_vehicles}
        )
        deployed_vtol = sum(
            1 for u in scenario.get("uavs", [])
            if plan.get("use_vtol") and u.get("platform") == "vtol"
        )
        base_capex = vehicle_count * float(table["mobile_nest_kit_capex_cny"])
    else:
        deployed_mr = sum(
            1 for u in scenario.get("uavs", [])
            if u.get("fixed_launch") and u.get("platform") == "multirotor"
        )
        deployed_vtol = 0
        base_capex = float(table["fixed_base_capex_cny"])

    uav_capex = (
        deployed_mr * float(table["uav_multirotor_capex_cny"])
        + deployed_vtol * float(table["uav_vtol_capex_cny"])
        + (deployed_mr + deployed_vtol) * 2.0 * float(table["battery_pack_capex_cny"])
    )
    total_capex = base_capex + uav_capex + vehicle_count * float(table["ground_vehicle_capex_cny"])
    dep_years = max(1.0, float(table["depreciation_years"]))
    annual_capex = total_capex / dep_years
    annual_maint = total_capex * float(table["annual_maintenance_rate"])

    # Per-mission OPEX using FULL unified times (including hover, deploy/recover, wait!)
    sorties = int(m.get("flight_sorties", 0))
    energy_kwh = float(m.get("energy_wh", 0.0)) / 1000.0
    veh_km = float(m.get("vehicle_distance_m", 0.0)) / 1000.0
    veh_total_h = float(m.get("vehicle_total_time_s", m.get("vehicle_time_s", 0.0))) / 3600.0
    makespan_h = float(m.get("makespan_s", 0.0)) / 3600.0

    battery_opex = sorties * (float(table["battery_pack_capex_cny"]) / max(1.0, float(table["battery_life_cycles"])))
    energy_opex = energy_kwh * float(table["energy_cny_per_kwh"])
    vehicle_opex = veh_km * float(table["vehicle_opex_cny_per_km"])
    labor_opex = (
        veh_total_h * float(table["crew_labor_cny_per_hour"])
        + (0.0 if is_mobile else makespan_h * float(table["fixed_monitor_labor_cny_per_hour"]))
    )
    mission_opex = battery_opex + energy_opex + vehicle_opex + labor_opex
    annual_missions = float(table["annual_missions"])
    annual_total = annual_capex + annual_maint + annual_missions * mission_opex

    return {
        "currency": table["currency"],
        "hardware_counts": {
            "fixed_bases": 0 if is_mobile else 1,
            "mobile_nest_vehicles": vehicle_count if is_mobile else 0,
            "ground_crew_vehicles": 0 if is_mobile else 1,
            "multirotors": deployed_mr,
            "vtols": deployed_vtol,
        },
        "total_capex_cny": round(total_capex, 2),
        "annualized_capex_cny": round(annual_capex, 2),
        "annual_maintenance_cny": round(annual_maint, 2),
        "per_mission_opex_cny": round(mission_opex, 2),
        "per_mission_breakdown_cny": {
            "battery_wear": round(battery_opex, 2),
            "electricity": round(energy_opex, 2),
            "vehicle_fuel_wear": round(vehicle_opex, 2),
            "crew_and_monitor_labor": round(labor_opex, 2),
        },
        "estimated_annual_total_cny": round(annual_total, 2),
        "annual_missions_assumed": annual_missions,
        "unit_cost_table_note": table["note"],
    }


def compare_strategies(scenario, *, strategy="S4", blocked_road_ids=(),
                       unavailable_uavs=(), unavailable_vehicles=(), max_scan_age_days=5.0,
                       unit_costs=None):
    """Run A / B / C / D / D-VTOL / D-Single / D-Unbundled under identical constraints."""
    common = dict(
        strategy=strategy,
        blocked_road_ids=blocked_road_ids,
        unavailable_uavs=unavailable_uavs,
        unavailable_vehicles=unavailable_vehicles,
        max_scan_age_days=max_scan_age_days,
    )
    plans = {}
    rows = []

    configs = [
        ("A", "A fixed base full scan", {"launch_mode": "fixed", "screened": False, "use_vtol": False}),
        ("B", "B fixed base screened", {"launch_mode": "fixed", "screened": True, "use_vtol": False}),
        ("C", "C mobile nest full scan", {"launch_mode": "mobile", "screened": False, "use_vtol": False}),
        ("D", "D mobile nest screened", {"launch_mode": "mobile", "screened": True, "use_vtol": False}),
        ("D-VTOL", "D screened + VTOL coarse", {"launch_mode": "mobile", "screened": True, "use_vtol": True}),
    ]
    # Add D-Single (1 mobile nest vehicle) whenever >= 2 vehicles exist and none already excluded
    avail_v_ids = [
        v["vehicle_id"] for v in scenario.get("vehicles", [])
        if v.get("available") and v["vehicle_id"] not in set(unavailable_vehicles)
    ]
    if len(avail_v_ids) >= 2:
        configs.append((
            "D-Single",
            "D-Single mobile nest screened (1 vehicle)",
            {
                "launch_mode": "mobile",
                "screened": True,
                "use_vtol": False,
                "unavailable_vehicles": tuple(sorted(set(unavailable_vehicles) | {avail_v_ids[0]})),
            },
        ))
    # Add D-Unbundled baseline when bundling is enabled on the scenario to prove bundling savings
    if scenario.get("assumptions", {}).get("enable_spatial_bundling") or scenario.get("assumptions", {}).get("allow_shared_evidence_merge"):
        configs.append((
            "D-Unbundled",
            "D mobile nest screened (unbundled baseline)",
            {
                "launch_mode": "mobile",
                "screened": True,
                "use_vtol": False,
                "allow_shared_evidence_merge": False,
                "enable_spatial_bundling": False,
            },
        ))

    effective_costs = unit_costs or (scenario.get("site_config") or {}).get("unit_costs")
    economics = {}
    for key, label, kwargs in configs:
        run_kwargs = dict(common)
        run_kwargs.update(kwargs)
        plan = _run_closed_loop(scenario, **run_kwargs)
        plans[key] = plan
        row = _row(label, plan)
        econ = evaluate_capex_opex(plan, scenario, unit_costs=effective_costs)
        economics[key] = econ
        row["capex_cny"] = econ["total_capex_cny"]
        row["per_mission_opex_cny"] = econ["per_mission_opex_cny"]
        row["annual_total_cny"] = econ["estimated_annual_total_cny"]
        rows.append(row)

    by_key = {cfg[0]: rows[idx] for idx, cfg in enumerate(configs)}
    first = plans["D"]
    comparisons = {
        "mobile_vs_fixed_full_scan": _delta(rows[2], rows[0]),
        "mobile_vs_fixed_screened": _delta(rows[3], rows[1]),
        "screening_vs_full_fixed": _delta(rows[1], rows[0]),
        "screening_vs_full_mobile": _delta(rows[3], rows[2]),
        "vtol_vs_multirotor_screened": _delta(rows[4], rows[3]),
    }
    if "D-Single" in by_key:
        comparisons["single_vs_dual_mobile_screened"] = _delta(by_key["D-Single"], by_key["D"])
        comparisons["single_mobile_vs_fixed_screened"] = _delta(by_key["D-Single"], by_key["B"])
    if "D-Unbundled" in by_key:
        comparisons["bundled_vs_unbundled_D"] = _delta(by_key["D"], by_key["D-Unbundled"])

    return {
        "schema_version": "1.0",
        "data_source": first["data_source"],
        "scenario_id": scenario["scenario_id"],
        "boundary_status": scenario.get("boundary_status", "unverified_boundary"),
        "strategy": strategy,
        "blocked_road_ids": list(blocked_road_ids),
        "unavailable_uavs": list(unavailable_uavs),
        "unavailable_vehicles": list(unavailable_vehicles),
        "max_scan_age_days": max_scan_age_days,
        "rows": rows,
        "comparison": comparisons,
        "economics": economics,
        "unit_cost_table": {**DEFAULT_UNIT_COST_TABLE, **(effective_costs or {})},
        "alarm_detection_evaluation": evaluate_alarm_detection(scenario, first["screening"]),
        "notes": [
            "Same unified-ENU map, planar road graph, telemetry and SLA constraints for all rows.",
            "flight_time_s includes ALL hover service_s; vehicle time separates drive_time_s, deploy_recover_time_s, and wait_time_s.",
            "L3 slow-decay alarms enter pending_l3_pool with zero solo flights and are served only via spatial ride-sharing.",
            "CAPEX/OPEX figures use configurable illustrative unit costs (DEFAULT_UNIT_COST_TABLE), not vendor quotes.",
        ],
        "plans": plans,
    }


def cost_drivers(plan, scenario, *, unit_costs=None):
    m = plan["metrics"]
    area = sum(_area(a["polygon_xy_m"]) for a in scenario["assets"])
    visited = {aid for sortie in plan["sorties"] if sortie.get("executed")
               for aid in sortie["asset_ids"]}
    scale = 1_000_000.0 / max(1.0, area)
    flight_time_s = float(m["flight_time_s"])
    drive_time_s = float(m.get("drive_time_s", m["vehicle_time_s"]))
    deploy_recover_s = float(m.get("deploy_recover_time_s", 0.0))
    wait_time_s = float(m.get("wait_time_s", 0.0))
    vehicle_total_s = float(m.get("vehicle_total_time_s", drive_time_s + deploy_recover_s + wait_time_s))

    result = {
        "data_source": "synthetic_simulation_cost_drivers",
        "currency": unit_costs.get("currency", "CNY") if isinstance(unit_costs, dict) else None,
        "flight_distance_km": round(m["flight_distance_m"] / 1000, 4),
        "flight_time_s": round(flight_time_s, 3),
        "hover_service_s": round(float(m.get("hover_service_s", 0.0)), 3),
        "flight_hours": round(flight_time_s / 3600, 4),
        "vehicle_distance_km": round(m["vehicle_distance_m"] / 1000, 4),
        "drive_time_s": round(drive_time_s, 3),
        "deploy_recover_time_s": round(deploy_recover_s, 3),
        "wait_time_s": round(wait_time_s, 3),
        "vehicle_total_time_s": round(vehicle_total_s, 3),
        "vehicle_hours": round(drive_time_s / 3600, 4),
        "vehicle_total_hours": round(vehicle_total_s / 3600, 4),
        "energy_kwh": round(m["energy_wh"] / 1000, 4),
        "sorties": m["flight_sorties"],
        "multi_task_sorties": m.get("multi_task_sorties", 0),
        "battery_swaps": m.get("battery_swaps", 0),
        "battery_turnaround_wait_s": round(float(m.get("battery_turnaround_wait_s", 0.0)), 3),
        "vehicle_stops": m["vehicle_stops"],
        "ground_checks_completed": m["ground_task_completed_count"],
        "accepted_evidence_tasks": m.get("accepted_evidence_task_count", 0),
        "rejected_evidence_tasks": m.get("rejected_evidence_task_count", 0),
        "service_area_m2": area,
        "visited_asset_area_m2": sum(_area(a["polygon_xy_m"]) for a in scenario["assets"]
                                     if a["asset_id"] in visited),
        "denominator": "all scenario polygons, not validated camera footprint",
        "per_km2": {
            "flight_distance_km": round(m["flight_distance_m"] / 1000 * scale, 4),
            "flight_hours": round(flight_time_s / 3600 * scale, 4),
            "vehicle_distance_km": round(m["vehicle_distance_m"] / 1000 * scale, 4),
            "vehicle_hours": round(drive_time_s / 3600 * scale, 4),
            "vehicle_total_hours": round(vehicle_total_s / 3600 * scale, 4),
            "energy_kwh": round(m["energy_wh"] / 1000 * scale, 4),
            "sorties": round(m["flight_sorties"] * scale, 4),
        },
        "assumptions": (
            "Unified physical drivers (hover service_s included in flight_hours; drive/deploy-recover/wait separated)."
            if unit_costs is None
            else "Configurable illustrative CAPEX/OPEX table applied to unified physical drivers."
        ),
    }
    if unit_costs is not None:
        result["economics"] = evaluate_capex_opex(plan, scenario, unit_costs=unit_costs)
    return result


def compare_event_cases(scenario, *, strategy="S4"):
    """Same-caliber D comparison under degraded road and fleet conditions."""
    road_ids = {r["road_id"] for r in scenario["roads"]}
    cfg_block = (scenario.get("site_config") or {}).get("anomaly_demo", {}).get("block_road_id")
    if cfg_block in road_ids:
        road_id = cfg_block
    elif "RD-H2" in road_ids:
        road_id = "RD-H2"
    else:
        road_id = scenario["roads"][min(1, len(scenario["roads"]) - 1)]["road_id"]
    preferred_uav = "V01-U01"
    uav_id = (preferred_uav if preferred_uav in {u["uav_id"] for u in scenario["uavs"]}
              else scenario["uavs"][0]["uav_id"])
    preferred_vehicle = "V01"
    vehicle_id = (preferred_vehicle if preferred_vehicle in {v["vehicle_id"] for v in scenario["vehicles"]}
                  else scenario["vehicles"][0]["vehicle_id"])
    cases = [
        ("baseline", "baseline", {}),
        ("road_block", f"road blocked {road_id}", {"blocked_road_ids": (road_id,)}),
        ("uav_unavailable", f"{uav_id} unavailable", {"unavailable_uavs": (uav_id,)}),
        ("vehicle_unavailable", f"{vehicle_id} unavailable", {"unavailable_vehicles": (vehicle_id,)}),
    ]
    rows, plans = [], {}
    for key, label, overrides in cases:
        plan = _run_closed_loop(scenario, launch_mode="mobile", screened=True,
                                use_vtol=False, strategy=strategy, **overrides)
        plans[key] = plan
        row = _row(label, plan)
        row["case"] = key
        rows.append(row)
    return {
        "schema_version": "1.0",
        "data_source": plans["baseline"]["data_source"],
        "scenario_id": scenario["scenario_id"],
        "strategy": strategy,
        "rows": rows,
        "plans": plans,
        "notes": [
            "All cases use D: mobile nest, 4-level electrical screening, spatial bundling, multirotor only.",
            "A road block triggers dynamic road-graph detour; unreachable ground checks stay explicit unassigned work.",
            "Same site, telemetry, and periodic due rule; only the degraded condition changes.",
        ],
    }
