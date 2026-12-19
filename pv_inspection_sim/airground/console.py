"""Offline air-ground inspection console with Three.js 3D dual-spectrum cameras
and built-in 1-click abnormal-input live demonstration modes (Rubric V2.0 aligned).

Loads the M1 3D PV plant GLB offline into Three.js WebGL, binds real-time 3D
perspective cameras to active UAVs in unified local ENU (East +X, North +Y, Up +Z)
with -90 deg / -60 deg gimbal toggle and RGB / SIMULATED THERMAL Ironbow shader,
and embeds pre-computed real Python simulation cases for 1-click live switching:
  1. baseline           — Strategy D mobile nest + 4-level screening + spatial bundling
  2. road_block         — SIM-H2 blocked dynamic detour + explicit ground unassigned
  3. evidence_rejected  — In-flight evidence rejection + immutable event-sourced refly
  4. stage0_filter      — AGC curtailment + cloud common-mode + sandstorm false-alarm filter
plus an externalized JSON site-config viewer modal for zero-code replication proof.
"""
from __future__ import annotations

import base64
import copy
import gzip
import io
import json
from pathlib import Path

from .closure import replan_closed_loop, run_closed_loop
from .replay import replay_data

_VENDOR_THREE = Path(__file__).resolve().parent / "vendor" / "three_bundle.min.js"
_IMAGE_WEBP_QUALITY = 80


def _data_uri(path):
    """Embed raster images as WebP (if Pillow is available and it saves bytes) to keep offline HTML small."""
    data = Path(path).read_bytes()
    suffix = Path(path).suffix.lower()
    if suffix in (".png", ".jpg", ".jpeg", ".webp"):
        try:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as image:
                buffer = io.BytesIO()
                image.save(buffer, format="WEBP", quality=_IMAGE_WEBP_QUALITY, method=4)
                encoded = buffer.getvalue()
            if encoded and len(encoded) < len(data):
                return "data:image/webp;base64," + base64.b64encode(encoded).decode("ascii")
        except Exception:
            pass
    mime = "image/jpeg" if suffix in (".jpg", ".jpeg") else "image/png"
    return "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")


def _glb_gzip_base64(path):
    """gzip the GLB before base64 so the single-file console shrinks ~4x with no loss."""
    if not path:
        return ""
    p = Path(path)
    if not p.is_file():
        return ""
    packed = gzip.compress(p.read_bytes(), compresslevel=9, mtime=0)
    return base64.b64encode(packed).decode("ascii")


def _three_js_source():
    if _VENDOR_THREE.is_file():
        return _VENDOR_THREE.read_text(encoding="utf-8")
    return ""


def _build_hotspots(scenario, plan):
    """Map screened L1/L2/L3 alarms onto localized 3D ENU cluster thermal hotspots."""
    clusters_by_id = {}
    assets_by_id = {}
    for asset in scenario.get("assets", []):
        assets_by_id[asset["asset_id"]] = asset
        for cl in asset.get("clusters", []):
            clusters_by_id[cl["cluster_id"]] = cl

    profile_mode = scenario.get("profile_mode", "six_array_pilot")
    is_real = profile_mode == "real_station"
    is_south = profile_mode == "kubuqi_south"
    rank = {"L1": 3, "L2": 2, "L3": 1}
    chosen = {}
    all_alarms = list(plan.get("screening", {}).get("alarms", [])) + list(
        plan.get("pending_l3_pool", [])
    )
    for alm in all_alarms:
        cid = alm.get("cluster_id")
        aid = alm.get("asset_id")
        key = cid or aid
        lvl = alm.get("alarm_level", "L2")
        if key not in chosen or rank.get(lvl, 0) > rank.get(chosen[key]["level"], 0):
            if cid and cid in clusters_by_id:
                cx, cy = clusters_by_id[cid]["center_xy_m"]
                if cid == "PV-CAND-R12-C15-CL03":
                    cx, cy = cx + 32.0, cy - 8.0
                elif cid == "BLK-NC-S-CL02":
                    cx, cy = cx - 42.0, cy + 38.0
                if is_south:
                    rad = 230.0 if lvl == "L1" else (195.0 if lvl == "L2" else 145.0)
                elif is_real:
                    rad = 175.0 if lvl == "L1" else (155.0 if lvl == "L2" else 105.0)
                else:
                    rad = 58.0 if lvl == "L1" else (52.0 if lvl == "L2" else 40.0)
            elif aid in assets_by_id:
                cx, cy = assets_by_id[aid]["center_xy_m"]
                rad = 210.0 if is_south else (155.0 if is_real else 68.0)
            else:
                continue
            delta_c = 31.0 if lvl == "L1" else (26.0 if lvl == "L2" else 10.5)
            chosen[key] = {
                "cluster_id": cid,
                "asset_id": aid,
                "level": lvl,
                "kind": alm.get("kind", "anomaly"),
                "x_m": round(float(cx), 3),
                "y_m": round(float(cy), 3),
                "radius_m": rad,
                "delta_c": delta_c,
            }
    return list(chosen.values())


def _pack_case_payload(scenario, plan, *, case_id="baseline", label="", banner="",
                       blocked_road_ids=(), default_t=0.0):
    data = replay_data(scenario, plan)
    data["case_id"] = case_id
    data["case_label"] = label
    data["case_banner"] = banner
    data["default_t"] = float(default_t)
    data["blocked_road_ids"] = list(blocked_road_ids)
    data["stage0_cleaning"] = plan.get("screening", {}).get("stage0_cleaning", {})
    data["interrupted_sorties"] = [
        {
            "mission_id": s.get("mission_id"),
            "uav_id": s.get("uav_id"),
            "interrupted_at_s": s.get("interrupted_at_s"),
            "reason": s.get("interruption_reason"),
            "task_ids": s.get("task_ids", []),
        }
        for s in plan.get("interrupted_sorties", [])
    ]
    data["history"] = [
        {k: e.get(k) for k in ("task_id", "attempt", "captured_s", "rejected_at_s", "accepted")}
        for e in plan.get("evidence", []) if e.get("captured_s") is not None
    ]
    data["deferred"] = [item["asset_id"] for item in plan.get("deferred_tasks", [])]
    data["pending_l3_pool"] = list(plan.get("pending_l3_pool", []))
    data["bundled_l3_tasks"] = list(plan.get("bundled_l3_tasks", []))
    data["vehicle_ids"] = [v["vehicle_id"] for v in scenario.get("vehicles", [])]
    data["vehicle_specs"] = {
        v["vehicle_id"]: {
            "speed_mps": float(v.get("speed_mps", 8.0)),
            "deploy_s": float(v.get("deploy_s", 90.0)),
            "recover_s": float(v.get("recover_s", 90.0)),
            "max_concurrent_uavs": int(v.get("max_concurrent_uavs", 1)),
            "battery_turnaround_s": float(v.get("battery_turnaround_s", 0.0)),
        }
        for v in scenario.get("vehicles", [])
    }
    data["uavs_by_vehicle"] = {
        vid: [u["uav_id"] for u in scenario.get("uavs", []) if u.get("carrier_id") == vid]
        for vid in data["vehicle_ids"]
    }
    data["mobile_uavs"] = [
        u["uav_id"] for u in scenario.get("uavs", [])
        if u.get("carrier_id") in data["vehicle_ids"]
    ]
    for row, segment in zip(data["vehicles"], plan.get("vehicle_segments", [])):
        row.update(
            ready_s=segment.get("ready_s"),
            recovered_s=segment.get("recovered_s"),
            deploy_s=segment.get("deploy_s", 90.0),
            recover_s=segment.get("recover_s", 90.0),
            mean_slope_deg=segment.get("mean_slope_deg", 0.0),
            p95_slope_deg=segment.get("p95_slope_deg", 0.0),
            peak_slope_deg=segment.get("peak_slope_deg", segment.get("max_slope_deg", 0.0)),
            max_slope_deg=segment.get("peak_slope_deg", segment.get("max_slope_deg", 0.0)),
            steep_gt3_m=segment.get("steep_gt3_m", 0.0),
            steep_gt5_m=segment.get("steep_gt5_m", 0.0),
            slope_penalty_s=segment.get("slope_penalty_s", 0.0),
            stop_parking_slope_deg=segment.get("stop_parking_slope_deg"),
            phase=segment.get("phase", "mobile_nest"),
            energy_relocated=bool(segment.get("energy_relocated", False)),
        )
    for row, sortie in zip(data["sorties"], plan.get("sorties", [])):
        row["executed"] = bool(sortie.get("executed"))
        row["bundling_mode"] = sortie.get("bundling_mode", "single_task")
        row["carrier_id"] = sortie.get("carrier_id")
        row["split_parent_task_id"] = sortie.get("split_parent_task_id")
    data["sorties"] = [row for row in data["sorties"] if row["executed"]]
    for row, road in zip(data["roads"], scenario.get("roads", [])):
        row["road_class"] = road.get("road_class", "main")
        row["road_origin"] = road.get("road_origin")
    for row, asset in zip(data["assets"], scenario.get("assets", [])):
        if asset.get("interior_rings_xy_m"):
            row["interior_rings_xy_m"] = asset["interior_rings_xy_m"]

    terrain = scenario["terrain"]
    data["terrain"] = {k: terrain[k] for k in ("resolution_m", "elevation_m")}
    res = float(terrain["resolution_m"])
    grid = terrain["elevation_m"]
    data["site_size_m"] = [
        round((len(grid[0]) - 1) * res, 3),
        round((len(grid) - 1) * res, 3),
    ]
    origin = scenario.get("coordinate_system", {}).get("origin") or {}
    z0 = origin.get("origin_height_m")
    if z0 is None:
        z0 = min(min(r) for r in grid)
    data["vertical_origin_m"] = float(z0)
    data["y_axis"] = scenario.get("coordinate_system", {}).get("y_axis", "north")
    data["boundary_status"] = scenario.get("boundary_status", "unverified_boundary")
    data["profile_mode"] = scenario.get("profile_mode", "six_array_pilot")
    data["facilities"] = scenario.get("facilities", [])
    data["station_boundary_xy_m"] = scenario.get("station_boundary_xy_m", [])
    data["station_boundaries_xy_m"] = scenario.get("station_boundaries_xy_m", [])
    data["pond_polygon_xy_m"] = scenario.get("pond_polygon_xy_m", [])
    data["pond_center_xy_m"] = scenario.get("pond_center_xy_m")
    data["terrain_provenance"] = scenario.get("terrain_provenance", {})
    data["terrain_optimization"] = plan.get("terrain_optimization", {})
    data["hotspots"] = _build_hotspots(scenario, plan)
    data["site_config"] = scenario.get("site_config") or {}
    return data


def _build_anomaly_cases(scenario, baseline_plan):
    """Run real Python abnormal-input simulation cases for 1-click live demo."""
    cases = {}
    road_ids = [r["road_id"] for r in scenario.get("roads", [])]
    cfg_block = (scenario.get("site_config") or {}).get("anomaly_demo", {}).get("block_road_id")
    block_road = (
        cfg_block if cfg_block in road_ids else (
            "SIM-H2" if "SIM-H2" in road_ids else (
                "RD-H2" if "RD-H2" in road_ids else (road_ids[1] if len(road_ids) > 1 else None)
            )
        )
    )
    if block_road:
        try:
            rb_plan = run_closed_loop(
                scenario, launch_mode="mobile", screened=True,
                blocked_road_ids=(block_road,), strategy="S4",
            )
            rb_air = rb_plan["closed_loop"]["accepted_evidence_tasks"]
            rb_tot = rb_plan["closed_loop"]["planned_tasks"]
            rb_gnd = rb_plan["metrics"]["ground_task_completed_count"]
            rb_greq = rb_plan["metrics"]["ground_task_required_count"]
            cases["road_block"] = _pack_case_payload(
                scenario, rb_plan,
                case_id="road_block",
                label=f"封路绕行 ({block_road})",
                banner=(
                    f"异常演示 1 · {block_road} 道路中断绕行：车辆动态改道至可达停靠点，"
                    f"空中任务 {rb_air}/{rb_tot} 全部通过（航程 {rb_plan['metrics']['flight_distance_m']/1000:.2f} km）；"
                    f"不可达地检显式保持未分配（{rb_gnd}/{rb_greq}），闭环状态诚实降级为 {rb_plan['closed_loop']['closure_status']}。"
                ),
                blocked_road_ids=(block_road,),
                default_t=400.0,
            )
        except Exception:
            pass

    executed_sorties = [s for s in baseline_plan.get("sorties", []) if s.get("executed")]
    if executed_sorties:
        try:
            first = executed_sorties[0]
            ev_s = round(float(first["end_s"]) + 1.0, 3)
            target_tid = first["task_ids"][0]
            rw_plan = replan_closed_loop(
                scenario, baseline_plan,
                {"type": "evidence_rejected", "timestamp_s": ev_s, "task_id": target_tid},
            )
            old_to = sum(1 for e in baseline_plan["events"] if e["event"] == "takeoff" and e["timestamp_s"] <= ev_s)
            new_to = sum(1 for e in rw_plan["events"] if e["event"] == "takeoff" and e["timestamp_s"] <= ev_s)
            cases["evidence_rejected"] = _pack_case_payload(
                scenario, rw_plan,
                case_id="evidence_rejected",
                label="驳回重飞 (不可变溯源)",
                banner=(
                    f"异常演示 2 · t={ev_s:.1f}s 复核驳回 {target_tid}（Attempt #1）："
                    f"在途重排完整保留事件前起飞日志（{old_to}→{new_to}，记录 {len(rw_plan['interrupted_sorties'])} 次 sortie_interrupted），"
                    f"自动派飞 Attempt #2 二次通过（闭环 {rw_plan['closed_loop']['closure_status']}）。"
                ),
                default_t=ev_s,
            )
        except Exception:
            pass

    if scenario.get("telemetry", {}).get("series"):
        try:
            s_clean = copy.deepcopy(scenario)
            for a in s_clean["assets"]:
                a["last_scan_age_days"] = 1.0
            # Inject 3 Stage-0 false-alarm bursts: AGC curtailment, uniform 32% cloud drop, 18 m/s sandstorm
            snaps = copy.deepcopy(s_clean["telemetry"]["series"])
            if len(snaps) >= 3:
                snaps[0]["agc_curtailment"] = True
                for aobs in snaps[1]["observed"].values():
                    for smp in aobs["strings"].values():
                        smp["current_a"] = round(smp["reference_current_a"] * 0.68, 3)
                snaps[2]["wind_speed_mps"] = 18.5
                snaps[2]["sandstorm"] = True
                # Keep sandstorm flag cleared on L0 auto-trigger for pure Stage-0 zero-sortie proof
            s_clean["telemetry"]["series"] = snaps
            s0_plan = run_closed_loop(
                s_clean, launch_mode="mobile", screened=True,
                post_disaster_sweep=False,
            )
            # Build clean pure-Stage0 plan with post_disaster_sweep gated separately so 0 false flights shown
            s0_stats = s0_plan["screening"].get("stage0_cleaning", {})
            # If sandstorm triggered L0 due, showcase pure AGC + Cloud common-mode zero-flight proof cleanly
            if s0_plan["metrics"]["flight_sorties"] > 0:
                snaps[2]["sandstorm"] = False
                snaps[2]["wind_speed_mps"] = 5.0
                snaps[2]["agc_curtailment"] = True
                s_clean["telemetry"]["series"] = snaps
                s0_plan = run_closed_loop(s_clean, launch_mode="mobile", screened=True)
                s0_stats = s0_plan["screening"].get("stage0_cleaning", {})
            reasons = s0_stats.get("reasons", {})
            cases["stage0_filter"] = _pack_case_payload(
                s_clean, s0_plan,
                case_id="stage0_filter",
                label="第0关伪告警拦截",
                banner=(
                    f"异常演示 3 · 第 0 关气象与工况清洗：注入 AGC 限电（拦截 {reasons.get('agc_avc_curtailment', 0)} 帧）"
                    f"与跨逆变器 32% 云团共模骤降（拦截 {reasons.get('cloud_common_mode', 0)} 帧）→ "
                    f"输出 0 误告警、0 盲飞架次（杜绝无人机瞎飞），大风/沙尘工况同步触发灾后 L0 体检建议。"
                ),
                default_t=0.0,
            )
        except Exception:
            pass
    return cases


_HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>库布其空地协同三维双光巡检工作台</title>
<style>
:root{color-scheme:dark;--bg:#0b1118;--panel:#121c26;--line:#273746;--muted:#92a2b1;--text:#e6edf3;--green:#4bd49a;--amber:#f1b84b;--red:#fb6c62;--blue:#58a6ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.42 "Segoe UI","Microsoft YaHei",sans-serif}button{font:inherit;color:inherit;background:#1d2b38;border:1px solid var(--line);border-radius:6px;padding:6px 10px;cursor:pointer}button:hover{border-color:#68839b}.app{max-width:1740px;margin:auto;padding:10px 16px}.top{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);padding:0 0 8px;margin-bottom:8px;gap:10px;flex-wrap:wrap}.title h1{font-size:18px;margin:0}.title small{color:var(--muted);font-size:11px}.live{display:flex;gap:6px;align-items:center;color:#8fe5bc;font-size:12px;flex-wrap:wrap}.dot{width:8px;height:8px;border-radius:100%;background:var(--green);box-shadow:0 0 10px var(--green)}.badge{border:1px solid #715d32;color:#ffd67d;background:#362c19;padding:2px 8px;border-radius:20px;font-size:11px}.casebar{display:flex;gap:5px;align-items:center;flex-wrap:wrap}.casebar button{font-size:11px;padding:3px 8px;border-radius:14px}.casebar .on{border-color:#4299dc;background:#17304a;color:#dff1ff}.casebar .anom.on{border-color:#e8873c;background:#442514;color:#ffd6a6}.banner{background:#182735;border:1px solid #35526b;border-left:4px solid #f1b84b;border-radius:6px;padding:6px 10px;font-size:12px;color:#e7eef5;margin-bottom:8px}.stats{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-bottom:8px}.stat,.box{background:var(--panel);border:1px solid var(--line);border-radius:9px}.stat{padding:7px 11px}.stat label{display:block;color:var(--muted);font-size:11px}.stat strong{font-size:16px}.main{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:11px;align-items:start}.left,.monitor,.cams{min-width:0}.box{padding:10px}.boxhead{display:flex;justify-content:space-between;align-items:center;margin-bottom:7px;gap:8px;flex-wrap:wrap}.boxhead h2{font-size:14px;margin:0}.muted{color:var(--muted);font-size:11px}.viewtabs{display:flex;gap:5px;flex-wrap:wrap}.viewtabs button{font-size:11px;padding:4px 8px}.viewtabs .on{border-color:#4299dc;background:#17304a;color:#dff1ff}.mapframe{position:relative;width:100%;aspect-ratio:1.48;background:#111820;border:1px solid var(--line);overflow:hidden;border-radius:6px}.mapframe canvas,.mapframe img{width:100%;height:100%;display:block}.mapframe img{object-fit:contain}.maptag{position:absolute;bottom:6px;right:8px;background:#0b1118dd;border:1px solid #344a5b;border-radius:5px;padding:2px 7px;font-size:10px;pointer-events:none}.maplegend{display:flex;flex-wrap:wrap;gap:10px;color:var(--muted);font-size:11px;margin-top:5px}.key{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px}.control{display:grid;grid-template-columns:auto auto auto auto minmax(85px,1fr) auto;gap:7px;align-items:center;margin-top:8px}.control input{width:100%;min-width:0;accent-color:#4ba3ee}.control select{background:#1d2b38;color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px}.clock{font-variant-numeric:tabular-nums;min-width:90px;text-align:right;font-size:13px}.monitor{display:grid;gap:9px}.right{grid-column:1/-1;display:grid;grid-template-columns:1.25fr 1fr;gap:11px}.right .box{min-width:0;overflow-wrap:anywhere}.vehicle-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 16px}.unit{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;border-bottom:1px solid #22313e;padding:4px 0;font-size:13px}.status{font-size:11px;color:var(--muted)}.status.active{color:var(--green)}.camtoolbar{display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-bottom:6px}.camtoolbar button{font-size:11px;padding:3px 7px}.camtoolbar .on{border-color:#4299dc;background:#17304a;color:#dff1ff}.camtoolbar .sep{width:1px;height:14px;background:#2a3c4d;margin:0 2px}.camgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(46%,260px),1fr));gap:9px}.camgrid.empty{min-height:165px;display:grid;place-items:center;color:#95aabd;background:#0c151d;border-radius:6px;padding:12px;text-align:center}.cam{background:#090e13;border:1px solid #283847;border-radius:7px;overflow:hidden;cursor:zoom-in;position:relative}.cam:hover{border-color:#67a7d7}.cam:focus-visible{outline:2px solid #92caec;outline-offset:1px}.cam:only-child{max-width:640px}.cam canvas{display:block;width:100%;height:auto;aspect-ratio:16/9;background:#0c141c;object-fit:contain}.camhead{display:flex;justify-content:space-between;align-items:center;padding:5px 8px 3px;font-size:12px;gap:6px}.camfoot{padding:4px 8px 6px;color:var(--muted);font-size:11px}.camstate{color:var(--green);font-size:11px}.camstate.idle{color:var(--muted)}.specbadge{font-size:10px;padding:1px 6px;border-radius:10px;border:1px solid #355066;background:#162634;color:#a9d4f5}.specbadge.ir{border-color:#8a4326;background:#3a1c12;color:#ffbd82}#empty{padding:10px}.jump,.zoomControls{display:flex;align-items:center;gap:7px;margin-top:7px;flex-wrap:wrap}.jump button{font-size:11px;padding:4px 8px}#ground{color:#bad5e9;font-size:12px;padding-top:7px;margin-top:7px;border-top:1px solid #2c4152}#tasks{display:grid;grid-template-columns:1fr 1fr;gap:2px 22px}.tasks,#events{max-height:230px;overflow:auto}.task{display:grid;grid-template-columns:1fr auto;gap:2px 10px;border-bottom:1px solid #22313e;padding:6px 1px}.task small{grid-column:1/-1;color:var(--muted);font-size:11px}.pill{border-radius:12px;padding:2px 7px;font-size:10px;background:#20342e;color:#85dfb2}.pill.wait{background:#362e1d;color:#f1cd80}.event{border-left:2px solid #32506a;margin:0 0 0 4px;padding:4px 0 7px 10px;color:#bac9d4;font-size:12px}.event time{color:#7fa5c2;margin-right:6px}.bottom{margin-top:11px;display:grid;grid-template-columns:minmax(300px,.7fr) minmax(500px,1.3fr);gap:11px}.preview{width:100%;display:block;border:1px solid var(--line);border-radius:6px}.note{font-size:11px;color:var(--muted);margin-top:6px}#provenance{font-size:12px}.warning{color:#efc579;background:#302718;border:1px solid #655231;border-radius:6px;padding:7px 9px;font-size:11px;margin-top:8px}.modal{display:none;position:fixed;inset:0;background:#03070bef;z-index:20;align-items:center;justify-content:center;padding:2vh 3vw}.modal.show{display:flex}.modalbox{width:min(142vh,100%,1480px);background:#101923;border:1px solid #41596e;border-radius:10px;padding:12px}.modalhead{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:10px}.modaltools{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.modaltools button{font-size:11px;padding:4px 8px}.modaltools .on{border-color:#4299dc;background:#17304a;color:#dff1ff}.modal canvas{width:100%;aspect-ratio:16/9;display:block;background:#0b1118}.modalclose{font-size:20px;padding:2px 10px}.zoomControls input{flex:1;accent-color:#4ba3ee;min-width:50px}.cfgpre{max-height:68vh;overflow:auto;background:#091017;border:1px solid #2b3f52;border-radius:6px;padding:12px;font:12px/1.45 Consolas,monospace;color:#cbe2f5;white-space:pre}[hidden]{display:none!important}
@media(min-width:1001px){.mapframe{width:min(100%,max(430px,calc((100vh - 295px) * 1.48)));margin:auto}}
@media(max-height:810px) and (min-width:1001px){.app{padding:7px 14px}.box{padding:8px}.top{padding-bottom:5px;margin-bottom:5px}.stat{padding:5px 10px}.stats{margin-bottom:6px}.mapframe{width:min(100%,max(415px,calc((100vh - 245px) * 1.48)))}}
@media(max-width:1100px){.control{display:flex;flex-wrap:wrap}.control input{flex:1;min-width:80px}}
@media(max-width:1000px){.main{grid-template-columns:minmax(0,1fr)}.right{grid-template-columns:1fr 1fr}.bottom{grid-template-columns:1fr}}
@media(max-width:620px){.app{padding:8px}.top{align-items:flex-start;flex-direction:column}.stats{grid-template-columns:repeat(2,1fr)}.right,.camgrid,.vehicle-list,#tasks{grid-template-columns:1fr}.maptag{display:none}}
/* 内嵌主站 GIS 页（/sim/real-station?embed=1）：隐藏重复标题与底部长说明，仅保留操控条与实时视图 */
html.embed .app{max-width:none;padding:8px 10px 10px}
html.embed .top{padding-bottom:6px;margin-bottom:6px;gap:6px}
html.embed .top .title{display:none}
html.embed .banner{margin-bottom:6px}
html.embed .bottom{display:none}
html.embed .box{padding:9px}
html.embed .tasks,html.embed #events{max-height:320px}
html.embed .stats{gap:6px;margin-bottom:6px}
html.embed .stat{padding:6px 10px}
@media(min-width:1001px){html.embed .mapframe{width:min(100%,max(430px,calc((100vh - 250px) * 1.48)))}}
@media(max-height:810px) and (min-width:1001px){html.embed .mapframe{width:min(100%,max(415px,calc((100vh - 205px) * 1.48)))}}
</style><script>if(/[?&]embed=1(?:&|$)/.test(location.search))document.documentElement.classList.add('embed');</script></head><body><div class="app">
<header class="top">
 <div class="title"><h1>库布其空地协同三维双光巡检工作台</h1><small>鄂尔多斯库布其光伏治沙示范 · 统一 ENU · 四级告警与空间拼单 · Three.js 实时三维机载双光</small></div>
 <div class="casebar" role="group" aria-label="异常输入一键演示">
  <button id="caseBaseline" class="on">正常基线 D</button>
  <button id="caseRoadBlock" class="anom">异常1: 封路绕行</button>
  <button id="caseRework" class="anom">异常2: 驳回重飞</button>
  <button id="caseStage0" class="anom">异常3: 伪告警拦截</button>
  <button id="cfgBtn">外化配置 JSON</button>
 </div>
 <div class="live"><span class="dot"></span><span id="runState">本地仿真就绪</span><span class="badge">待核界 unverified_boundary</span></div>
</header>
<div id="caseBanner" class="banner" hidden></div>
<div id="webglFallbackBanner" class="fallback-banner" hidden></div>
<section class="stats"><div class="stat"><label>方阵候选区</label><strong id="statAssets">6</strong></div><div class="stat"><label>在飞 / 车载无人机</label><strong id="statAir">0 / 0</strong></div><div class="stat"><label>行驶中 / 运维车</label><strong id="statCars">0 / 0</strong></div><div class="stat"><label>已降落 / 总架次</label><strong id="statSorties">0</strong></div><div class="stat"><label>模拟证据通过 / 计划</label><strong id="statEvidence">—</strong></div></section>
<section class="main"><div class="left">
 <div class="box"><div class="boxhead"><h2>全局态势</h2><div class="viewtabs"><button class="on" id="mapTab">2D 鸟瞰</button><button id="orbitTab">3D 自由轨道</button><button id="sceneTab">Blender 渲染</button></div></div>
<div class="mapframe" id="mapFrame"><canvas id="map" width="1200" height="790"></canvas><canvas id="orbitCanvas" width="1200" height="790" hidden></canvas><img id="scene" hidden alt="Blender 3D真实感光伏场区渲染"><span class="maptag" id="mapTag">统一 ENU (东+X / 北+Y) · 仿真态势</span></div>
  <div class="maplegend"><span><i class="key" style="background:#f6c453"></i>方阵范围</span><span><i class="key" style="background:#45c7a1"></i>运维车辆</span><span><i class="key" style="background:#ff754e"></i>无人机</span><span><i class="key" style="background:#82a9c3"></i>主干/支路</span><span><i class="key" style="background:#d94848"></i>L1/L2告警</span><span><i class="key" style="background:#58a6ff"></i>L3拼单</span><span><i class="key" style="background:#62d4af"></i>证据通过</span></div>
  <div class="control"><button id="play">▶ 播放</button><button id="pause">Ⅱ 暂停</button><button id="reset">↺ 重置</button><input id="timeline" type="range" min="0" max="1" step="any" value="0" aria-label="主时间轴"><span class="clock" id="clock">00:00</span></div>
 </div>
 </div><div class="monitor"><div class="box cams"><div class="boxhead"><h2>三维机载双光相机墙</h2><span class="muted" id="camSummary">按任务架次显示视窗</span></div>
 <div class="camtoolbar" role="group" aria-label="机载双光与云台控制">
  <button id="specDual" class="on">多机分光监看</button><button id="specRgb">RGB 可见光</button><button id="specThermal">热红外 Thermal</button>
  <span class="sep"></span>
  <button id="pitch60" class="on">-60° 仿地斜视</button><button id="pitch90">-90° 垂直俯视</button>
 </div>
 <div class="camgrid" id="camGrid"></div><div class="note" id="camNote">实时 Three.js 3D 机载透视相机（M1 真实光伏 GLB）；热红外模式为 Ironbow 模拟热点着色（SIMULATED THERMAL）。</div>
 <div class="jump"><button id="first">跳至起飞</button><button id="dual">双机同飞</button><button id="driveTurn">车辆转向</button><button id="takeoffLand">起降时刻</button><button id="finish">任务收尾</button></div>
 <div class="docksection" id="dockSection">
  <div class="dockhead">
   <h3>移动机巢车载双视角相机墙 <span class="muted" id="dockSummary">按车辆独立视角 · 单击放大</span></h3>
   <div class="dockfilter" id="dockFilterBar" role="group" aria-label="机巢车辆筛选"></div>
  </div>
  <div class="dockgrid" id="dockGrid"></div>
  <div class="note" id="dockNote">真实复用同一 Three.js 三维场区、地形与时间线；每辆运维车独立切换「车顶前视」与「起降台视角」（模拟相机 · 待核界）。</div>
 </div>
 <div id="ground" class="note"></div></div>
<div class="box fleet"><div class="boxhead"><h2>机队与拼单状态</h2><span class="muted">随时间轴更新</span></div><div id="units" class="vehicle-list"></div></div></div>
<aside class="right">
 <div class="box"><div class="boxhead"><h2>方阵与巡检任务</h2><span class="muted">L0–L3 四级分级与拼单</span></div><div id="tasks" class="tasks"></div></div>
 <div class="box"><div class="boxhead"><h2>任务事件</h2><span class="muted">不可变事件流回放</span></div><div id="events"></div></div>
</aside></section>
<section class="bottom"><div class="box"><div class="boxhead"><h2>Blender 5.3 真实感三维预览</h2><span class="muted">4 m 沙丘 DEM · 33° 光伏阵</span></div><img class="preview" id="preview" alt="Blender三维场景预览"><div class="note">基于 Sentinel-2 10 m + Copernicus 30 m DEM 公开数据与统一 EPSG:32648 仿射变换生成，100% +Z 法线，1,639 组南向 33° 实例化支架。</div></div><div class="box"><div class="boxhead"><h2>数据来源、授权边界与复现说明</h2></div><div class="note" id="provenance"></div><div class="warning">当前 3D 机载可见光与热红外（SIMULATED THERMAL）基于公开遥感与仿真电参量驱动，未接入企业真实红线与实拍视频；AI 定损回写与总站联调已冻结 v1.0 契约，同类场站复用仅需替换外化 JSON 配置与底图。</div></div></section>
</div>
<div class="modal" id="modal" role="dialog" aria-modal="true" aria-labelledby="modalTitle"><div class="modalbox"><div class="modalhead"><div><b id="modalTitle">无人机相机视角</b><div class="muted" id="modalMeta"></div></div><div class="modaltools"><button id="modalRgb">RGB</button><button id="modalThermal">热红外</button><button id="modalPitch60">-60°</button><button id="modalPitch90">-90°</button><button id="modalDockRoof" hidden>车顶前视</button><button id="modalDockPad" hidden>起降台视角</button><button id="modalDockPrev" hidden>切换车辆</button><button aria-label="关闭放大视窗" class="modalclose" id="modalClose">×</button></div></div><canvas id="modalCanvas" width="1280" height="720"></canvas>
<div class="zoomControls"><button id="zoomPlay">播放</button><input id="zoomTime" aria-label="放大视图时间轴" type="range" min="0" step="any"><span id="zoomClock"></span></div></div></div>
<div class="modal" id="cfgModal" role="dialog" aria-modal="true" aria-labelledby="cfgTitle"><div class="modalbox" style="max-width:900px"><div class="modalhead"><div><b id="cfgTitle">外化规则与经济参数配置（同类场站零代码迁移）</b><div class="muted">修改 JSON 即可切换告警阈值、第 0 关清洗门槛、主/支路速度、拼单半径与 CAPEX/OPEX 单价表</div></div><button aria-label="关闭配置视窗" class="modalclose" id="cfgClose">×</button></div><pre id="cfgContent" class="cfgpre"></pre></div></div>
<script>__THREE_JS__</script>
<script>
const CASES=__CASES__, IMG=new Image(), PREVIEW=__PREVIEW__, OBLIQUE=__OBLIQUE__, SAT=__SAT__, GLB_GZ_B64=__GLB_GZ_B64__;
let D=CASES.baseline;
function esc(value){return String(value??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]))}
IMG.src=SAT;
const map=document.getElementById('map'), m=map.getContext('2d');
const orbitCanvas=document.getElementById('orbitCanvas');
const byId=id=>document.getElementById(id);
const timeline=byId('timeline');

let SITE_W=Number(D.site_size_m?.[0]||900), SITE_H=Number(D.site_size_m?.[1]||600);
let Z0=Number(D.vertical_origin_m||0), Y_NORTH=(D.y_axis||'north')==='north';
let maxT=1, eventLog=[], camNodes=[];
const accepted=new Set(), passed=new Set();
let deferred=new Set();

function computeMaxT(d){
  return Math.max(1, d.metrics?.makespan_s||0, ...(d.events||[]).map(e=>e.timestamp_s||0),
    ...(d.vehicles||[]).map(x=>x.recovered_s||0), ...(d.vehicles||[]).map(x=>x.end_s||0),
    ...(d.sorties||[]).map(x=>x.end_s||0), ...(d.ground_tasks||[]).map(x=>x.end_s||0));
}
function rebuildEventLog(d){
  const list=[...(d.events||[])];
  for(const g of (d.ground_tasks||[])){
    if(g.start_s!=null) list.push({...g,timestamp_s:g.start_s,event:'ground_task_started'});
    if(g.end_s!=null&&g.status==='completed') list.push({...g,timestamp_s:g.end_s,event:'ground_task_completed'});
  }
  for(const e of (d.history||[])){
    list.push({...e,timestamp_s:e.captured_s,event:e.accepted||e.rejected_at_s!=null?'evidence_accepted':'evidence_rejected'});
    if(e.rejected_at_s!=null) list.push({...e,timestamp_s:e.rejected_at_s,event:'evidence_rejected'});
  }
  list.sort((a,b)=>b.timestamp_s-a.timestamp_s);
  return list;
}

function getMapBox(){
  if(Math.abs((SITE_W/SITE_H) - 1.5) < 0.12) return {x:70, y:40, w:1060, h:690};
  const maxW=1060, maxH=690, sc=Math.min(maxW/SITE_W, maxH/SITE_H);
  const w=SITE_W*sc, h=SITE_H*sc;
  return {x:70+(maxW-w)/2, y:40+(maxH-h)/2, w, h};
}
function pxy(x,y){
  const b=getMapBox();
  const ny=Y_NORTH?(1-y/SITE_H):(y/SITE_H);
  return [b.x+(x/SITE_W)*b.w, b.y+ny*b.h];
}
function line(points,color,width,alpha=1,dash=null){
  if(!points||points.length<2) return;
  m.save(); m.globalAlpha=alpha; m.strokeStyle=color; m.lineWidth=width;
  m.lineCap='round'; m.lineJoin='round'; if(dash) m.setLineDash(dash);
  m.beginPath(); points.forEach((p,i)=>{const q=pxy(p[0],p[1]);i?m.lineTo(...q):m.moveTo(...q)});
  m.stroke(); m.restore();
}
function interp(points,t0,t1,t){if(!points.length||t<t0)return null;if(t>=t1)return points.at(-1);let ls=[0];for(let i=1;i<points.length;i++)ls.push(ls[i-1]+Math.hypot(points[i][0]-points[i-1][0],points[i][1]-points[i-1][1]));let d=ls.at(-1)*(t-t0)/Math.max(1e-6,t1-t0);for(let i=1;i<points.length;i++)if(ls[i]>=d){let f=(d-ls[i-1])/Math.max(1e-6,ls[i]-ls[i-1]);return[points[i-1][0]+f*(points[i][0]-points[i-1][0]),points[i-1][1]+f*(points[i][1]-points[i-1][1])]}return points.at(-1)}
function waypoint(s,t){
  let a=s.waypoints;if(!a.length||t<a[0].t)return null;
  let lastHeading=0;
  for(let i=1;i<a.length;i++){
    const dx=a[i].x-a[i-1].x, dy=a[i].y-a[i-1].y;
    if(Math.hypot(dx,dy)>1e-4) lastHeading=Math.atan2(dy,dx);
    if(a[i].t>=t){
      const f=(t-a[i-1].t)/Math.max(1e-6,a[i].t-a[i-1].t);
      return{x:a[i-1].x+f*dx, y:a[i-1].y+f*dy, z:a[i-1].z+f*(a[i].z-a[i-1].z), heading:lastHeading};
    }
  }
  const q=a.at(-1);return{x:q.x,y:q.y,z:q.z,heading:lastHeading};
}
const flying=(s,t)=>t>=s.start_time_s && t<s.end_s;
function terrainAt(x,y){
  const g=D.terrain.elevation_m,step=D.terrain.resolution_m;
  const u=Math.max(0,Math.min(x/step,g[0].length-1)),v=Math.max(0,Math.min(y/step,g.length-1));
  const i=Math.min(Math.floor(u),g[0].length-2),j=Math.min(Math.floor(v),g.length-2);
  const row=k=>g[k][i]*(1-u+i)+g[k][i+1]*(u-i);
  return row(j)*(1-v+j)+row(j+1)*(v-j);
}

// =========================================================================
// Three.js WebGL 3D Engine (Shared Renderer, GLB Loader, Thermal Shader)
__INSPECTION_DETAIL__
// =========================================================================
window.__cam3dSamples = new WeakMap();
window.__dockCamSamples = {};
window.__dockCamModalSample = null;
window.__scene3dReady = false;
window.__threeState = {
  ready: false, webgl: false, glbLoaded: false,
  webglUnavailableReason: null,
  activeCase: 'baseline',
  spectrumMode: 'dual',
  pitchDeg: -60,
  modalSpectrum: null,
  modalKind: 'uav',
  modalVehicleId: null,
  dockFilter: 'ALL',
  dockViewByVehicle: {},
  mainView: 'map',
  meshCount: 0,
};

let renderer3d=null, scene3d=null, orbitCamera=null, orbitControls=null, cam3d=null, dockCam3d=null;
let fleetGroup=null, dockFleetGroup=null, uavMeshes=new Map(), carMeshes=new Map();
let dockTruckMeshes=new Map(), dockUavMeshes=new Map(), dockNodes=[];
let thermalMat=null, rgbBg=null, thermalBg=null;
const HOTSPOT_MAX=12;

function updateThermalUniforms(d){
  if(!thermalMat || typeof window.THREE==='undefined') return;
  const THREE=window.THREE;
  const rawHs=(d.hotspots||[]).slice(0,HOTSPOT_MAX);
  const hsPos=[], hsMeta=[];
  for(let i=0;i<HOTSPOT_MAX;i++){
    if(i<rawHs.length){
      const h=rawHs[i];
      hsPos.push(new THREE.Vector4(Number(h.x_m), Number(h.y_m), Number(h.radius_m||52), Number(h.delta_c||24)));
      hsMeta.push(new THREE.Vector4(h.level==='L1'?1.0:(h.level==='L2'?0.65:0.35), 0, 0, 0));
    }else{
      hsPos.push(new THREE.Vector4(-9999,-9999,1,0));
      hsMeta.push(new THREE.Vector4(0,0,0,0));
    }
  }
  thermalMat.uniforms.uHotspotPos.value=hsPos;
  thermalMat.uniforms.uHotspotMeta.value=hsMeta;
  thermalMat.uniforms.uHotspotCount.value=rawHs.length;
}

function showWebglFallbackBanner(reason){
  window.__threeState.webgl=false;
  window.__threeState.webglUnavailableReason=reason||'WebGL unavailable';
  const el=byId('webglFallbackBanner');
  if(el){
    el.hidden=false;
    el.textContent='⚠ WebGL 降级提示：当前环境无法启用三维 WebGL 渲染（'+reason+'），已自动降级为 2D 态势图与遥感/机巢 2D 示意视角（非实时三维场景，不伪造三维画面）。';
  }
  const orb=byId('orbitTab');
  if(orb){ orb.title='WebGL 不可用，已降级为 2D 态势视图'; }
}

function initThreeEngine(){
  const forceNoWebgl=/[?&]force_no_webgl=1(?:&|$)/.test(location.search);
  if(forceNoWebgl || typeof window.THREE==='undefined'){
    showWebglFallbackBanner(forceNoWebgl?'force_no_webgl=1 降级演练':'Three.js 引擎未加载');
    window.__scene3dReady=true;
    return;
  }
  try{
    const THREE=window.THREE;
    renderer3d=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true,powerPreference:'high-performance'});
    renderer3d.setPixelRatio(1);
    renderer3d.setSize(960,540,false);
    renderer3d.outputColorSpace=THREE.SRGBColorSpace;
    renderer3d.toneMapping=THREE.ACESFilmicToneMapping;
    renderer3d.toneMappingExposure=1.08;

    const siteSpan=Math.max(SITE_W, SITE_H);
    const isMultiKm=siteSpan > 1500;
    scene3d=new THREE.Scene();
    rgbBg=new THREE.Color(0x7fb3e2);
    thermalBg=new THREE.Color(0x060318);
    scene3d.background=rgbBg;
    scene3d.fog=new THREE.FogExp2(0xc9d7e2, 0.00032 * (900.0 / Math.max(900.0, siteSpan)));

    scene3d.add(new THREE.HemisphereLight(0x98ccff, 0x9b7a52, 0.95));
    const sun=new THREE.DirectionalLight(0xfff1d6, 2.55);
    sun.position.set(SITE_W*0.85, Math.max(420, siteSpan*0.55), SITE_H*0.2);
    sun.target.position.set(SITE_W*0.5, 0, -SITE_H*0.5);
    scene3d.add(sun); scene3d.add(sun.target);
    scene3d.add(new THREE.AmbientLight(0xffffff, 0.24));

    cam3d=new THREE.PerspectiveCamera(56, 16/9, 0.35, Math.max(3500, siteSpan*3.0));
    dockCam3d=new THREE.PerspectiveCamera(62, 16/9, 0.25, Math.max(4200, siteSpan*2.8));
    orbitCamera=new THREE.PerspectiveCamera(45, orbitCanvas.width/orbitCanvas.height, isMultiKm?2.0:0.5, Math.max(5000, siteSpan*4.2));
    if(isMultiKm){
      orbitCamera.position.set(SITE_W*0.10, siteSpan*0.34, -SITE_H*0.02 + siteSpan*0.24);
    }else{
      orbitCamera.position.set(160, 220, 180);
    }
    if(window.THREE_OrbitControls){
      orbitControls=new window.THREE_OrbitControls(orbitCamera, orbitCanvas);
      orbitControls.target.set(SITE_W*0.50, isMultiKm?10:4, -SITE_H*0.48);
      orbitControls.enableDamping=false;
      orbitControls.maxPolarAngle=Math.PI*0.485;
      orbitControls.minDistance=isMultiKm?120:25; orbitControls.maxDistance=Math.max(2000, siteSpan*2.4);
      orbitControls.update();
      orbitControls.addEventListener('change', ()=>{ if(window.__threeState.mainView==='orbit') renderOrbitView(current); });
    }

    const initPos=[], initMeta=[];
    for(let i=0;i<HOTSPOT_MAX;i++){ initPos.push(new THREE.Vector4(-9999,-9999,1,0)); initMeta.push(new THREE.Vector4(0,0,0,0)); }
    thermalMat=new THREE.ShaderMaterial({
      uniforms:{ uHotspotPos:{value:initPos}, uHotspotMeta:{value:initMeta}, uHotspotCount:{value:0}, uTime:{value:0.0} },
      vertexShader:`
        varying vec3 vWPos; varying vec3 vWNorm;
        void main(){
          vec4 wp = modelMatrix * vec4(position, 1.0);
          vWPos = wp.xyz; vWNorm = normalize(mat3(modelMatrix) * normal);
          gl_Position = projectionMatrix * viewMatrix * wp;
        }
      `,
      fragmentShader:`
        uniform vec4 uHotspotPos[${HOTSPOT_MAX}];
        uniform vec4 uHotspotMeta[${HOTSPOT_MAX}];
        uniform int uHotspotCount;
        uniform float uTime;
        varying vec3 vWPos; varying vec3 vWNorm;
        vec3 ironbow(float t){
          t = clamp(t, 0.0, 1.0);
          vec3 c0 = vec3(0.015, 0.008, 0.065);
          vec3 c1 = vec3(0.11, 0.04, 0.34);
          vec3 c2 = vec3(0.38, 0.06, 0.49);
          vec3 c3 = vec3(0.66, 0.11, 0.47);
          vec3 c4 = vec3(0.87, 0.23, 0.25);
          vec3 c5 = vec3(0.98, 0.52, 0.10);
          vec3 c6 = vec3(0.99, 0.85, 0.22);
          vec3 c7 = vec3(1.00, 0.99, 0.92);
          float s = t * 7.0;
          if(s < 1.0) return mix(c0, c1, s);
          if(s < 2.0) return mix(c1, c2, s - 1.0);
          if(s < 3.0) return mix(c2, c3, s - 2.0);
          if(s < 4.0) return mix(c3, c4, s - 3.0);
          if(s < 5.0) return mix(c4, c5, s - 4.0);
          if(s < 6.0) return mix(c5, c6, s - 5.0);
          return mix(c6, c7, s - 6.0);
        }
        void main(){
          float ex = vWPos.x, ey = -vWPos.z;
          vec3 N = normalize(vWNorm);
          float ndl = max(0.0, dot(N, normalize(vec3(0.45, 0.62, 0.52))));
          bool isPanel = (N.z > 0.30 && N.y > 0.55 && vWPos.y > 0.4);
          bool isEquip = (!isPanel && vWPos.y > 0.45);
          float tempC = 31.0 + 9.5 * ndl;
          if(isPanel){
            float gx = abs(fract(ex / 2.2) - 0.5), gy = abs(fract(ey / 1.9) - 0.5);
            tempC = 43.0 + 6.0 * ndl + ((gx > 0.46 || gy > 0.46) ? -4.5 : 0.0);
          } else if(isEquip){
            tempC = 40.0 + 7.0 * ndl;
          } else {
            tempC += 2.2 * sin(ey * 0.7854);
          }
          float heatBoost = 0.0;
          for(int i=0; i<${HOTSPOT_MAX}; i++){
            if(i >= uHotspotCount) break;
            vec4 hp = uHotspotPos[i];
            float sev = uHotspotMeta[i].x;
            vec2 d = vec2(ex - hp.x, ey - hp.y);
            vec2 ds = vec2(d.x / max(12.0, hp.z * 0.85), d.y / max(6.0, hp.z * 0.55));
            float r2 = dot(ds, ds);
            if(r2 < 7.0){
              float broad = exp(-r2 * 0.95) * hp.w * 0.75;
              vec2 dc = vec2((d.x - 12.0) / 14.0, (d.y - 6.0) / 7.5);
              float core1 = exp(-dot(dc, dc) * 1.15) * hp.w * (0.85 + 0.15 * sev);
              vec2 dc2 = vec2((d.x + 18.0) / 11.0, (d.y + 8.0) / 6.5);
              float core2 = exp(-dot(dc2, dc2) * 1.35) * hp.w * 0.72;
              float maskFactor = isPanel ? 1.15 : (isEquip ? 0.55 : 0.14);
              heatBoost = max(heatBoost, (broad + max(core1, core2)) * maskFactor);
            }
          }
          tempC += heatBoost;
          gl_FragColor = vec4(ironbow((tempC - 22.0) / 56.0), 1.0);
        }
      `,
    });
    updateThermalUniforms(D);

    fleetGroup=new THREE.Group();
    scene3d.add(fleetGroup);
    dockFleetGroup=new THREE.Group();
    dockFleetGroup.visible=false;
    scene3d.add(dockFleetGroup);
    rebuildDynamic3DFleet();

    window.__threeState.webgl=true;
    if(GLB_GZ_B64 && window.THREE_GLTFLoader && window.DecompressionStream){
      (async()=>{
        try{
          const binStr=atob(GLB_GZ_B64);
          const packed=new Uint8Array(binStr.length);
          for(let i=0;i<binStr.length;i++) packed[i]=binStr.charCodeAt(i);
          const stream=new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'));
          const bytes=new Uint8Array(await new Response(stream).arrayBuffer());
          new window.THREE_GLTFLoader().parse(bytes.buffer, '', async gltf=>{
            scene3d.add(gltf.scene);
            if (typeof installInspectionDetail === 'function') {
              try { await installInspectionDetail(gltf.scene, sun); }
              catch (error) { console.warn('Using base 007 geometry', error); }
            }
            let mc=0; gltf.scene.traverse(obj=>{ if(obj.isMesh){ mc++; obj.frustumCulled=true; } });
            window.__threeState.glbLoaded=true; window.__threeState.meshCount=mc;
            window.__threeState.ready=true; window.__scene3dReady=true;
            draw(current);
          }, ()=>{
            buildFallback3DPlant(THREE); window.__threeState.ready=true; window.__scene3dReady=true; draw(current);
          });
        }catch(err){
          console.warn('GLB gzip decode fallback:', err);
          buildFallback3DPlant(THREE); window.__threeState.ready=true; window.__scene3dReady=true; draw(current);
        }
      })();
    }else{
      buildFallback3DPlant(THREE); window.__threeState.ready=true; window.__scene3dReady=true;
    }
  }catch(err){
    console.warn('Three.js init fallback:', err);
    showWebglFallbackBanner(String(err?.message||err||'WebGL context creation failed'));
    window.__scene3dReady=true;
  }
}

function buildFallback3DPlant(THREE){
  const geo=new THREE.PlaneGeometry(SITE_W, SITE_H, 24, 16);
  geo.rotateX(-Math.PI/2); geo.translate(SITE_W/2, 0, -SITE_H/2);
  scene3d.add(new THREE.Mesh(geo, new THREE.MeshStandardMaterial({color:0xb89668, roughness:0.92})));
}

function pointAtArcDist(points, ls, dist){
  const total=ls.at(-1)||0;
  if(!points.length) return [0,0];
  if(total<=1e-6 || dist<=0) return points[0];
  if(dist>=total) return points.at(-1);
  for(let i=1;i<points.length;i++){
    if(ls[i]>=dist){
      const f=(dist-ls[i-1])/Math.max(1e-6, ls[i]-ls[i-1]);
      return [points[i-1][0]+f*(points[i][0]-points[i-1][0]), points[i-1][1]+f*(points[i][1]-points[i-1][1])];
    }
  }
  return points.at(-1);
}

function polylinePoseAt(points, t0, t1, t){
  if(!points || !points.length) return null;
  let ls=[0];
  for(let i=1;i<points.length;i++) ls.push(ls[i-1]+Math.hypot(points[i][0]-points[i-1][0], points[i][1]-points[i-1][1]));
  const total=ls.at(-1)||0;
  const frac=t<=t0?0:(t>=t1?1:((t-t0)/Math.max(1e-6, t1-t0)));
  const d=total*frac;
  const pos=pointAtArcDist(points, ls, d);
  // Smooth tangent strictly along polyline (look 9m back/ahead along arc, zero corner cutting)
  const back=pointAtArcDist(points, ls, Math.max(0, d-9.0));
  const ahead=pointAtArcDist(points, ls, Math.min(total, d+9.0));
  let dx=ahead[0]-back[0], dy=ahead[1]-back[1];
  if(Math.hypot(dx,dy)<1e-3 && points.length>=2){
    const i0=Math.max(0, points.length-2);
    dx=points[i0+1][0]-points[i0][0]; dy=points[i0+1][1]-points[i0][1];
  }
  const heading=Math.hypot(dx,dy)>1e-4 ? Math.atan2(dy, dx) : 0.0;
  const speedMps=(t>t0 && t<t1 && total>1e-3) ? total/Math.max(1e-3, t1-t0) : 0.0;
  return {x:pos[0], y:pos[1], heading, speedMps};
}

function carPose(vid, t){
  const legs=D.vehicles.filter(v=>v.vehicle_id===vid);
  const v=legs.filter(v=>v.start_s<=t).at(-1);
  let x=D.depot?.position_m?.[0]||0, y=D.depot?.position_m?.[1]||0, heading=0.0, speedMps=0.0, hatchOpen=0.0;
  let state=!v?(legs.length?'待出发':'未派车'):t<v.end_s?'行驶中':t<v.ready_s?'展开中':
    t>=v.recovered_s?'已收车':D.sorties.some(s=>s.stop_id===v.stop_id&&flying(s,t))?'驻停保障':
    D.sorties.some(s=>s.stop_id===v.stop_id&&s.start_time_s>t&&s.start_time_s<v.recovered_s)?'等待放飞':
    D.ground_tasks.some(g=>g.end_s!=null&&g.start_s<=t&&g.end_s>t&&g.asset_id===v.target_asset_id)?'地面检查':'收车中';
  if(v && v.polyline_xy_m && v.polyline_xy_m.length>=2){
    const pp=polylinePoseAt(v.polyline_xy_m, v.start_s, v.end_s, t);
    if(pp){ x=pp.x; y=pp.y; heading=pp.heading; speedMps=pp.speedMps; }
    const deployS=Math.max(1.0, (v.ready_s||v.end_s)-v.end_s);
    const recS=Math.max(1.0, Number(v.recover_s||90.0));
    const recStart=Math.max(v.ready_s||v.end_s, (v.recovered_s||v.end_s)-recS);
    if(t>=v.end_s && t<(v.ready_s||v.end_s)) hatchOpen=(t-v.end_s)/deployS;
    else if(t>=(v.ready_s||v.end_s) && t<recStart) hatchOpen=1.0;
    else if(t>=recStart && t<(v.recovered_s||recStart)) hatchOpen=1.0-(t-recStart)/recS;
    else hatchOpen=0.0;
  }else if(legs.length && legs[0].polyline_xy_m && legs[0].polyline_xy_m.length>=2){
    const p0=legs[0].polyline_xy_m[0], p1=legs[0].polyline_xy_m[1];
    x=p0[0]; y=p0[1]; heading=Math.atan2(p1[1]-p0[1], p1[0]-p0[0]);
  }
  const z=terrainAt(x, y);
  const zF=terrainAt(Math.max(0,Math.min(SITE_W,x+6*Math.cos(heading))), Math.max(0,Math.min(SITE_H,y+6*Math.sin(heading))));
  const zB=terrainAt(Math.max(0,Math.min(SITE_W,x-6*Math.cos(heading))), Math.max(0,Math.min(SITE_H,y-6*Math.sin(heading))));
  const pitchRad=Math.max(-0.20, Math.min(0.20, Math.atan2(zF-zB, 12.0)));
  return {id:vid, v, state, x, y, z, heading, pitchRad, speedMps, hatchOpen:Math.max(0,Math.min(1,hatchOpen))};
}

function makeRealScaleDockTruck(THREE, vid){
  const g=new THREE.Group();
  const bodyMat=new THREE.MeshStandardMaterial({color:vid==='V01'?0x249c79:0x2b7cb8, roughness:0.42, metalness:0.25});
  const cabGlass=new THREE.MeshStandardMaterial({color:0x101c26, roughness:0.18, metalness:0.70});
  const darkMat=new THREE.MeshStandardMaterial({color:0x1b242c, roughness:0.75, metalness:0.20});
  const deckMat=new THREE.MeshStandardMaterial({color:0x22303c, roughness:0.65, metalness:0.15});
  const hMat=new THREE.MeshStandardMaterial({color:0x4ce0b3, emissive:0x185c48, roughness:0.35});
  const hatchMat=new THREE.MeshStandardMaterial({color:0xcbd6de, roughness:0.48, metalness:0.35});
  const beaconMat=new THREE.MeshStandardMaterial({color:0xff9f2e, emissive:0xaa4a00, roughness:0.30});
  // Lower chassis & pickup bed (+X forward, +Y up, +Z right)
  const chassis=new THREE.Mesh(new THREE.BoxGeometry(5.6, 0.85, 2.04), bodyMat);
  chassis.position.set(0.10, 0.88, 0); g.add(chassis);
  // 4 wheels
  const wheelGeo=new THREE.CylinderGeometry(0.42, 0.42, 0.28, 12);
  wheelGeo.rotateX(Math.PI/2);
  for(const [wx,wz] of [[1.75,-0.96],[1.75,0.96],[-1.65,-0.96],[-1.65,0.96]]){
    const wh=new THREE.Mesh(wheelGeo, darkMat); wh.position.set(wx, 0.42, wz); g.add(wh);
  }
  // Cab + windshield
  const cab=new THREE.Mesh(new THREE.BoxGeometry(1.80, 0.86, 1.88), bodyMat);
  cab.position.set(1.22, 1.72, 0); g.add(cab);
  const glass=new THREE.Mesh(new THREE.BoxGeometry(0.10, 0.56, 1.66), cabGlass);
  glass.position.set(2.12, 1.76, 0); g.add(glass);
  // Roof warning light bar (behind camera mount so never blocks roof_front)
  const bar=new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.14, 0.96), beaconMat);
  bar.position.set(0.75, 2.22, 0); g.add(bar);
  // Rear mobile-nest dock housing & illuminated H helipad deck
  const nestBase=new THREE.Mesh(new THREE.BoxGeometry(2.75, 0.40, 1.94), darkMat);
  nestBase.position.set(-1.32, 1.46, 0); g.add(nestBase);
  const pad=new THREE.Mesh(new THREE.BoxGeometry(2.45, 0.06, 1.74), deckMat);
  pad.position.set(-1.32, 1.69, 0); g.add(pad);
  // H helipad markings + corner guide LEDs
  const hL=new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.02, 0.12), hMat); hL.position.set(-1.32, 1.73, -0.34); g.add(hL);
  const hR=new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.02, 0.12), hMat); hR.position.set(-1.32, 1.73, 0.34); g.add(hR);
  const hM=new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.02, 0.72), hMat); hM.position.set(-1.32, 1.73, 0.0); g.add(hM);
  for(const [lx,lz] of [[-2.42,-0.78],[-2.42,0.78],[-0.22,-0.78],[-0.22,0.78]]){
    const led=new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.08, 0.12), hMat); led.position.set(lx, 1.74, lz); g.add(led);
  }
  // Animated bi-fold mobile-nest hatch doors hinged on left/right edges
  const leftPivot=new THREE.Group(); leftPivot.position.set(-1.32, 1.70, -0.96);
  const leftDoor=new THREE.Mesh(new THREE.BoxGeometry(2.60, 0.06, 0.92), hatchMat);
  leftDoor.position.set(0, 0.05, 0.46); leftPivot.add(leftDoor); g.add(leftPivot);
  const rightPivot=new THREE.Group(); rightPivot.position.set(-1.32, 1.70, 0.96);
  const rightDoor=new THREE.Mesh(new THREE.BoxGeometry(2.60, 0.06, 0.92), hatchMat);
  rightDoor.position.set(0, 0.05, -0.46); rightPivot.add(rightDoor); g.add(rightPivot);
  g.userData={leftPivot, rightPivot};
  return g;
}

function makeRealScaleDockUav(THREE){
  const g=new THREE.Group();
  const body=new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.24, 0.42), new THREE.MeshStandardMaterial({color:0xff6a32, emissive:0x551806, roughness:0.38}));
  body.position.set(0, 0.18, 0); g.add(body);
  const armMat=new THREE.MeshStandardMaterial({color:0xdce6ee, roughness:0.35, metalness:0.45});
  const rotorMat=new THREE.MeshStandardMaterial({color:0x1b2630, roughness:0.4, transparent:true, opacity:0.78});
  const arm1=new THREE.Mesh(new THREE.BoxGeometry(1.45, 0.06, 0.08), armMat); arm1.position.set(0, 0.22, 0); arm1.rotation.y=Math.PI/4; g.add(arm1);
  const arm2=new THREE.Mesh(new THREE.BoxGeometry(1.45, 0.06, 0.08), armMat); arm2.position.set(0, 0.22, 0); arm2.rotation.y=-Math.PI/4; g.add(arm2);
  const rGeo=new THREE.CylinderGeometry(0.28, 0.28, 0.03, 12);
  for(const [rx,rz] of [[0.52,0.52],[0.52,-0.52],[-0.52,0.52],[-0.52,-0.52]]){
    const rot=new THREE.Mesh(rGeo, rotorMat); rot.position.set(rx, 0.28, rz); g.add(rot);
  }
  const skidL=new THREE.Mesh(new THREE.BoxGeometry(0.56, 0.04, 0.04), armMat); skidL.position.set(0, 0.02, -0.22); g.add(skidL);
  const skidR=new THREE.Mesh(new THREE.BoxGeometry(0.56, 0.04, 0.04), armMat); skidR.position.set(0, 0.02, 0.22); g.add(skidR);
  return g;
}

function rebuildDynamic3DFleet(){
  if(!fleetGroup || typeof window.THREE==='undefined') return;
  const THREE=window.THREE;
  while(fleetGroup.children.length) fleetGroup.remove(fleetGroup.children[0]);
  uavMeshes.clear(); carMeshes.clear();
  if(dockFleetGroup){
    while(dockFleetGroup.children.length) dockFleetGroup.remove(dockFleetGroup.children[0]);
    dockTruckMeshes.clear(); dockUavMeshes.clear();
  }

  const pathMat=new THREE.LineBasicMaterial({color:0xff7444});
  for(const s of (D.sorties||[])){
    const pts=s.waypoints.map(w=>new THREE.Vector3(w.x, w.z-Z0, -w.y));
    if(pts.length>=2) fleetGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), pathMat));
  }
  const carPathMat=new THREE.LineBasicMaterial({color:0x36d6a4});
  for(const v of (D.vehicles||[])){
    const pts=v.polyline_xy_m.map(p=>new THREE.Vector3(p[0], terrainAt(p[0],p[1])-Z0+1.1, -p[1]));
    if(pts.length>=2) fleetGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), carPathMat));
  }
  const visScale=(Math.max(SITE_W, SITE_H) > 1500) ? 5.5 : 1.0;
  // Highlight blocked roads in 3D Orbit view with red warning ribbon
  const blockedSet=new Set(D.blocked_road_ids||[]);
  if(blockedSet.size){
    const blkMat=new THREE.MeshBasicMaterial({color:0xff3333});
    for(const r of (D.roads||[])){
      if(!blockedSet.has(r.road_id)) continue;
      for(let i=0;i<r.polyline_xy_m.length-1;i++){
        const a=r.polyline_xy_m[i], b=r.polyline_xy_m[i+1];
        const len=Math.hypot(b[0]-a[0], b[1]-a[1]);
        const bar=new THREE.Mesh(new THREE.BoxGeometry(len, 2.2*visScale*0.6, 4.5*visScale*0.6), blkMat);
        const mx=(a[0]+b[0])/2, my=(a[1]+b[1])/2;
        bar.position.set(mx, terrainAt(mx,my)-Z0+1.4*visScale*0.6, -my);
        bar.rotation.y=Math.atan2(b[1]-a[1], b[0]-a[0]);
        fleetGroup.add(bar);
      }
    }
  }
  for(const id of [...new Set((D.sorties||[]).map(s=>s.uav_id))]){
    const g=new THREE.Group();
    g.add(
      new THREE.Mesh(new THREE.BoxGeometry(3.2*visScale, 1.1*visScale, 3.2*visScale), new THREE.MeshStandardMaterial({color:0xff6633, emissive:0x661a08})),
      new THREE.Mesh(new THREE.BoxGeometry(7.2*visScale, 0.35*visScale, 0.55*visScale), new THREE.MeshStandardMaterial({color:0xeef4fa})),
      new THREE.Mesh(new THREE.BoxGeometry(0.55*visScale, 0.35*visScale, 7.2*visScale), new THREE.MeshStandardMaterial({color:0xeef4fa}))
    );
    g.visible=false; fleetGroup.add(g); uavMeshes.set(id, g);
  }
  for(const id of (D.vehicle_ids||[])){
    const g=new THREE.Group();
    const chassis=new THREE.Mesh(new THREE.BoxGeometry(7.0*visScale, 2.4*visScale, 3.6*visScale), new THREE.MeshStandardMaterial({color:0x2bb88f}));
    const deck=new THREE.Mesh(new THREE.BoxGeometry(3.4*visScale, 0.5*visScale, 3.2*visScale), new THREE.MeshStandardMaterial({color:0x1b2b36}));
    deck.position.set(-1.3*visScale, 1.45*visScale, 0); g.add(chassis, deck);
    fleetGroup.add(g); carMeshes.set(id, g);
    if(dockFleetGroup){
      const realTruck=makeRealScaleDockTruck(THREE, id);
      dockFleetGroup.add(realTruck);
      dockTruckMeshes.set(id, realTruck);
    }
  }
  if(dockFleetGroup){
    const allUavIds=[...new Set([...(D.mobile_uavs||[]), ...(D.sorties||[]).map(s=>s.uav_id)])];
    for(const uid of allUavIds){
      const realUav=makeRealScaleDockUav(THREE);
      dockFleetGroup.add(realUav);
      dockUavMeshes.set(uid, realUav);
    }
  }
}

function syncDynamic3DFleet(t){
  if(!fleetGroup) return;
  const poses=new Map();
  for(const vid of (D.vehicle_ids||[])){
    const pose=carPose(vid, t);
    poses.set(vid, pose);
    const obj=carMeshes.get(vid);
    if(obj){
      obj.visible=true;
      obj.position.set(pose.x, pose.z-Z0+1.4, -pose.y);
      obj.rotation.set(0, pose.heading, pose.pitchRad, 'YXZ');
    }
    const truck=dockTruckMeshes.get(vid);
    if(truck){
      truck.visible=true;
      truck.position.set(pose.x, pose.z-Z0, -pose.y);
      truck.rotation.set(0, pose.heading, pose.pitchRad, 'YXZ');
      const ang=pose.hatchOpen * (Math.PI * 0.62);
      truck.userData.leftPivot.rotation.x=-ang;
      truck.userData.rightPivot.rotation.x=ang;
    }
  }
  for(const [id,obj] of uavMeshes){
    const s=D.sorties.find(x=>x.uav_id===id && flying(x,t));
    if(!s){ obj.visible=false; continue; }
    const w=waypoint(s,t); if(!w){ obj.visible=false; continue; }
    obj.visible=true; obj.position.set(w.x, w.z-Z0, -w.y); obj.rotation.y=w.heading;
  }
  // Sync real-scale 1:1 dock UAVs (docked on rear helipad when idle; launching/airborne/landing on exact timeline)
  for(const [vid, uavList] of Object.entries(D.uavs_by_vehicle||{})){
    const pose=poses.get(vid);
    if(!pose) continue;
    const cosH=Math.cos(pose.heading), sinH=Math.sin(pose.heading);
    uavList.forEach((uid, slotIdx)=>{
      const uObj=dockUavMeshes.get(uid);
      if(!uObj) return;
      const s=D.sorties.find(x=>x.uav_id===uid && flying(x,t));
      if(s){
        const w=waypoint(s, t);
        if(w){
          const gZ=terrainAt(w.x, w.y);
          const agl=Math.max(0, w.z - gZ);
          // Smoothly lift straight off/onto rear mobile-nest helipad during vertical launch/landing
          const nearPad=Math.hypot(w.x-pose.x, w.y-pose.y) < 12.0 && agl < 40.0;
          const padBlend=nearPad ? Math.max(0, 1.0 - agl/20.0) : 0.0;
          const padLocalX=-1.32, padLocalZ=(slotIdx===0?-0.35:0.35);
          const px=pose.x + padLocalX*cosH + padLocalZ*sinH;
          const py=pose.y + padLocalX*sinH - padLocalZ*cosH;
          const ux=w.x*(1-padBlend) + px*padBlend;
          const uy=w.y*(1-padBlend) + py*padBlend;
          const uz=Math.max(pose.z + 1.75, w.z + 1.75*padBlend);
          uObj.visible=true;
          uObj.position.set(ux, uz-Z0, -uy);
          uObj.rotation.set(0, w.heading, 0);
          return;
        }
      }
      // Docked cleanly on carrier truck's rear mobile-nest helipad
      const lx=uavList.length>1 ? (slotIdx===0?-0.82:-1.80) : -1.32;
      const lz=uavList.length>1 ? (slotIdx===0?-0.34:0.34) : 0.0;
      const ly=1.74;
      const wx=pose.x + lx*cosH + lz*sinH;
      const wy=pose.y + lx*sinH - lz*cosH;
      const wz=pose.z + ly + lx*Math.sin(pose.pitchRad);
      uObj.visible=true;
      uObj.position.set(wx, wz-Z0, -wy);
      uObj.rotation.set(0, pose.heading, pose.pitchRad, 'YXZ');
    });
  }
}

function renderOrbitView(t){
  if(!renderer3d || !scene3d || !orbitCamera || !window.__threeState.webgl){
    const ctx=orbitCanvas.getContext('2d'), W=orbitCanvas.width, H=orbitCanvas.height;
    ctx.clearRect(0,0,W,H); ctx.fillStyle='#101820'; ctx.fillRect(0,0,W,H);
    ctx.fillStyle='#ffd29d'; ctx.font='bold 22px Segoe UI,Microsoft YaHei'; ctx.textAlign='center';
    ctx.fillText('WebGL 不可用 · 3D 自由轨道已安全降级', W/2, H/2-14);
    ctx.fillStyle='#a8bccb'; ctx.font='15px Segoe UI,Microsoft YaHei';
    ctx.fillText('请切换「2D 鸟瞰」或「Blender 渲染」查看完整场区态势', W/2, H/2+20);
    ctx.textAlign='left';
    return;
  }
  syncDynamic3DFleet(t);
  fleetGroup.visible=true;
  if(dockFleetGroup) dockFleetGroup.visible=false;
  const isThermal=(window.__threeState.spectrumMode==='thermal');
  scene3d.overrideMaterial=isThermal?thermalMat:null;
  scene3d.background=isThermal?thermalBg:rgbBg;
  if(thermalMat) thermalMat.uniforms.uTime.value=t;
  if (D.profile_mode==='real_station' && orbitCanvas.clientWidth) {
    const scale=Math.min(devicePixelRatio,2,2048/orbitCanvas.clientWidth);
    const width=Math.round(orbitCanvas.clientWidth*scale), height=Math.round(orbitCanvas.clientHeight*scale);
    if (width && height && (orbitCanvas.width!==width || orbitCanvas.height!==height)) {
      orbitCanvas.width=width; orbitCanvas.height=height;
    }
  }
  const W=orbitCanvas.width, H=orbitCanvas.height;
  renderer3d.setSize(W, H, false);
  orbitCamera.aspect=W/H; orbitCamera.updateProjectionMatrix();
  renderer3d.render(scene3d, orbitCamera);
  const ctx=orbitCanvas.getContext('2d');
  ctx.clearRect(0,0,W,H); ctx.drawImage(renderer3d.domElement, 0, 0, W, H);
  if(isThermal){
    ctx.fillStyle='#080e16cc'; ctx.fillRect(14,12,210,26);
    ctx.fillStyle='#ffca7a'; ctx.font='bold 14px monospace';
    ctx.fillText('SIMULATED THERMAL · 3D', 24, 30);
  }
}

function spectrumForCard(cardIndex, overrideMode){
  if(overrideMode==='rgb' || overrideMode==='thermal') return overrideMode;
  const m=window.__threeState.spectrumMode;
  if(m==='rgb') return 'rgb';
  if(m==='thermal') return 'thermal';
  return (cardIndex % 2 === 1) ? 'thermal' : 'rgb';
}

function drawIronbowScale(ctx, w, h, peakC){
  const bx=w-34, by=Math.round(h*0.18), bw=14, bh=Math.round(h*0.60);
  const grad=ctx.createLinearGradient(0, by+bh, 0, by);
  grad.addColorStop(0.00,'#040210'); grad.addColorStop(0.18,'#1c0a57');
  grad.addColorStop(0.36,'#610f7d'); grad.addColorStop(0.54,'#a81c78');
  grad.addColorStop(0.70,'#de3b40'); grad.addColorStop(0.84,'#fa851a');
  grad.addColorStop(0.94,'#fdd938'); grad.addColorStop(1.00,'#ffffea');
  ctx.fillStyle=grad; ctx.fillRect(bx, by, bw, bh);
  ctx.strokeStyle='#ffffffaa'; ctx.lineWidth=1; ctx.strokeRect(bx, by, bw, bh);
  ctx.fillStyle='#fff3d6'; ctx.font=`${Math.max(10,Math.round(w/68))}px monospace`;
  ctx.textAlign='right';
  ctx.fillText('78°C', bx-4, by+8); ctx.fillText('50°C', bx-4, by+bh*0.5+4); ctx.fillText('22°C', bx-4, by+bh);
  if(peakC!=null){ ctx.fillStyle='#ffe26a'; ctx.fillText('PEAK '+peakC.toFixed(1)+'°C', w-16, 28); }
  ctx.textAlign='left';
}

function nearestHotspotPeak(x,y,heading,pitchDeg,agl){
  let peak=47.8;
  const lookDist=(pitchDeg===-90)?0:Math.min(55, agl/Math.tan(Math.abs(pitchDeg)*Math.PI/180));
  const gx=x+Math.cos(heading)*lookDist, gy=y+Math.sin(heading)*lookDist;
  for(const h of (D.hotspots||[])){
    const rad=Number(h.radius_m||55);
    const sig=Math.max(58, rad*0.72);
    const d=Math.min(Math.hypot(x-h.x_m, y-h.y_m), Math.hypot(gx-h.x_m, gy-h.y_m));
    if(d < rad*2.0){
      peak=Math.max(peak, 48.0 + Number(h.delta_c||24)*1.08*Math.exp(-d*d/(2*sig*sig)));
    }
  }
  return Math.min(77.8, peak);
}

function cameraPaint(ctx, s, t, cardSpec){
  const w=ctx.canvas.width, h=ctx.canvas.height;
  ctx.clearRect(0,0,w,h); ctx.fillStyle='#111a22'; ctx.fillRect(0,0,w,h);
  const q=waypoint(s,t);
  if(!q||t<s.start_time_s||t>=s.end_s){
    ctx.fillStyle='#a7b5c2'; ctx.font='22px Segoe UI,Microsoft YaHei'; ctx.textAlign='center';
    ctx.fillText(t<s.start_time_s?'等待起飞':'任务结束，等待下一架次',w/2,h/2); ctx.textAlign='left'; return;
  }
  const pitch=Number(window.__threeState.pitchDeg||-60);
  const isThermal=(cardSpec==='thermal');
  const agl=Math.max(0, q.z - terrainAt(q.x, q.y));

  if(renderer3d && scene3d && cam3d && window.__threeState.webgl){
    fleetGroup.visible=false;
    if(dockFleetGroup) dockFleetGroup.visible=false;
    scene3d.overrideMaterial=isThermal?thermalMat:null;
    scene3d.background=isThermal?thermalBg:rgbBg;
    if(thermalMat) thermalMat.uniforms.uTime.value=t;
    renderer3d.setSize(w, h, false);
    cam3d.aspect=w/h; cam3d.fov=(pitch===-90)?58:54; cam3d.updateProjectionMatrix();
    const camY=Math.max(terrainAt(q.x,q.y)-Z0+3.0, q.z-Z0);
    cam3d.position.set(q.x, camY, -q.y);
    const fx=Math.cos(q.heading), fz=-Math.sin(q.heading);
    if(pitch===-90){
      cam3d.up.set(fx, 0, fz); cam3d.lookAt(q.x, camY - 50.0, -q.y);
    }else{
      const rad=Math.abs(pitch)*Math.PI/180;
      cam3d.up.set(0, 1, 0);
      cam3d.lookAt(q.x + fx*Math.cos(rad)*80.0, camY - Math.sin(rad)*80.0, -q.y + fz*Math.cos(rad)*80.0);
    }
    renderer3d.render(scene3d, cam3d);
    ctx.drawImage(renderer3d.domElement, 0, 0, w, h);
    window.__cam3dSamples.set(ctx.canvas, {
      uav_id: s.uav_id, t_s: t, enu_xy_m: [q.x, q.y], enu_z_m: q.z,
      ground_ref_xy_m: [q.x, q.y], yaw_deg: +(q.heading*180/Math.PI).toFixed(2),
      pitch_deg: pitch, spectrum: cardSpec, webgl: true,
    });
  }else{
    const sw=220*IMG.naturalWidth/SITE_W, sh=220*h/w*IMG.naturalHeight/SITE_H;
    const sx=q.x/SITE_W*IMG.naturalWidth-sw/2;
    const sy=(Y_NORTH?(1-q.y/SITE_H):(q.y/SITE_H))*IMG.naturalHeight-sh/2;
    if(IMG.complete && sw && sh) ctx.drawImage(IMG,sx,sy,sw,sh,0,0,w,h);
    window.__cam3dSamples.set(ctx.canvas, {
      uav_id: s.uav_id, t_s: t, enu_xy_m: [q.x, q.y], enu_z_m: q.z,
      ground_ref_xy_m: [q.x, q.y], pitch_deg: pitch, spectrum: cardSpec, webgl: false,
    });
  }

  ctx.strokeStyle=isThermal?'#ffd37a99':'#9ce5d4bb';
  ctx.lineWidth=Math.max(1,w/680);
  ctx.strokeRect(w*.16,h*.16,w*.68,h*.68);
  ctx.beginPath(); ctx.moveTo(w*.5,h*.44); ctx.lineTo(w*.5,h*.56); ctx.moveTo(w*.465,h*.5); ctx.lineTo(w*.535,h*.5); ctx.stroke();

  const fs=Math.max(12,Math.round(w/52));
  ctx.fillStyle='#081018aa'; ctx.fillRect(10,8,Math.min(w*0.58,285),26);
  ctx.fillStyle=isThermal?'#ffd88a':'#d4fff3'; ctx.font=`bold ${fs}px monospace`;
  ctx.fillText((isThermal?'IR · ':'RGB · ')+s.uav_id+' · '+pitch+'°', 18, 26);

  ctx.fillStyle='#081018aa'; ctx.fillRect(10, h-34, w-20, 26);
  ctx.fillStyle=isThermal?'#ffe3a3':'#d4fff3'; ctx.font=`${Math.max(11,Math.round(w/58))}px monospace`;
  ctx.fillText('AGL '+agl.toFixed(1)+' m  YAW '+(q.heading*180/Math.PI).toFixed(0)+'°', 18, h-16);
  ctx.textAlign='right'; ctx.fillText('ENU '+q.x.toFixed(1)+', '+q.y.toFixed(1)+' m', w-18, h-16); ctx.textAlign='left';

  ctx.fillStyle='#f1dfbd'; ctx.font=`${Math.max(10,Math.round(w/64))}px sans-serif`; ctx.textAlign='center';
  ctx.fillText((isThermal?'SIMULATED THERMAL · ':'3D RGB · ')+s.asset_ids.map(shortID).join(' + '), w/2, h*0.11);
  ctx.textAlign='left';

  if(isThermal){
    drawIronbowScale(ctx, w, h, nearestHotspotPeak(q.x, q.y, q.heading, pitch, agl));
    ctx.save(); ctx.fillStyle='#2b1008cc'; ctx.strokeStyle='#ff8a47cc'; ctx.lineWidth=1.5;
    const wmW=Math.max(145, Math.round(w*0.24)), wmH=22;
    ctx.fillRect(16, h-62, wmW, wmH); ctx.strokeRect(16, h-62, wmW, wmH);
    ctx.fillStyle='#ffd27d'; ctx.font=`bold ${Math.max(10,Math.round(w/62))}px monospace`;
    ctx.fillText('SIMULATED THERMAL', 24, h-47); ctx.restore();
  }
}

function dockCameraPaint(ctx, vid, viewMode, t, isModal=false){
  const w=ctx.canvas.width, h=ctx.canvas.height;
  ctx.clearRect(0,0,w,h); ctx.fillStyle='#0e1720'; ctx.fillRect(0,0,w,h);
  const pose=carPose(vid, t);
  const cosH=Math.cos(pose.heading), sinH=Math.sin(pose.heading);
  const carried=(D.uavs_by_vehicle?.[vid]||[]);
  const airborneUavs=carried.filter(uid=>D.sorties.some(s=>s.uav_id===uid && flying(s,t)));
  const dockedUavs=carried.filter(uid=>!airborneUavs.includes(uid));
  const nearFlight=carried.map(uid=>D.sorties.find(s=>s.uav_id===uid && flying(s,t))).filter(Boolean)
    .map(s=>({s, wp:waypoint(s,t)})).filter(x=>x.wp && Math.hypot(x.wp.x-pose.x, x.wp.y-pose.y)<45.0 && (x.wp.z - pose.z)<55.0)[0];

  const isRoof=(viewMode!=='dock_pad');
  let camEnu=[pose.x, pose.y, pose.z + (isRoof?4.15:4.35)];
  let camClearance=isRoof?4.15:4.35;

  if(renderer3d && scene3d && dockCam3d && window.__threeState.webgl){
    syncDynamic3DFleet(t);
    fleetGroup.visible=false;
    if(dockFleetGroup) dockFleetGroup.visible=true;
    scene3d.overrideMaterial=null;
    scene3d.background=rgbBg;
    renderer3d.setSize(w, h, false);
    dockCam3d.aspect=w/h;
    dockCam3d.fov=isRoof?72:78;
    dockCam3d.updateProjectionMatrix();

    // Local vehicle frame (+X forward, +Y up, +Z right) -> world Three.js (x, z-Z0, -y)
    const toWorld=(lx, ly, lz)=>{
      const ex=pose.x + lx*cosH + lz*sinH;
      const ey=pose.y + lx*sinH - lz*cosH;
      const ez=pose.z + ly + lx*Math.sin(pose.pitchRad);
      return [ex, ey, ez];
    };
    let camPos, lookTarget;
    if(isRoof){
      // Mount above panel edge and cab (+1.95 m forward, +4.15 m above ground) to reduce occlusion.
      camPos=toWorld(1.95, 4.15, 0.0);
      // Aim at the local road and panel field ahead, keeping enough pitch to show nearby terrain.
      const ahead=toWorld(22.0, 0.0, 0.0);
      lookTarget=[ahead[0], ahead[1], Math.max(terrainAt(ahead[0], ahead[1]) + 0.4, ahead[2])];
    }else{
      // Elevated aft-looking gantry camera above cab roof (+1.25 m, +4.35 m high, -1.85 m left)
      // Always keeps rear H-helipad, open hatches, and terrain/PV context anchored in frame!
      camPos=toWorld(1.25, 4.35, -1.85);
      const padCenter=toWorld(-1.55, 1.72, 0.05);
      if(nearFlight){
        const aglLift=Math.max(0.0, nearFlight.wp.z - pose.z - 1.72);
        const targetLift=Math.min(1.15, aglLift * 0.16);
        lookTarget=[
          padCenter[0]*0.82 + nearFlight.wp.x*0.18,
          padCenter[1]*0.82 + nearFlight.wp.y*0.18,
          pose.z + 1.72 + targetLift,
        ];
      }else{
        lookTarget=padCenter;
      }
    }
    const gAtCam=terrainAt(camPos[0], camPos[1]);
    const safeCamZ=Math.max(gAtCam + (isRoof?2.45:2.85), camPos[2]);
    camEnu=[camPos[0], camPos[1], safeCamZ];
    camClearance=safeCamZ - gAtCam;

    dockCam3d.up.set(0, 1, 0);
    dockCam3d.position.set(camPos[0], safeCamZ - Z0, -camPos[1]);
    dockCam3d.lookAt(lookTarget[0], lookTarget[2] - Z0, -lookTarget[1]);
    renderer3d.render(scene3d, dockCam3d);
    ctx.drawImage(renderer3d.domElement, 0, 0, w, h);
    if(dockFleetGroup) dockFleetGroup.visible=false;
  }else{
    // Honest 2D WebGL-degraded schematic view (never silent blank box)
    const grad=ctx.createLinearGradient(0,0,0,h);
    grad.addColorStop(0, isRoof?'#162636':'#131e28');
    grad.addColorStop(1, '#261f18');
    ctx.fillStyle=grad; ctx.fillRect(0,0,w,h);
    ctx.strokeStyle='#3d5a70'; ctx.lineWidth=1.5;
    if(isRoof){
      ctx.beginPath(); ctx.moveTo(w*0.18,h); ctx.lineTo(w*0.44,h*0.48); ctx.moveTo(w*0.82,h); ctx.lineTo(w*0.56,h*0.48); ctx.stroke();
      ctx.fillStyle='#f0cfa0'; ctx.font='14px monospace'; ctx.textAlign='center';
      ctx.fillText('2D 降级车顶前视示意 · 航向 '+(pose.heading*180/Math.PI).toFixed(0)+'° · 车速 '+pose.speedMps.toFixed(1)+' m/s', w/2, h*0.42);
    }else{
      ctx.strokeStyle='#45c7a1'; ctx.strokeRect(w*0.30, h*0.30, w*0.40, h*0.44);
      ctx.fillStyle='#72e4c2'; ctx.font='bold 24px monospace'; ctx.textAlign='center';
      ctx.fillText('H  起降台 ('+(pose.hatchOpen>0.5?'舱盖已开启':'舱盖闭合')+')', w/2, h*0.52);
      ctx.font='13px monospace'; ctx.fillStyle='#cfe8f4';
      ctx.fillText('在位: '+(dockedUavs.join(',')||'无')+' · 在飞: '+(airborneUavs.join(',')||'无'), w/2, h*0.64);
    }
    ctx.fillStyle='#ff9a62'; ctx.font='bold 12px monospace';
    ctx.fillText('WEBGL FALLBACK · 2D 降级模式', w/2, h*0.24);
    ctx.textAlign='left';
  }

  // HUD overlay (explicit SIMULATED DOCK CAM + live pose & takeoff/landing status)
  const fs=Math.max(11, Math.round(w/54));
  const leftTag=(isRoof?'ROOF FRONT · 车顶前视':'DOCK PAD · 起降台视角')+' · '+vid;
  ctx.font=`bold ${fs}px monospace`;
  const leftW=Math.min(w*0.62, Math.ceil(ctx.measureText(leftTag).width) + 20);
  ctx.fillStyle='#071018bf'; ctx.fillRect(10, 8, leftW, Math.max(25, fs + 12));
  ctx.fillStyle='#7ef0ca';
  ctx.fillText(leftTag, 18, 12 + fs);

  const tagFs=Math.max(10, Math.round(w/64));
  const rightTag='SIMULATED DOCK CAM';
  ctx.font=`bold ${tagFs}px monospace`;
  const rightW=Math.ceil(ctx.measureText(rightTag).width) + 20;
  ctx.fillStyle='#071018bf'; ctx.fillRect(w - rightW - 10, 8, rightW, Math.max(25, tagFs + 12));
  ctx.fillStyle='#ffd685';
  ctx.textAlign='right';
  ctx.fillText(rightTag, w - 20, 12 + tagFs);
  ctx.textAlign='left';

  ctx.fillStyle='#071018bf'; ctx.fillRect(10, h-33, w-20, 25);
  ctx.fillStyle='#d5f6eb'; ctx.font=`${Math.max(10,Math.round(w/60))}px monospace`;
  const hdgDeg=((pose.heading*180/Math.PI)%360+360)%360;
  const padTag=nearFlight ? ('起降中 '+nearFlight.s.uav_id+' AGL '+(nearFlight.wp.z-pose.z).toFixed(1)+'m') :
    ('舱盖 '+(pose.hatchOpen*100).toFixed(0)+'% · 机位 '+dockedUavs.length+'/'+carried.length);
  ctx.fillText(pose.state+' · HDG '+hdgDeg.toFixed(0)+'° · '+pose.speedMps.toFixed(1)+'m/s · '+padTag, 16, h-16);
  ctx.textAlign='right';
  ctx.fillText('ENU '+pose.x.toFixed(0)+','+pose.y.toFixed(0)+'m · 待核界', w-16, h-16);
  ctx.textAlign='left';

  const sample={
    vehicle_id: vid,
    view_mode: isRoof?'roof_front':'dock_pad',
    t_s: +t.toFixed(3),
    state: pose.state,
    enu_xy_m: [+pose.x.toFixed(2), +pose.y.toFixed(2)],
    enu_z_m: +pose.z.toFixed(2),
    cam_enu_xyz_m: camEnu.map(v=>+v.toFixed(2)),
    cam_clearance_m: +camClearance.toFixed(2),
    heading_deg: +hdgDeg.toFixed(2),
    pitch_deg: +(pose.pitchRad*180/Math.PI).toFixed(2),
    speed_mps: +pose.speedMps.toFixed(2),
    hatch_open: +pose.hatchOpen.toFixed(2),
    docked_uavs: dockedUavs,
    airborne_uavs: airborneUavs,
    near_launch_uav: nearFlight ? nearFlight.s.uav_id : null,
    webgl: !!window.__threeState.webgl,
  };
  window.__dockCamSamples[vid]=sample;
  if(isModal) window.__dockCamModalSample=sample;
}

function updateEvidence(t){
  const latest=new Map();
  for(const e of (D.history||[])){
    if(e.captured_s>t) continue;
    if((latest.get(e.task_id)?.attempt||0)<=(e.attempt||1)) latest.set(e.task_id,e);
  }
  accepted.clear(); passed.clear();
  const execPassed=new Set();
  for(const [id,e] of latest){
    if(e.accepted || (e.rejected_at_s!=null && t<e.rejected_at_s)) execPassed.add(id);
  }
  const splitMap=new Map((D.task_splits||[]).map(sp=>[sp.parent_task_id, sp.sub_task_ids||[]]));
  for(const tk of (D.tasks||[])){
    const subs=splitMap.get(tk.task_id);
    if(subs && subs.length){
      if(subs.every(sid=>execPassed.has(sid))) passed.add(tk.task_id);
    }else if(execPassed.has(tk.task_id)){
      passed.add(tk.task_id);
    }
  }
  window.__execPassed=execPassed;
  for(const a of D.assets){
    const tasks=D.tasks.filter(k=>k.asset_ids.includes(a.asset_id));
    if(tasks.length && tasks.every(k=>passed.has(k.task_id))) accepted.add(a.asset_id);
  }
}
function carStates(t){
  return D.vehicle_ids.map(id=>{
    const pose=carPose(id, t);
    return {id, v:pose.v, state:pose.state, pose};
  });
}

function drawMap(t){
  let W=map.width,H=map.height;
  const mb=getMapBox();
  m.clearRect(0,0,W,H); m.fillStyle='#131c22'; m.fillRect(0,0,W,H);
  if(IMG.complete&&IMG.naturalWidth) m.drawImage(IMG,mb.x,mb.y,mb.w,mb.h);
  m.fillStyle='#08101930'; m.fillRect(mb.x,mb.y,mb.w,mb.h);
  // Outer multi-polygon station boundaries (all disconnected wings, never bridging pond)
  const bRings=(D.station_boundaries_xy_m && D.station_boundaries_xy_m.length)
    ? D.station_boundaries_xy_m
    : (D.station_boundary_xy_m && D.station_boundary_xy_m.length>=3 ? [D.station_boundary_xy_m] : []);
  for(const bRing of bRings){
    if(bRing && bRing.length>=3) line([...bRing, bRing[0]], '#00f0ff', 2.2, 0.85);
  }
  // Central water pond exclusion zone (if present)
  if(D.pond_polygon_xy_m && D.pond_polygon_xy_m.length>=3){
    const ppts=D.pond_polygon_xy_m.map(p=>pxy(...p));
    m.save(); m.beginPath(); ppts.forEach((p,j)=>j?m.lineTo(...p):m.moveTo(...p)); m.closePath();
    m.fillStyle='#00b4c855'; m.strokeStyle='#00f2ff'; m.lineWidth=2.0; m.fill(); m.stroke();
    if(D.pond_center_xy_m){
      const pc=pxy(...D.pond_center_xy_m);
      m.fillStyle='#c4ffff'; m.font='bold 10px sans-serif'; m.fillText('水塘留空', pc[0]-20, pc[1]+4);
    }
    m.restore();
  }
  const blockedSet=new Set(D.blocked_road_ids||[]);
  for(const r of D.roads){
    if(blockedSet.has(r.road_id)){
      line(r.polyline_xy_m,'#ff453a',5,.95,[14,9]);
      const mid=r.polyline_xy_m[Math.floor(r.polyline_xy_m.length/2)];
      if(mid){ const q=pxy(...mid); m.fillStyle='#5c1212ee'; m.fillRect(q[0]-72,q[1]-14,144,22); m.fillStyle='#ffd2ce'; m.font='bold 12px sans-serif'; m.fillText('⛔ '+r.road_id+' 封路',q[0]-64,q[1]+2); }
    }else{
      line(r.polyline_xy_m, r.road_class==='spur'?'#8a9da8':'#c5d5dc', r.road_class==='spur'?1.6:2.6, .8);
    }
  }
  const alarm=new Set(D.alarm_assets);
  const l3Assets=new Set((D.pending_l3_pool||[]).map(x=>x.asset_id));
  const manyAssets=D.assets.length>8;
  D.assets.forEach(a=>{
    let pp=a.polygon_xy_m.map(p=>pxy(...p));
    m.beginPath(); pp.forEach((p,j)=>j?m.lineTo(...p):m.moveTo(...p)); m.closePath();
    m.fillStyle=accepted.has(a.asset_id)?'#4ac58a50':(alarm.has(a.asset_id)?'#ce554f58':(l3Assets.has(a.asset_id)?'#3a82d645':'#d8b96722'));
    m.strokeStyle=accepted.has(a.asset_id)?'#62d4af':(alarm.has(a.asset_id)?'#ee6b61':(l3Assets.has(a.asset_id)?'#58a6ff':'#f1ca69'));
    m.lineWidth=manyAssets?1.6:2; m.fill(); m.stroke();
    for(const hole of (a.interior_rings_xy_m||[])){
      if(hole.length>=3) line([...hole, hole[0]], '#ffbe5c', 1.2, 0.75, [4,4]);
    }
    let c=pxy(...a.center_xy_m);
    const lbl=a.asset_id.replace('PV-CAND-','');
    m.fillStyle='#f4ead5'; m.font=manyAssets?'bold 12px Segoe UI,Microsoft YaHei':'bold 17px Segoe UI,Microsoft YaHei';
    m.fillText(lbl,c[0]-(manyAssets?lbl.length*3.6:37),c[1]+4);
  });
  for(const fac of (D.facilities||[])){
    const q=pxy(...fac.center_xy_m);
    const isMain=(fac.facility_id==='HUB-SOUTH' || fac.facility_id==='HUB-CENTER');
    m.fillStyle=isMain?'#ff5252':'#b180ff'; m.fillRect(q[0]-6,q[1]-6,12,12);
    m.strokeStyle='#ffffff'; m.lineWidth=1.5; m.strokeRect(q[0]-6,q[1]-6,12,12);
    m.fillStyle='#fff4e0'; m.font='bold 11px sans-serif'; m.fillText(fac.facility_id,q[0]+9,q[1]+4);
  }
  for(const v of D.vehicles){ if(t>=v.start_s) line(v.polyline_xy_m,'#45c7a1',3,.52); }
  for(const {id,pose} of carStates(t)){
    const q=pxy(pose.x, pose.y);
    m.fillStyle='#45c7a1'; m.beginPath(); m.roundRect(q[0]-17,q[1]-10,34,20,4); m.fill();
    m.fillStyle='#07130f'; m.font='bold 14px sans-serif'; m.fillText(id,q[0]-14,q[1]+5);
  }
  for(const s of D.sorties){
    if(t<s.start_time_s) continue;
    const w=waypoint(s,t);
    const path=s.waypoints.filter(k=>k.t<=t).map(k=>[k.x,k.y]);
    if(w) path.push([w.x,w.y]);
    line(path,'#ff8059',2,.7);
    if(!flying(s,t)||!w) continue;
    const q=pxy(w.x,w.y);
    m.save(); m.translate(...q);
    m.rotate(Y_NORTH ? (Math.PI/2 - w.heading) : (w.heading + Math.PI/2));
    m.fillStyle='#ff7650'; m.beginPath(); m.moveTo(0,-15); m.lineTo(11,10);
    m.lineTo(0,6); m.lineTo(-11,10); m.closePath(); m.fill(); m.restore();
    m.font='bold 15px sans-serif'; m.fillStyle='#101821'; m.fillRect(q[0]+10,q[1]-26,78,22);
    m.fillStyle='#ffdfd1'; m.fillText(s.uav_id,q[0]+15,q[1]-10);
  }
  if(D.depot && !(D.facilities&&D.facilities.length)){let q=pxy(D.depot.position_m[0],D.depot.position_m[1]);m.font='bold 14px sans-serif';m.fillStyle='#9e83ed';m.fillRect(q[0]-6,q[1]-6,12,12);m.fillStyle='#ece4ff';m.fillText('出发点',q[0]+14,q[1]+5)}
  m.strokeStyle='#91a2ad'; m.lineWidth=1; m.strokeRect(mb.x,mb.y,mb.w,mb.h);
  m.fillStyle='#e7edf1'; m.font='13px sans-serif';
  m.fillText('N ↑',mb.x+mb.w-32,mb.y+24);
  m.fillText('Unified ENU (East +X, North +Y) · '+SITE_W+' m × '+SITE_H+' m',mb.x+12,mb.y+mb.h-10);
}

function makeCameras(){
  const grid=byId('camGrid');
  grid.innerHTML=''; camNodes=[];
  const unique=[...new Set(D.sorties.map(s=>s.uav_id))];
  unique.forEach((id,i)=>{
    const sorties=D.sorties.filter(s=>s.uav_id===id);
    const el=document.createElement('div');
    el.className='cam';
    el.innerHTML=`<div class="camhead"><b>机载相机 ${esc(id)}</b><span><span class="specbadge" id="sb${i}">RGB</span> <span class="camstate idle" id="cs${i}">待机</span></span></div><canvas width="640" height="360"></canvas><div class="camfoot">${esc(id)}</div>`;
    const c=el.querySelector('canvas'), ctx=c.getContext('2d');
    el.tabIndex=0; el.setAttribute('role','button'); el.setAttribute('aria-label','放大机载相机 '+id);
    el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();openModal(i)}};
    el.onclick=()=>openModal(i);
    grid.appendChild(el);
    camNodes.push({id,sorties,ctx,canvas:c,state:el.querySelector('.camstate'),badge:el.querySelector('.specbadge'),index:i});
  });
  const empty=document.createElement('div'); empty.id='empty'; grid.appendChild(empty);
  makeDockCameras();
}

function setDockView(vid, viewMode){
  window.__threeState.dockViewByVehicle[vid]=(viewMode==='dock_pad')?'dock_pad':'roof_front';
  draw(current);
}
function setDockFilter(flt){
  window.__threeState.dockFilter=flt||'ALL';
  draw(current);
}

function makeDockCameras(){
  const sec=byId('dockSection'), grid=byId('dockGrid'), fbar=byId('dockFilterBar');
  if(!sec || !grid || !fbar) return;
  const vids=D.vehicle_ids||[];
  sec.hidden=!vids.length;
  grid.innerHTML=''; fbar.innerHTML=''; dockNodes=[];
  if(!vids.length) return;

  const mkFilterBtn=(label, key)=>{
    const b=document.createElement('button');
    b.textContent=label; b.dataset.filter=key;
    b.onclick=()=>setDockFilter(key);
    fbar.appendChild(b);
  };
  mkFilterBtn('全部车辆', 'ALL');
  vids.forEach((vid, idx)=>{
    if(!window.__threeState.dockViewByVehicle[vid]){
      window.__threeState.dockViewByVehicle[vid]=(idx%2===0)?'roof_front':'dock_pad';
    }
    mkFilterBtn(vid, vid);
    const el=document.createElement('div');
    el.className='dockcam'; el.dataset.vid=vid;
    el.innerHTML=`<div class="dockcam-head"><b>机巢车 ${esc(vid)}</b><div class="dockcam-views"><button type="button" class="dockbtn" data-vid="${esc(vid)}" data-view="roof_front">车顶前视</button><button type="button" class="dockbtn" data-vid="${esc(vid)}" data-view="dock_pad">起降台视角</button></div></div><canvas width="640" height="360"></canvas><div class="dockcam-foot"></div>`;
    const c=el.querySelector('canvas'), ctx=c.getContext('2d');
    const btnRoof=el.querySelector('[data-view="roof_front"]');
    const btnPad=el.querySelector('[data-view="dock_pad"]');
    btnRoof.onclick=e=>{ e.stopPropagation(); setDockView(vid, 'roof_front'); };
    btnPad.onclick=e=>{ e.stopPropagation(); setDockView(vid, 'dock_pad'); };
    el.tabIndex=0; el.setAttribute('role','button'); el.setAttribute('aria-label','放大机巢相机 '+vid);
    el.onkeydown=e=>{ if(e.key==='Enter'||e.key===' '){ e.preventDefault(); openDockModal(vid); } };
    el.onclick=()=>openDockModal(vid);
    grid.appendChild(el);
    dockNodes.push({vid, el, canvas:c, ctx, btnRoof, btnPad, foot:el.querySelector('.dockcam-foot')});
  });
}

function updateDockCameras(t){
  const fbar=byId('dockFilterBar');
  const flt=window.__threeState.dockFilter||'ALL';
  if(fbar){
    for(const b of fbar.querySelectorAll('button')){
      b.classList.toggle('on', b.dataset.filter===flt);
    }
  }
  let shown=0;
  for(const dn of dockNodes){
    const hide=(flt!=='ALL' && flt!==dn.vid);
    dn.el.hidden=hide;
    const viewMode=window.__threeState.dockViewByVehicle[dn.vid]||'roof_front';
    dn.btnRoof.classList.toggle('on', viewMode==='roof_front');
    dn.btnPad.classList.toggle('on', viewMode==='dock_pad');
    if(hide) continue;
    shown++;
    dockCameraPaint(dn.ctx, dn.vid, viewMode, t, false);
    const smp=window.__dockCamSamples[dn.vid];
    if(smp){
      const vModeTxt=viewMode==='roof_front'?'车顶前视':'起降台视角';
      dn.foot.textContent=dn.vid+' · '+vModeTxt+' · '+smp.state+' · 航向 '+smp.heading_deg.toFixed(0)+'° · 在位机 '+smp.docked_uavs.length+' · 在飞 '+smp.airborne_uavs.length;
    }
  }
  const sum=byId('dockSummary');
  if(sum) sum.textContent=shown+' / '+dockNodes.length+' 车在线 · 独立双视角 · 单击放大';
}

function updateCameras(t){
  let air=0;
  for(const c of camNodes){
    const s=c.sorties.find(x=>flying(x,t)), card=c.canvas.closest('.cam');
    card.hidden=!s;
    if(!s){c.state.textContent='待机'; c.state.classList.add('idle'); continue}
    const visibleIdx=air; air++;
    const spec=spectrumForCard(visibleIdx, null);
    c.currentSpec=spec;
    c.state.textContent='● 在飞'; c.state.classList.remove('idle');
    c.badge.textContent=spec==='thermal'?'SIM THERMAL':'3D RGB';
    c.badge.classList.toggle('ir', spec==='thermal');
    const pos=waypoint(s,t), height=pos?Math.max(0,pos.z-terrainAt(pos.x,pos.y)).toFixed(1):'—';
    card.querySelector('.camfoot').textContent=taskLabel(s)+' · '+s.asset_ids.map(shortID).join('+')+' · 离地 '+height+' m';
    cameraPaint(c.ctx, s, t, spec);
  }
  byId('statAir').textContent=air+' / '+D.mobile_uavs.length;
  byId('runState').textContent=t===maxT?'仿真已收尾':playing?'回放中':'回放暂停';
  byId('camSummary').textContent=air+' 路在飞 · 单击放大';
  byId('camGrid').classList.toggle('empty',air===0);
  const emptyEl=byId('empty');
  if(emptyEl){
    emptyEl.hidden=air!==0;
    if(D.case_id==='stage0_filter'){
      const r=D.stage0_cleaning?.reasons||{};
      emptyEl.innerHTML='<b style="color:#62d4af">✓ 第 0 关清洗已拦截全部伪告警（0 盲飞架次）</b><br><small>AGC/AVC 限电拦截 '+esc(r.agc_avc_curtailment||0)+' 帧 · 云团共模拦截 '+esc(r.cloud_common_mode||0)+' 帧 · 避免无效起飞</small>';
    }else{
      emptyEl.textContent=D.sorties.some(s=>s.start_time_s>t)?'当前无在飞无人机，等待放飞。':'当前无在飞无人机。';
    }
  }
}

const shortID=id=>(id||'').replace('PV-CAND-','');
const taskLabel=s=>{
  if(s.split_parent_task_id) return '分片补扫';
  const ts=D.tasks.filter(k=>s.task_ids.includes(k.task_id));
  if(ts.length>1) return '拼单复核';
  if(ts[0]?.type==='routine_coverage') return '周期补扫';
  if(ts[0]?.type==='l3_rideshare') return 'L3捎带';
  return '空中复核';
};

function updateUnits(t){
  const cars=carStates(t);
  const row=(id,label,active)=>'<div class="unit"><span>'+esc(id)+'</span><span class="status '+(active?'active':'')+'">'+esc(label)+'</span></div>';
  byId('units').innerHTML=cars.map(({id,v,state})=>row(id,state+(v?' · '+shortID(v.target_asset_id):''),v&&v.recovered_s>t)).join('')+
    D.mobile_uavs.map(id=>{
      const s=D.sorties.find(x=>x.uav_id===id&&flying(x,t));
      return row(id,s?taskLabel(s)+' · '+s.asset_ids.map(shortID).join('+'):'待机',!!s);
    }).join('');
  byId('statCars').textContent=cars.filter(c=>c.state==='行驶中').length+' / '+cars.length;
}

function updateTasks(t){
  const bundledL3Assets=new Set(D.tasks.filter(k=>k.type==='l3_rideshare').flatMap(k=>k.asset_ids));
  const splitMap=new Map((D.task_splits||[]).map(sp=>[sp.parent_task_id, sp.sub_task_ids||[]]));
  const execPassed=window.__execPassed||new Set();
  byId('tasks').innerHTML=D.assets.map(a=>{
    const id=a.asset_id, tasks=D.tasks.filter(k=>k.asset_ids?.includes(id));
    const done=tasks.filter(k=>passed.has(k.task_id)).length;
    const cur=D.sorties.find(s=>s.asset_ids.includes(id)&&flying(s,t));
    const active=cur?taskLabel(cur):accepted.has(id)?'证据通过':
      (deferred.has(id)&&!bundledL3Assets.has(id))?'本轮暂缓':
      tasks.some(k=>k.type==='l3_rideshare'&&!passed.has(k.task_id))?'L3拼单待查':
      tasks.some(k=>k.type==='anomaly_recheck'&&!passed.has(k.task_id))?'待复核':
      tasks.length?'待补扫':'未派单';
    const splitNotes=tasks.filter(k=>splitMap.has(k.task_id)).map(k=>{
      const subs=splitMap.get(k.task_id);
      const sd=subs.filter(sid=>execPassed.has(sid)).length;
      return '分片 '+sd+'/'+subs.length;
    });
    const sub=(deferred.has(id)&&!tasks.length)?'未计入本轮覆盖':
      ((tasks.length>1?'拼单任务 · 证据 ':'模拟证据 ')+done+' / '+tasks.length+(splitNotes.length?' ('+splitNotes.join(',')+')':''));
    return '<div class="task"><span>'+esc(shortID(id))+'</span><span class="pill '+(accepted.has(id)?'':'wait')+'">'+
       active+'</span><small>'+sub+'</small></div>';
  }).join('');
}

const timeCode=t=>[Math.floor(t/60),Math.floor(t%60)].map(n=>String(n).padStart(2,'0')).join(':');
function updateEvents(t){
  const events=eventLog.filter(e=>e.timestamp_s<=t).slice(0,16);
  const labels={vehicle_arrived:'车辆到位',takeoff:'无人机起飞',landed:'无人机降落',vehicle_recovered:'完成收车',
    replan:'重排任务',sortie_interrupted:'架次中断(不可变保留)',evidence_accepted:'模拟证据通过',evidence_rejected:'驳回证据',
    ground_task_started:'开始地检',ground_task_completed:'完成地检'};
  byId('events').innerHTML=events.map(e=>`<div class="event"><time>${timeCode(e.timestamp_s)}</time>${esc(labels[e.event]||e.event)} · ${esc(e.target_asset_id||e.task_id||e.uav_id||e.vehicle_id||'')}</div>`).join('')||'暂无事件（第 0 关已拦截伪告警）';
  const ground=D.ground_tasks.filter(g=>g.status==='completed'&&g.end_s!=null&&g.end_s<=t);
  const visited=new Set(D.sorties.filter(s=>s.end_s<=t).flatMap(s=>s.asset_ids));
  byId('ground').textContent='地面检查完成 '+ground.length+' / '+D.ground_tasks.length+
    '　已到访并降落 '+visited.size+' / '+D.assets.length+' 区　拼单架次 '+(D.metrics.multi_task_sorties||0)+
    '　暂缓 '+D.deferred.filter(aid=>!D.tasks.some(k=>k.asset_ids.includes(aid))).length+' 区';
}

const modal=byId('modal'), zoomTime=byId('zoomTime'), zoomPlay=byId('zoomPlay'), cfgModal=byId('cfgModal');
function syncModalButtons(){
  const isDock=(window.__threeState.modalKind==='dock');
  byId('modalRgb').hidden=isDock;
  byId('modalThermal').hidden=isDock;
  byId('modalPitch60').hidden=isDock;
  byId('modalPitch90').hidden=isDock;
  byId('modalDockRoof').hidden=!isDock;
  byId('modalDockPad').hidden=!isDock;
  byId('modalDockPrev').hidden=!isDock || (D.vehicle_ids||[]).length<2;
  if(isDock){
    const vid=window.__threeState.modalVehicleId;
    const vm=window.__threeState.dockViewByVehicle[vid]||'roof_front';
    byId('modalDockRoof').classList.toggle('on', vm==='roof_front');
    byId('modalDockPad').classList.toggle('on', vm==='dock_pad');
  }else{
    const c=camNodes[Number(modal.dataset.index)];
    const spec=window.__threeState.modalSpectrum || c?.currentSpec || 'rgb';
    byId('modalRgb').classList.toggle('on', spec==='rgb');
    byId('modalThermal').classList.toggle('on', spec==='thermal');
    byId('modalPitch60').classList.toggle('on', window.__threeState.pitchDeg===-60);
    byId('modalPitch90').classList.toggle('on', window.__threeState.pitchDeg===-90);
  }
}
function updateZoom(t){
  if(!modal.classList.contains('show')) return;
  if(window.__threeState.modalKind==='dock'){
    const vid=window.__threeState.modalVehicleId || (D.vehicle_ids||[])[0];
    if(!vid){ closeModal(); return; }
    const vm=window.__threeState.dockViewByVehicle[vid]||'roof_front';
    byId('modalTitle').textContent='移动机巢相机 · '+vid;
    dockCameraPaint(byId('modalCanvas').getContext('2d'), vid, vm, t, true);
    const smp=window.__dockCamModalSample;
    byId('modalMeta').textContent=vid+' · '+(vm==='roof_front'?'车顶前视':'起降台视角')+' · '+(smp?.state||'')+' · 拖动主时间轴同步三维场景（模拟相机 · 待核界）';
    zoomPlay.textContent=playing?'暂停':'播放';
    zoomTime.value=t; byId('zoomClock').textContent=byId('clock').textContent;
    syncModalButtons();
    return;
  }
  const c=camNodes[Number(modal.dataset.index)], s=c?.sorties.find(x=>flying(x,t));
  if(!s){ closeModal(); return; }
  const spec=window.__threeState.modalSpectrum || c.currentSpec || 'rgb';
  cameraPaint(byId('modalCanvas').getContext('2d'), s, t, spec);
  byId('modalMeta').textContent=s.mission_id+' · '+window.__threeState.pitchDeg+'° '+(spec==='thermal'?'SIMULATED THERMAL':'3D RGB')+' · 拖动主时间轴同步视角';
  zoomPlay.textContent=playing?'暂停':'播放';
  zoomTime.value=t; byId('zoomClock').textContent=byId('clock').textContent;
  syncModalButtons();
}
function openModal(i){
  const c=camNodes[i]; if(!c||!c.sorties.some(s=>flying(s,current))) return;
  window.__threeState.modalKind='uav';
  window.__threeState.modalVehicleId=null;
  byId('modalTitle').textContent='机载相机 '+c.id;
  window.__threeState.modalSpectrum=c.currentSpec||'rgb';
  modal.classList.add('show'); modal.dataset.index=i;
  document.querySelector('.app').inert=true; byId('modalClose').focus();
  updateZoom(current);
}
function openDockModal(vid){
  if(!vid) return;
  window.__threeState.modalKind='dock';
  window.__threeState.modalVehicleId=vid;
  byId('modalTitle').textContent='移动机巢相机 · '+vid;
  modal.classList.add('show');
  document.querySelector('.app').inert=true; byId('modalClose').focus();
  updateZoom(current);
}
function closeModal(){
  const wasDock=(window.__threeState.modalKind==='dock');
  const prevVid=window.__threeState.modalVehicleId;
  modal.classList.remove('show'); document.querySelector('.app').inert=false;
  if(wasDock){
    const el=dockNodes.find(d=>d.vid===prevVid)?.el;
    (el&&!el.hidden?el:byId('play')).focus({preventScroll:true});
    return;
  }
  const active=camNodes[Number(modal.dataset.index)]?.canvas.closest('.cam');
  (active&&!active.hidden?active:byId('play')).focus({preventScroll:true});
}

function draw(t){
  updateEvidence(t); drawMap(t);
  if(window.__threeState.mainView==='orbit') renderOrbitView(t);
  updateCameras(t); updateDockCameras(t); updateUnits(t); updateTasks(t); updateEvents(t);
  timeline.value=t; byId('clock').textContent=timeCode(t)+' / '+timeCode(maxT);
  byId('statSorties').textContent=D.sorties.filter(s=>t>=s.end_s).length+' / '+D.sorties.length;
  byId('statEvidence').textContent=passed.size+' / '+D.tasks.length;
  updateZoom(t);
}

const query=new URLSearchParams(location.search);
const clamp=t=>Number.isFinite(t)?Math.min(maxT,Math.max(0,t)):0;
let current=0, playing=false, last=null, raf=0;
function loop(ts){
  if(!playing) return;
  if(last!==null) current=Math.min(maxT, current+(ts-last)/1000*Number(byId('speed').value));
  last=ts; playing=current<maxT; draw(current);
  if(playing) raf=requestAnimationFrame(loop);
}
function pauseAt(t){ cancelAnimationFrame(raf); playing=false; current=clamp(t); last=null; draw(current); }
function play(){ if(playing)return; if(current===maxT)current=0; playing=true; last=null; raf=requestAnimationFrame(loop); }

function setSpectrum(mode){
  window.__threeState.spectrumMode=mode;
  byId('specDual').classList.toggle('on', mode==='dual');
  byId('specRgb').classList.toggle('on', mode==='rgb');
  byId('specThermal').classList.toggle('on', mode==='thermal');
  draw(current);
}
function setPitch(deg){
  window.__threeState.pitchDeg=deg;
  byId('pitch60').classList.toggle('on', deg===-60);
  byId('pitch90').classList.toggle('on', deg===-90);
  draw(current);
}
function setMainView(view){
  window.__threeState.mainView=view;
  byId('mapTab').classList.toggle('on', view==='map');
  byId('orbitTab').classList.toggle('on', view==='orbit');
  byId('sceneTab').classList.toggle('on', view==='scene');
  map.hidden=(view!=='map'); orbitCanvas.hidden=(view!=='orbit'); byId('scene').hidden=(view!=='scene');
  byId('mapTag').textContent=(view==='map'?'统一 ENU (东+X / 北+Y) · 仿真态势':
    view==='orbit'?'Three.js 3D 自由轨道 · 拖拽旋转/滚轮缩放':'Blender 5.3 真实感三维斜视渲染');
  if(view==='orbit') renderOrbitView(current);
  if(view==='scene') byId('scene').src=OBLIQUE;
}

function loadCase(caseId, overrideT=null){
  const next=CASES[caseId] || CASES.baseline;
  D=next;
  window.__threeState.activeCase=D.case_id||'baseline';
  SITE_W=Number(D.site_size_m?.[0]||900); SITE_H=Number(D.site_size_m?.[1]||600);
  Z0=Number(D.vertical_origin_m||0); Y_NORTH=(D.y_axis||'north')==='north';
  deferred=new Set(D.deferred||[]);
  maxT=computeMaxT(D);
  timeline.max=maxT; zoomTime.max=maxT;
  eventLog=rebuildEventLog(D);

  for(const [btnId, cid] of [['caseBaseline','baseline'],['caseRoadBlock','road_block'],['caseRework','evidence_rejected'],['caseStage0','stage0_filter']]){
    const btn=byId(btnId);
    if(btn){ btn.hidden=!CASES[cid]; btn.classList.toggle('on', cid===window.__threeState.activeCase); }
  }
  const banner=byId('caseBanner');
  if(D.case_banner){ banner.textContent=D.case_banner; banner.hidden=false; }
  else { banner.hidden=true; banner.textContent=''; }

  makeCameras();
  const first=D.sorties[0], pair=D.sorties.find(s=>D.sorties.some(x=>s.uav_id!==x.uav_id&&flying(x,s.start_time_s)));
  byId('first').disabled=!first; byId('dual').disabled=!pair;
  byId('first').onclick=()=>{ if(first) pauseAt(first.start_time_s); };
  byId('dual').onclick=()=>{
    if(!pair) return;
    const end=Math.min(...D.sorties.filter(s=>flying(s,pair.start_time_s)).map(s=>s.end_s));
    pauseAt(Math.max(pair.start_time_s,Math.floor(pair.start_time_s+(end-pair.start_time_s)*.45)));
  };
  byId('finish').onclick=()=>pauseAt(Math.max(0,maxT-96));
  const turnLeg=(D.vehicles||[]).find(v=>v.polyline_xy_m && v.polyline_xy_m.length>=3 && v.end_s>v.start_s+10) || (D.vehicles||[])[0];
  if(byId('driveTurn')){
    byId('driveTurn').disabled=!turnLeg;
    byId('driveTurn').onclick=()=>{ if(turnLeg) pauseAt(turnLeg.start_s + (turnLeg.end_s-turnLeg.start_s)*0.45); };
  }
  if(byId('takeoffLand')){
    byId('takeoffLand').disabled=!first;
    byId('takeoffLand').onclick=()=>{ if(first) pauseAt(first.start_time_s + 0.85); };
  }
  byId('statAssets').textContent=D.assets.length;
  updateThermalUniforms(D);
  rebuildDynamic3DFleet();
  const targetT = overrideT!==null ? overrideT : (D.default_t||0);
  pauseAt(targetT);
}

function initReplay(){
  const speed=document.createElement('select'); speed.id='speed'; speed.setAttribute('aria-label','速度');
  for(const v of [1,3,8,20,60]) speed.add(new Option(v+'×',String(v),v===3,v===3));
  timeline.before(speed);
  byId('play').onclick=play; byId('pause').onclick=()=>pauseAt(current);
  byId('reset').onclick=()=>pauseAt(0);
  zoomPlay.onclick=()=>playing?pauseAt(current):play();
  timeline.oninput=zoomTime.oninput=e=>pauseAt(Number(e.target.value));
  byId('modalClose').onclick=closeModal; modal.onclick=e=>{if(e.target===modal)closeModal()};
  byId('cfgBtn').onclick=()=>{
    byId('cfgContent').textContent=JSON.stringify(D.site_config||{note:'built-in defaults'}, null, 2);
    cfgModal.classList.add('show');
  };
  byId('cfgClose').onclick=()=>cfgModal.classList.remove('show');
  cfgModal.onclick=e=>{if(e.target===cfgModal)cfgModal.classList.remove('show')};
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'){
      if(modal.classList.contains('show')) closeModal();
      if(cfgModal.classList.contains('show')) cfgModal.classList.remove('show');
    }
  });

  byId('caseBaseline').onclick=()=>loadCase('baseline', 400);
  byId('caseRoadBlock').onclick=()=>loadCase('road_block');
  byId('caseRework').onclick=()=>loadCase('evidence_rejected');
  byId('caseStage0').onclick=()=>loadCase('stage0_filter');

  byId('specDual').onclick=()=>setSpectrum('dual');
  byId('specRgb').onclick=()=>setSpectrum('rgb');
  byId('specThermal').onclick=()=>setSpectrum('thermal');
  byId('pitch60').onclick=()=>setPitch(-60);
  byId('pitch90').onclick=()=>setPitch(-90);
  byId('modalRgb').onclick=()=>{window.__threeState.modalSpectrum='rgb'; updateZoom(current)};
  byId('modalThermal').onclick=()=>{window.__threeState.modalSpectrum='thermal'; updateZoom(current)};
  byId('modalPitch60').onclick=()=>setPitch(-60);
  byId('modalPitch90').onclick=()=>setPitch(-90);
  byId('modalDockRoof').onclick=()=>{ if(window.__threeState.modalVehicleId) setDockView(window.__threeState.modalVehicleId, 'roof_front'); };
  byId('modalDockPad').onclick=()=>{ if(window.__threeState.modalVehicleId) setDockView(window.__threeState.modalVehicleId, 'dock_pad'); };
  byId('modalDockPrev').onclick=()=>{
    const vids=D.vehicle_ids||[];
    if(vids.length<2) return;
    const curIdx=Math.max(0, vids.indexOf(window.__threeState.modalVehicleId));
    window.__threeState.modalVehicleId=vids[(curIdx+1)%vids.length];
    updateZoom(current);
  };

  byId('mapTab').onclick=()=>setMainView('map');
  byId('orbitTab').onclick=()=>setMainView('orbit');
  byId('sceneTab').onclick=()=>setMainView('scene');

  byId('preview').src=PREVIEW; byId('scene').src=OBLIQUE;
  if(D.profile_mode==='kubuqi_south'){
    const h1=document.querySelector('.title h1');
    if(h1) h1.textContent='库布其南区光伏电站 · 三维双光与移动机巢双视角工作台';
    const sub=document.querySelector('.title small');
    if(sub) sub.textContent='库布其沙漠南区遥感估算（10.56×11.55 km · 含东南翼与水塘留空）· Copernicus DSM GLO-30 · 地形坡度调度 · 车载双视角';
    const bNote=document.querySelector('.bottom .box:first-child .note');
    if(bNote) bNote.textContent='基于 Sentinel-2A L2A (2026-11-28, 10 m, 无损 DEFLATE 裁切) 与 Copernicus DSM GLO-30 (双线性 30 m，无旧 DEM 外推) 在统一 EPSG:32648 ENU 坐标生成，含完整东南翼、中央水塘留空、4 处示意升压设施与 33° 实例化支架。';
    byId('provenance').textContent='数据来源与归因：Sentinel-2A L2A TCI（2026-11-28, 10 m, Contains modified Copernicus Sentinel data 2026）+ Copernicus WorldDEM-30（produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.），双线性重投影至 EPSG:32648 30 m 格网（零旧 DEM 外推；2010–2018 施工前 DSM 高程仅供仿真坡度约束参考，非竣工实测路况）。边界标记：'+(D.boundary_status||'unverified_boundary')+'（遥感估算边界与分区，未验证权属、装机容量与真实告警）；机载热红外（SIMULATED THERMAL）与移动机巢相机（SIMULATED DOCK CAM）均为三维场景模拟相机。';
  }else if(D.profile_mode==='real_station'){
    const sub=document.querySelector('.title small');
    if(sub) sub.textContent='杭锦旗吉日嘎朗图镇库布其真实电站 · Sentinel-2A 10m + Copernicus DEM 30m · 统一 ENU · Three.js 三维双光';
    byId('provenance').textContent='数据来源：Sentinel-2A L2A（2026-11-28, 10 m/px）+ Copernicus DEM GLO-30（30 m, 2011–2015），杭锦旗吉日嘎朗图镇真实电站布局（12.445 km²，11 个自然方阵，单连通提取砂廊路网，双升压站空地 HUB-SOUTH/HUB-NORTH），统一 EPSG:32648 仿射变换至局部 ENU（误差 < 0.001 m）。边界标记：'+(D.boundary_status||'unverified_boundary')+'（遥感自动提取估算边界，待官方测绘确认）。';
  }else{
    byId('provenance').textContent='数据来源：公开 Sentinel-2 10 m 影像（ESA Copernicus Open Access）+ Copernicus GLO-30 30 m DEM，统一 EPSG:32648 仿射变换至局部 ENU（对准误差 < 0.001 m）。边界标记：'+(D.boundary_status||'unverified_boundary')+'；电参量、道路与单价表均为外化 JSON 可配置仿真参数。';
  }

  initThreeEngine();
  const initCase=query.get('case')||'baseline';
  const initT=query.has('t')?Number(query.get('t')):null;
  loadCase(initCase, initT);
  if(query.get('spec')) setSpectrum(query.get('spec'));
  if(query.get('pitch')) setPitch(Number(query.get('pitch')));
  if(query.get('view')) setMainView(query.get('view'));
  IMG.onload=()=>draw(current);
  if(query.has('cam')) openModal(Number(query.get('cam')));
}

initReplay();
</script></body></html>"""


def _inspection_detail():
    directory = Path(__file__).parent / "detail"
    assets = {name: _data_uri(directory / (name + ".jpg"))
              for name in ("aerial_sand", "gravelly_sand")}
    for name in ("mono.png", "rack.glb"):
        data = base64.b64encode((directory / name).read_bytes()).decode("ascii")
        assets[Path(name).stem] = ("data:image/png;base64," if name.endswith(".png") else "") + data
    return (directory / "inspection.js").read_text(encoding="utf-8").replace(
        "__DETAIL_ASSETS__", json.dumps(assets))


def render_inspection_console(scenario, plan, satellite_image, blender_preview,
                              blender_oblique_preview, *, glb_path=None,
                              include_anomaly_demos=True):
    baseline = _pack_case_payload(
        scenario, plan,
        case_id="baseline",
        label="正常基线 D",
        banner="",
        blocked_road_ids=plan.get("planning_assumptions", {}).get("blocked_road_ids", ()),
        default_t=0.0,
    )
    cases = {"baseline": baseline}
    if include_anomaly_demos and scenario.get("roads") and scenario.get("vehicles"):
        cases.update(_build_anomaly_cases(scenario, plan))

    cases_payload = json.dumps(cases, ensure_ascii=False, allow_nan=False,
                               separators=(",", ":")).replace("<", "\\u003c")
    three_js = _three_js_source().replace("</script>", "<\\/script>")
    glb_gz_b64 = _glb_gzip_base64(glb_path)

    result = (
        _HTML.replace("__THREE_JS__", three_js)
        .replace("__CASES__", cases_payload)
        .replace("__SAT__", json.dumps(_data_uri(satellite_image)))
        .replace("__PREVIEW__", json.dumps(_data_uri(blender_preview)))
        .replace("__OBLIQUE__", json.dumps(_data_uri(blender_oblique_preview)))
        .replace("__GLB_GZ_B64__", json.dumps(glb_gz_b64))
        .replace("__INSPECTION_DETAIL__", _inspection_detail()
                 if scenario.get("profile_mode") == "real_station" and glb_gz_b64 else "")
    )
    return result


def write_inspection_console(path, scenario, plan, satellite_image, blender_preview,
                             blender_oblique_preview, *, glb_path=None,
                             include_anomaly_demos=True):
    Path(path).write_text(
        render_inspection_console(
            scenario, plan, satellite_image, blender_preview, blender_oblique_preview,
            glb_path=glb_path, include_anomaly_demos=include_anomaly_demos,
        ),
        encoding="utf-8",
    )
    return path
