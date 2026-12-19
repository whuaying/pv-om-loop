"""Reproducible P2 South baseline-vs-joint fleet routing experiment.

Run from repository root:
  python -B -m pv_inspection_sim.experiments.p2_south_joint_benchmark
  python -B -m pv_inspection_sim.experiments.p2_south_joint_benchmark --config path.json

All fleet numbers are configurable simulation assumptions, not field telemetry.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import statistics
import time
from pathlib import Path

from pv_inspection_sim.airground.config_loader import load_site_config


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "outputs" / "p2_south_joint_benchmark"
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "p2_south_benchmark_override.example.json"

BASELINE = "baseline_greedy"
JOINT = "joint_fleet_route"


def _json_hash(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _deep_merge(base, patch):
    out = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _p95(samples):
    if not samples:
        return None
    values = sorted(float(v) for v in samples)
    # Nearest-rank empirical percentile, stable for short reproducible runs.
    return round(values[max(0, math.ceil(0.95 * len(values)) - 1)], 6)


def _mission_margin(sortie):
    ev = sortie.get("energy_verification") or {}
    if "return_reserve_margin_wh" in ev:
        return float(ev["return_reserve_margin_wh"])
    battery = float(sortie.get("battery_wh", 0.0))
    reserve = float(sortie.get("reserve_wh", 0.0))
    energy = float(sortie.get("estimated_energy_wh", 0.0))
    return battery - reserve - energy


def _failure_cases(plan):
    failures = []
    for item in plan.get("unassigned_tasks", []):
        failures.append({"kind": "unassigned_task", "task_id": item.get("task_id"),
                         "reason": item.get("reason", "unknown")})
    for item in plan.get("deferred_tasks", []):
        failures.append({"kind": "deferred_task", "task_id": item.get("task_id"),
                         "reason": item.get("reason", "not_due_or_not_selected")})
    for item in plan.get("evidence_rejected", []):
        failures.append({"kind": "evidence_rejected", "task_id": item.get("task_id"),
                         "reason": ",".join(item.get("reasons", []))})
    for sortie in plan.get("sorties", []):
        if _mission_margin(sortie) < -1e-6:
            failures.append({"kind": "negative_estimated_return_margin",
                             "mission_id": sortie.get("mission_id"),
                             "margin_wh": round(_mission_margin(sortie), 3)})
    if not failures:
        failures.append({"kind": "none", "reason": "no recorded planning/evidence failure"})
    return failures


def _arm_plan(scenario, *, optimized, task_overrides=None):
    scenario["site_config"] = copy.deepcopy(scenario.get("site_config") or {})
    scenario["site_config"].setdefault("dispatch", {})["enable_fleet_route_optimization"] = bool(optimized)
    cfg = scenario.get("site_config") or {}
    dispatch = cfg.get("dispatch", {})
    # Both arms receive the exact same frozen task objects and telemetry.
    frozen_tasks = copy.deepcopy(task_overrides if task_overrides is not None
                                 else scenario.get("_p2_frozen_tasks", []))
    frozen_ground = copy.deepcopy(scenario.get("_p2_frozen_ground_tasks", []))
    return run_closed_loop(
        scenario,
        launch_mode="mobile",
        screened=True,
        use_vtol=False,
        strategy="S4",
        max_scan_age_days=float(cfg.get("site", {}).get("scan_due_threshold_days", 5.0)),
        task_overrides=frozen_tasks,
        ground_overrides=frozen_ground,
        enable_fleet_route_optimization=bool(optimized),
        fleet_makespan_weight=float(dispatch.get("fleet_makespan_weight", 0.14)),
        fleet_local_search_max_iters=int(dispatch.get("fleet_local_search_max_iters", 60)),
    )


def _event_replan_samples(scenario, initial_plan, *, optimized, repeats):
    samples = []
    cases = []
    # Freeze a small identical sample of actually assigned tasks, then inject
    # deterministic events that disable alternating mobile vehicles.
    vehicles = [v["vehicle_id"] for v in scenario.get("vehicles", []) if v.get("available", True)]
    if not vehicles:
        return samples, [{"event": "none", "reason": "no available mobile vehicles"}]
    for index in range(repeats):
        vehicle_id = vehicles[index % len(vehicles)]
        completed = []
        for sortie in initial_plan.get("sorties", []):
            if sortie.get("executed", True):
                completed.extend(sortie.get("task_ids", []))
                break
        event = {
            "type": "vehicle_unavailable",
            "timestamp_s": float(3600 + index * 900),
            "vehicle_id": vehicle_id,
            "completed_task_ids": sorted(set(completed)),
        }
        kwargs = {
            "launch_mode": "mobile", "screened": True, "use_vtol": False,
            "strategy": "S4", "max_scan_age_days": float((scenario.get("site_config") or {}).get("site", {}).get("scan_due_threshold_days", 5.0)),
            "enable_fleet_route_optimization": bool(optimized),
            "fleet_makespan_weight": float((scenario.get("site_config") or {}).get("dispatch", {}).get("fleet_makespan_weight", 0.14)),
            "fleet_local_search_max_iters": int((scenario.get("site_config") or {}).get("dispatch", {}).get("fleet_local_search_max_iters", 60)),
        }
        started = time.perf_counter()
        event_scenario = copy.deepcopy(scenario)
        event_scenario.setdefault("site_config", {}).setdefault("dispatch", {})[
            "enable_fleet_route_optimization"
        ] = bool(optimized)
        replanned = __import__("pv_inspection_sim.airground.closure", fromlist=["replan_closed_loop"]).replan_closed_loop(
            event_scenario, initial_plan, event)
        elapsed = time.perf_counter() - started
        samples.append(elapsed)
        cases.append({"repeat": index, "vehicle_id": vehicle_id,
                      "completed_task_ids": event["completed_task_ids"],
                      "elapsed_s": round(elapsed, 6),
                      "plan_status": replanned.get("plan_status"),
                      "unassigned_task_ids": [x.get("task_id") for x in replanned.get("unassigned_tasks", [])],
                      "closure_status": replanned.get("closed_loop", {}).get("closure_status")})
    return samples, cases


def _summarize_arm(scenario, plan, *, optimized, repeats):
    metrics = plan.get("metrics", {})
    original = scenario.get("_p2_frozen_tasks", [])
    task_ids = {task.get("task_id") for task in original}
    accepted = set(plan.get("closed_loop", {}).get("accepted_task_ids", []))
    assigned = {tid for sortie in plan.get("sorties", []) for tid in sortie.get("task_ids", [])}
    margins = [_mission_margin(sortie) for sortie in plan.get("sorties", []) if sortie.get("executed", True)]
    times, cases = _event_replan_samples(scenario, plan, optimized=optimized, repeats=repeats)
    return {
        "strategy": "S4",
        "fleet_route_optimization": bool(optimized),
        "scenario_id": scenario["scenario_id"],
        "frozen_task_count": len(task_ids),
        "assigned_frozen_task_count": len(task_ids & assigned),
        "accepted_frozen_task_count": len(task_ids & accepted),
        "task_completion_rate": round(len(task_ids & accepted) / max(1, len(task_ids)), 6),
        "assignment_rate": round(len(task_ids & assigned) / max(1, len(task_ids)), 6),
        "sortie_count": len(plan.get("sorties", [])),
        "estimated_energy_wh": round(float(metrics.get("energy_wh", 0.0)), 3),
        "estimated_remaining_energy_wh_total": round(sum(margins), 3),
        "estimated_remaining_energy_wh_min": round(min(margins), 3) if margins else None,
        "return_reserve_margin_source": "sortie.energy_verification or configured battery-reserve-estimated_energy",
        "makespan_s": round(float(metrics.get("makespan_s", 0.0)), 3),
        "replan_repeat_count": len(times),
        "replan_p95_s": _p95(times),
        "replan_cases": cases,
        "failure_cases": _failure_cases(plan),
        "plan_status": plan.get("plan_status"),
        "closure_status": plan.get("closed_loop", {}).get("closure_status"),
    }


def _assumption_inventory(site_cfg, scenario):
    fleet = site_cfg.get("fleet", {})
    vehicles = scenario.get("vehicles", [])
    uavs = scenario.get("uavs", [])
    assumptions = {
        "source": "pv_inspection_sim/configs/kubuqi_south_config.json; model defaults where not configured",
        "measured_in_field": False,
        "uav_count": len(uavs),
        "vehicle_count": len(vehicles),
        "uav_battery_wh": sorted({float(u.get("battery_wh", 0)) for u in uavs}),
        "uav_reserve_wh": sorted({float(u.get("reserve_wh", 0)) for u in uavs}),
        "uav_cruise_speed_mps": sorted({float(u.get("cruise_speed_mps", 0)) for u in uavs}),
        "uav_cruise_power_w": sorted({float(u.get("cruise_power_w", 0)) for u in uavs}),
        "uav_hover_power_w": sorted({float(u.get("hover_power_w", 0)) for u in uavs}),
        "vehicle_speed_mps": sorted({float(v.get("speed_mps", 0)) for v in vehicles}),
        "vehicle_deploy_s": sorted({float(v.get("deploy_s", 0)) for v in vehicles}),
        "vehicle_recover_s": sorted({float(v.get("recover_s", 0)) for v in vehicles}),
        "wind_speed_mps": sorted({float(s.get("wind_speed_mps", 0)) for s in scenario.get("weather", {}).get("snapshots", [])}),
        "dispatch": copy.deepcopy(site_cfg.get("dispatch", {})),
        "road_speeds_mps": {k: site_cfg.get("roads", {}).get(k) for k in
                             ("main_speed_mps", "spur_speed_mps", "perimeter_speed_mps", "vehicle_speed_mps")},
        "missing_measured_fields": [
            "official surveyed asset/boundary polygons and as-built road geometry/grades",
            "actual installed DC/AC capacity and inverter/MPPT/String ledger",
            "manufacturer- and temperature-calibrated battery usable-energy/aging curves",
            "measured UAV cruise/hover/climb power and speed under payload and wind",
            "measured vehicle speed, road passability, deployment/recovery and charging times",
            "georeferenced telemetry, alarm truth labels and independently verified image evidence",
        ],
        "override_contract": "Provide JSON with site, roads, fleet, dispatch nested overrides; pass --config.",
    }
    return assumptions


def run_benchmark(*, override_path=None, output_dir=None, replan_repeats=5):
    # South raster construction has optional geospatial dependencies; keep
    # report helpers importable in minimal CI environments.
    from pv_inspection_sim.airground.airground import plan_mission
    from pv_inspection_sim.airground.closure import run_closed_loop
    from pv_inspection_sim.airground.kubuqi_south import build_kubuqi_south_airground
    data_dir = ROOT / "pv_inspection_sim" / "data"
    config_path = ROOT / "pv_inspection_sim" / "configs" / "kubuqi_south_config.json"
    site_cfg = load_site_config(config_path)
    raw_config_bytes = config_path.read_bytes()
    override = {}
    if override_path:
        override = json.loads(Path(override_path).read_text(encoding="utf-8"))
        if not isinstance(override, dict):
            raise ValueError("benchmark override JSON must be an object")
        site_cfg = _deep_merge(site_cfg, override)
    # Use one scene build only; both arms get deep-copied from the exact same scene.
    scenario = build_kubuqi_south_airground(data_dir, site_cfg)
    scenario["scenario_id"] = f"P2-SOUTH-SEED-{site_cfg['site']['seed']}"
    frozen_base = plan_mission(
        scenario, launch_mode="mobile", screened=True, use_vtol=False, strategy="S4",
        max_scan_age_days=float(site_cfg["site"].get("scan_due_threshold_days", 5.0)),
        enable_fleet_route_optimization=False,
        fleet_makespan_weight=float(site_cfg.get("dispatch", {}).get("fleet_makespan_weight", 0.14)),
        fleet_local_search_max_iters=int(site_cfg.get("dispatch", {}).get("fleet_local_search_max_iters", 60)),
    )
    frozen = copy.deepcopy(scenario)
    frozen["_p2_frozen_tasks"] = copy.deepcopy(frozen_base.get("tasks", []))
    frozen["_p2_frozen_ground_tasks"] = copy.deepcopy(frozen_base.get("ground_task_definitions", []))
    frozen_task_hash = _json_hash({"tasks": frozen["_p2_frozen_tasks"],
                                   "ground_tasks": frozen["_p2_frozen_ground_tasks"],
                                   "telemetry": frozen.get("telemetry")})
    arms = {}
    for key, optimized in ((BASELINE, False), (JOINT, True)):
        arm_scenario = copy.deepcopy(frozen)
        arms[key] = _summarize_arm(
            arm_scenario,
            _arm_plan(arm_scenario, optimized=optimized),
            optimized=optimized,
            repeats=replan_repeats,
        )
    if any(arm["frozen_task_count"] != len(frozen["_p2_frozen_tasks"]) for arm in arms.values()):
        raise AssertionError("comparison arm did not preserve frozen input task set")
    if arms[BASELINE]["frozen_task_count"] != arms[JOINT]["frozen_task_count"]:
        raise AssertionError("unfair comparison: frozen task count differs")
    result = {
        "schema_version": "p2.1",
        "experiment": "south_same_scenario_baseline_vs_joint_fleet_routing",
        "seed": int(site_cfg["site"]["seed"]),
        "scenario_id": scenario["scenario_id"],
        "scenario_fingerprint": _json_hash({"assets": scenario.get("assets"),
                                             "roads": scenario.get("roads"),
                                             "telemetry": scenario.get("telemetry"),
                                             "weather": scenario.get("weather")}),
        "source_config_sha256": hashlib.sha256(raw_config_bytes).hexdigest(),
        "override": override,
        "frozen_task_telemetry_sha256": frozen_task_hash,
        "boundary_status": scenario.get("boundary_status", "unverified_boundary"),
        "geometry_provenance": scenario.get("terrain_provenance", {}),
        "task_set_policy": "One baseline task/ground-task set generated once, hash recorded, replayed unchanged by both arms. Screening and S4 per-UAV path algorithm fixed.",
        "arms": arms,
        "assumptions": _assumption_inventory(site_cfg, scenario),
        "notes": [
            "Fleet routing joint optimization is toggled while launch mode, screening, S4 coverage paths, seed, telemetry, tasks, weather, constraints and aircraft parameters are held fixed.",
            "Task acceptance and remaining battery are simulated estimates, not measured field performance.",
            "Replanning P95 is wall-clock runtime on this execution host for the stated deterministic event set; it is not an operational SLA.",
            "A missing measured field remains listed as missing; default/override numbers remain labeled model assumptions.",
        ],
    }
    out = Path(output_dir) if output_dir else DEFAULT_OUT
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (out / "report.md").write_text(render_report(result), encoding="utf-8")
    return result


def render_report(result):
    arms = result["arms"]
    metrics = ("task_completion_rate", "assignment_rate", "estimated_energy_wh",
               "estimated_remaining_energy_wh_total", "estimated_remaining_energy_wh_min",
               "makespan_s", "replan_p95_s")
    lines = [
        "# P2 南区同场景基线与联合调度对比",
        "",
        f"- 场景：`{result['scenario_id']}`；seed：`{result['seed']}`；边界状态：`{result['boundary_status']}`。",
        f"- 场景指纹：`{result['scenario_fingerprint']}`。固定任务/遥测指纹：`{result['frozen_task_telemetry_sha256']}`。",
        "- 几何：Sentinel‑2A 10 m 影像分割候选资产与 Copernicus GLO‑30 30 m DEM；边界未经官方测绘核验。",
        "- 对照：两臂固定 mobile + screened + S4、同一场景/告警任务/天气/机队，只切换 `enable_fleet_route_optimization`。",
        "",
        "## 指标",
        "",
        "| 指标 | 基线贪心 | 联合车队路线优化 |",
        "|---|---:|---:|",
    ]
    for key in metrics:
        a, b = arms[BASELINE].get(key), arms[JOINT].get(key)
        lines.append(f"| `{key}` | {a if a is not None else 'NA'} | {b if b is not None else 'NA'} |")
    lines += ["", "## 失败案例", ""]
    for arm_key, arm in arms.items():
        lines.append(f"### {arm_key}")
        lines.append("")
        lines.append("| 类型 | ID | 原因/剩余能量 |")
        lines.append("|---|---|---|")
        for failure in arm["failure_cases"]:
            lines.append(f"| {failure.get('kind')} | {failure.get('task_id', failure.get('mission_id', '—'))} | {failure.get('reason', failure.get('margin_wh', '—'))} |")
        lines.append("")
        lines.append("重规划事件：")
        lines.append("")
        lines.append("| 重复 | 车辆 | 秒 | 状态 | 未分派任务 |")
        lines.append("|---:|---|---:|---|---|")
        for case in arm["replan_cases"]:
            lines.append(f"| {case.get('repeat')} | {case.get('vehicle_id')} | {case.get('elapsed_s')} | {case.get('plan_status')} | {', '.join(case.get('unassigned_task_ids', [])) or '—'} |")
        lines.append("")
    lines += ["## 配置假设与缺失实测字段", "", "所有机队参数均为仿真假设，未标定为现场设备值：", ""]
    assumptions = result["assumptions"]
    for key in ("uav_count", "vehicle_count", "uav_battery_wh", "uav_reserve_wh",
                "uav_cruise_speed_mps", "uav_cruise_power_w", "uav_hover_power_w",
                "vehicle_speed_mps", "vehicle_deploy_s", "vehicle_recover_s", "wind_speed_mps"):
        lines.append(f"- `{key}`: `{assumptions[key]}`")
    lines += ["", "缺少以下现场实测数据，需通过 `--config <override.json>` 覆盖明确假设；覆盖值不会自动被认作实测：", ""]
    lines.extend(f"- {item}" for item in assumptions["missing_measured_fields"])
    lines += ["", "## 复现", "", "```powershell",
              "python -B -m pv_inspection_sim.experiments.p2_south_joint_benchmark",
              "python -B -m pv_inspection_sim.experiments.p2_south_joint_benchmark --config pv_inspection_sim/configs/p2_south_benchmark_override.example.json",
              "```", "", "JSON 结果保存在同目录 `result.json`。重规划 P95 是本机 wall-clock 样本统计，不是线上 SLA。", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", help="optional JSON nested override for site/roads/fleet/dispatch assumptions")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUT))
    parser.add_argument("--replan-repeats", type=int, default=5)
    args = parser.parse_args(argv)
    if args.replan_repeats < 1:
        parser.error("--replan-repeats must be >= 1")
    result = run_benchmark(override_path=args.config, output_dir=args.output_dir,
                           replan_repeats=args.replan_repeats)
    print(f"P2 South benchmark written to {args.output_dir}; scenario={result['scenario_id']}; task_hash={result['frozen_task_telemetry_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
