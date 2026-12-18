"""Reproduce 012-A Stage 1 real-scene coverage and online safety traces.

Run from repository root with: python -B -m pv_inspection_sim.experiments.run_012a_stage1
All optical settings are explicit simulation assumptions until field calibration.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from pv_inspection_sim.core import generate_scenario
from pv_inspection_sim.online_sim import OnlineSimulation, multiwaypoint_coverage
from pv_inspection_sim.environment.coverage import CameraModel

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "deliverables" / "012_online_sim_coverage"
LAYERS = ROOT / "deliverables" / "010_kubuqi_airground" / "results" / "layers_008.json"
PROFILE = ROOT / "deliverables" / "010_kubuqi_airground" / "results" / "profile_008.csv"


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def real_coverage():
    layers = json.loads(LAYERS.read_text(encoding="utf-8"))
    with PROFILE.open(encoding="utf-8-sig", newline="") as f:
        profile = list(csv.DictReader(f))
    # Select the extracted remote-sensing array polygon that contains the 010
    # profile route's target field. The polygon id and boundary remain unverified.
    candidates = []
    for asset in layers["Asset"]:
        xs = [p[0] for p in asset["polygon_xy_m"]]
        ys = [p[1] for p in asset["polygon_xy_m"]]
        if min(xs) <= 6500 <= max(xs) and min(ys) <= 8100 <= max(ys):
            candidates.append(asset)
    if not candidates:
        raise RuntimeError("No layers_008 array polygon intersects the 010 NE-S1 profile")
    asset = min(candidates, key=lambda a: abs(float(a.get("confidence") or 0.0) - 0.7))
    polygon = asset["polygon_xy_m"]
    # Decimate the actual 010 profile to avoid redundant camera poses while
    # retaining chronological route order and the final waypoint.
    rows = [r for r in profile if r.get("task") == "ROUTINE-SBLK-NE-S1"]
    rows = rows[::15] + ([rows[-1]] if rows and len(rows) % 15 else [])
    waypoints = [{"x_m": float(r["x_m"]), "y_m": float(r["y_m"]),
                  "z_m": max(18.0, float(r["agl_m"])),
                  "yaw_deg": 0.0, "pitch_from_nadir_deg": 0.0}
                 for r in rows if float(r["agl_m"]) > 0]
    camera = CameraModel(60.0, 45.0, 1920, 2.0, calibrated=False)
    baseline = multiwaypoint_coverage(polygon, waypoints, camera, grid=40)
    degraded = multiwaypoint_coverage(polygon, waypoints, camera, grid=40,
                                      occluded_fraction=0.35)
    # Real route intersects a larger array outline. Treat the degraded state as
    # the conservative observation target for reshoot selection.
    for label, row in (("nadir_clear", baseline), ("cloud_shadow_degraded", degraded)):
        row["scenario"] = label
        row["asset_id"] = asset.get("id")
        row["source_kind"] = asset.get("source_kind")
        row["source"] = asset.get("source")
        row["source_time"] = asset.get("source_time")
        row["resolution_m"] = asset.get("resolution_m")
        row["verification"] = asset.get("verification")
        row["confidence"] = asset.get("confidence")
        row["boundary_status"] = "待企业红线核验"
        row["profile_task"] = "ROUTINE-SBLK-NE-S1"
        row["profile_source"] = str(PROFILE.relative_to(ROOT)).replace("\\", "/")
        row["source_polygon_file"] = str(LAYERS.relative_to(ROOT)).replace("\\", "/")
        row["waypoint_count_used"] = len(waypoints)
        row["simulation_assumption"] = True
        row["assumptions"] = {"camera_fov_deg": [60.0, 45.0], "pixels_x": 1920,
                              "gsd_cm_px": 2.0, "degraded_occlusion_fraction": 0.35,
                              "surface_plane": "flat XY approximation",
                              "coverage_grid": 40,
                              "electrical_asset_mapping": "not supplied; no enterprise electrical ledger inferred"}
    result = {"experiment": "P0.3 real Kubuqi array coverage", "data_source": "remote-sensing extracted geometry + 010 planned waypoint profile",
              "results": [baseline, degraded], "re_shoot_tasks": degraded["re_shoot_tasks"],
              "repro_command": "python -B -m pv_inspection_sim.experiments.run_012a_stage1",
              "limitations": ["polygon comes from algorithm-extracted remote sensing and awaits enterprise boundary confirmation",
                              "010 profile is a simulated plan, not flight telemetry",
                              "camera and occlusion values are assumptions, not measured hardware values"]}
    dump(OUT / "p0_3_kubuqi_real_array_coverage.json", result)
    with (OUT / "p0_3_kubuqi_real_array_coverage.csv").open("w", encoding="utf-8-sig", newline="") as f:
        cols = ["scenario", "asset_id", "source_kind", "geometric_coverage", "effective_observation_coverage",
                "overlap_rate", "missed_or_low_quality_zones", "waypoint_count", "grid_samples",
                "re_shoot_task_count", "simulation_assumption"]
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
        for row in (baseline, degraded):
            w.writerow({**{k: row.get(k) for k in cols}, "re_shoot_task_count": len(row["re_shoot_tasks"])})
    bars = [("Geometry", r["geometric_coverage"]) for r in (baseline, degraded)]
    bars += [("Effective", r["effective_observation_coverage"]) for r in (baseline, degraded)]
    colors = ["#2563eb", "#93c5fd", "#059669", "#6ee7b7"]
    width, height = 760, 420
    plot_x, plot_y, plot_w, plot_h = 80, 60, 620, 280
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="#fff"/>',
             '<text x="30" y="30" font-size="18" font-family="sans-serif">Kubuqi real-array coverage · simulated camera assumptions</text>']
    for tick in range(0, 6):
        y = plot_y + plot_h - tick * plot_h / 5
        parts += [f'<line x1="{plot_x}" y1="{y}" x2="{plot_x+plot_w}" y2="{y}" stroke="#e5e7eb"/>',
                  f'<text x="{plot_x-35}" y="{y+4}" font-size="11" fill="#475569">{tick/5:.1f}</text>']
    labels = ["Clear geometry", "Degraded geometry", "Clear effective", "Degraded effective"]
    for i, ((_, value), label, color) in enumerate(zip(bars, labels, colors)):
        x = plot_x + 30 + i * 145; bh = value * plot_h
        parts += [f'<rect x="{x}" y="{plot_y+plot_h-bh}" width="70" height="{bh}" fill="{color}"/>',
                  f'<text x="{x+35}" y="{plot_y+plot_h-bh-7}" text-anchor="middle" font-size="12">{value:.3f}</text>',
                  f'<text x="{x+35}" y="{plot_y+plot_h+20}" text-anchor="middle" font-size="11">{label}</text>']
    parts += ['<text x="80" y="395" font-size="11" fill="#64748b">Source: layers_008.json + profile_008.csv · boundary pending enterprise confirmation</text>', '</svg>']
    (OUT / "p0_3_kubuqi_coverage_comparison.svg").write_text("\n".join(parts), encoding="utf-8")


def online_traces():
    scenario = generate_scenario({"width_m": 180, "height_m": 150, "resolution_m": 10,
                                  "array_rows": 2, "array_cols": 2, "uav_count": 2, "seed": 12012})
    sim = OnlineSimulation(scenario); initial = sim.start("012A-STAGE1-RECOVERABLE")
    trace = [{"step": "initial", "plan_version": initial["plan_version"], "plan_status": initial["plan_status"]}]
    events = [
        {"type": "wind_shift", "timestamp_s": 30, "wind_speed_mps": 4.0},
        {"type": "road_closure", "timestamp_s": 60, "zone": {"type": "polygon", "polygon_xy_m": [[10, 10], [35, 10], [35, 35], [10, 35]]}},
        {"type": "urgent_task", "timestamp_s": 90, "asset_id": scenario["assets"][0]["asset_id"], "task_id": "URGENT-SYN-01", "priority": 100},
        {"type": "energy_shortage", "timestamp_s": 120, "remaining_energy_wh": 600, "uav_id": scenario["uavs"][0]["uav_id"]},
    ]
    for i, event in enumerate(events):
        if i == 1 and sim.plan.get("missions"):
            event["completed_task_ids"] = sim.plan["missions"][0]["task_ids"]
        before = json.dumps(sim.frozen_missions, sort_keys=True)
        plan = sim.apply_event(event)
        after = json.dumps(sim.frozen_missions, sort_keys=True)
        trace.append({"step": i + 1, "event": event, "plan_version": plan["plan_version"],
                      "plan_status": plan["plan_status"], "event_diff": plan["event_diff"],
                      "frozen_history_unchanged_during_replan": before == after,
                      "frozen_history_count": len(sim.frozen_missions),
                      "assigned_task_ids": [t for m in plan["missions"] for t in m["task_ids"]],
                      "unassigned_tasks": plan.get("unassigned_tasks", [])})
    dump(OUT / "p0_2_trace_recoverable_replan.json", {"trace": trace, "events": events,
          "limitations": ["discrete event replanning at mission boundary", "synthetic tasks and weather", "no in-flight physical trajectory or telemetry"]})
    low = OnlineSimulation(scenario); p0 = low.start("012A-STAGE1-SAFE-DEGRADATION")
    result = low.apply_event({"type": "energy_shortage", "timestamp_s": 10, "remaining_energy_wh": 80,
                              "uav_id": scenario["uavs"][0]["uav_id"]})
    dump(OUT / "p0_2_trace_safe_degradation.json", {"initial_plan_status": p0["plan_status"],
          "event": low.events[-1]["event"], "plan_status": result["plan_status"],
          "event_diff": result["event_diff"], "safe_degradation": result.get("safe_degradation"),
          "human_review_recommendation": "保持无人机在安全状态，人工确认电池状态与可返航路径后再恢复任务；不生成虚构航迹。",
          "simulation_assumption": True})


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    real_coverage(); online_traces()
    print("Stage 1 artifacts written to", OUT)


if __name__ == "__main__": main()
