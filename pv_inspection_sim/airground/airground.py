"""Stage-0 telemetry cleaning, L0-L3 4-level alarm screening, spatial bundling,
and stop-level air-ground scheduling.
"""
from __future__ import annotations

import copy
import math
import statistics

from pv_inspection_sim.core import Planner, simulate

from .model import distance, plan_metrics, shortest_route, shortest_terrain_route, shortest_time_route


def _elevation(scenario, x, y):
    terrain = scenario["terrain"]
    res = float(terrain["resolution_m"])
    grid = terrain["elevation_m"]
    rows, cols = len(grid), len(grid[0])
    fx = max(0.0, min(cols - 1, x / res))
    fy = max(0.0, min(rows - 1, y / res))
    x0, y0 = int(fx), int(fy)
    x1, y1 = min(x0 + 1, cols - 1), min(y0 + 1, rows - 1)
    dx, dy = fx - x0, fy - y0
    return ((1 - dx) * (1 - dy) * grid[y0][x0] + dx * (1 - dy) * grid[y0][x1]
            + (1 - dx) * dy * grid[y1][x0] + dx * dy * grid[y1][x1])


def _detect_cloud_common_mode(observed, irradiance_min):
    """Detect common-mode cloud shading drops across neighboring inverters/strings.

    Returns (is_cloud_common_mode, filtered_assets_set, detail_dict).
    Triggers when:
      1. Explicit cloud flag is set on an asset, OR
      2. Across >= 2 assets (or >= 2 MPPTs with >= 6 valid strings), >= 60% of
         valid strings drop below 0.85 of design reference uniformly
         (stdev < 0.08) while staying close to their MPPT peer median
         (median |peer_ratio - 1| <= 0.10).
    """
    explicit_cloud_assets = set()
    all_ratios = []
    all_peer_devs = []
    asset_ids_valid = set()
    mppt_ids_valid = set()

    for asset_id, asset in observed.items():
        if not isinstance(asset, dict) or "strings" not in asset:
            continue
        if asset.get("cloud_transient") or asset.get("cloud_shading"):
            explicit_cloud_assets.add(asset_id)
            continue
        by_mppt = {}
        for sid, sample in asset["strings"].items():
            if any(sample.get(k) is None or not math.isfinite(float(sample[k]))
                   for k in ("current_a", "voltage_v", "irradiance_w_m2")):
                continue
            if float(sample.get("irradiance_w_m2", 0.0)) < irradiance_min:
                continue
            mppt = sample.get("mppt_id", asset_id)
            by_mppt.setdefault(mppt, []).append((sid, sample))
        for mppt_id, members in by_mppt.items():
            currents = sorted(float(s["current_a"]) for _, s in members)
            if not currents:
                continue
            med = (currents[len(currents) // 2] if len(currents) % 2 else
                   (currents[len(currents) // 2 - 1] + currents[len(currents) // 2]) / 2)
            asset_ids_valid.add(asset_id)
            mppt_ids_valid.add((asset_id, mppt_id))
            for _, sample in members:
                val = float(sample["current_a"])
                ref = max(1e-6, float(sample.get("reference_current_a", 0.0)))
                all_ratios.append(val / ref)
                all_peer_devs.append(abs((val / max(med, 1e-6)) - 1.0))

    site_cloud = False
    detail = {"explicit_cloud_assets": sorted(explicit_cloud_assets)}
    if len(all_ratios) >= 6 and (len(asset_ids_valid) >= 2 or len(mppt_ids_valid) >= 2):
        dropped_frac = sum(r < 0.85 for r in all_ratios) / len(all_ratios)
        med_ratio = statistics.median(all_ratios)
        std_ratio = statistics.pstdev(all_ratios)
        med_peer_dev = statistics.median(all_peer_devs)
        if dropped_frac >= 0.60 and med_ratio < 0.85 and std_ratio < 0.08 and med_peer_dev <= 0.10:
            site_cloud = True
            detail.update(
                dropped_fraction=round(dropped_frac, 4),
                median_design_ratio=round(med_ratio, 4),
                std_design_ratio=round(std_ratio, 4),
                median_peer_deviation=round(med_peer_dev, 4),
            )
    return site_cloud, explicit_cloud_assets, detail


def screen_alarms(telemetry, *, low_current_ratio=None, open_circuit_ratio=0.05,
                  voltage_drop_ratio=0.12, persistence=2, irradiance_min=250.0,
                  release_time_s=0.0, l1_drop_threshold=0.50, l2_drop_threshold=0.15,
                  l3_drop_threshold=0.05, extreme_wind_mps=15.0,
                  overtemp_threshold_c=75.0):
    """Stage-0 telemetry cleaning + L0-L3 4-level alarm engine.

    Stage-0 cleaning filters:
      - AGC/AVC grid curtailment flags
      - Cloud common-mode drop (explicit flag or cross-inverter uniform drop)
      - Extreme wind / sandstorm gating (flags post_disaster_l0_recommended)

    4-level alarm classification (ground truth is never read):
      - L1 (Emergency Red): >50% current/power drop, open circuit, DC arc,
        combiner overtemp, inverter offline, branch short (<=2h SLA, priority 100)
      - L2 (Moderate Yellow): 15%-50% persistent drop or >=12% voltage drop
        (24-48h targeted recheck, priority 80, triggers L3 spatial bundling)
      - L3 (Advisory Blue): 5%-15% slow decay -> routed to ``pending_l3_pool``
        with ``solo_flight_prohibited=True`` (ZERO solo flights)
      - L0 (Routine Green): periodic or post-disaster sweep handled in build_tasks
    """
    if low_current_ratio is not None:
        # Backward-compatible override if caller passes explicit low_current_ratio
        l2_drop_threshold = max(0.05, min(l1_drop_threshold - 1e-6, 1.0 - float(low_current_ratio)))
    series = telemetry.get("series") or [telemetry]
    if telemetry.get("additional_observations"):
        series = list(series) + list(telemetry["additional_observations"])
    if int(persistence) < 1:
        raise ValueError("persistence must be positive")

    seen = {}
    insufficient = set()
    per_snapshot = []
    stage0_stats = {
        "total_snapshots": len(series),
        "filtered_snapshots": 0,
        "filtered_strings": 0,
        "reasons": {
            "agc_avc_curtailment": 0,
            "cloud_common_mode": 0,
            "extreme_weather_sandstorm": 0,
        },
        "post_disaster_l0_recommended": False,
        "details": [],
    }

    for index, snapshot in enumerate(series):
        observed = snapshot.get("observed", snapshot)
        # --- Stage 0: Snapshot-level meteorological & grid curtailment gating ---
        is_curtailed = bool(
            snapshot.get("agc_curtailment")
            or snapshot.get("avc_curtailment")
            or float(snapshot.get("curtailment_ratio", 0.0) or 0.0) > 0.0
        )
        wind_mps = float(snapshot.get("wind_speed_mps", 0.0) or 0.0)
        vis_m = snapshot.get("visibility_m")
        is_sandstorm = bool(
            snapshot.get("sandstorm")
            or snapshot.get("weather_event") in ("sandstorm", "extreme_wind", "hail")
            or wind_mps >= float(extreme_wind_mps)
            or (vis_m is not None and float(vis_m) < 500.0)
        )
        explicit_snap_cloud = bool(
            snapshot.get("cloud_transient") or snapshot.get("cloud_shading")
        )

        if is_curtailed or is_sandstorm or explicit_snap_cloud:
            stage0_stats["filtered_snapshots"] += 1
            reason = ("agc_avc_curtailment" if is_curtailed else
                      "extreme_weather_sandstorm" if is_sandstorm else "cloud_common_mode")
            stage0_stats["reasons"][reason] += 1
            if is_sandstorm:
                stage0_stats["post_disaster_l0_recommended"] = True
            stage0_stats["details"].append({"snapshot_index": index, "reason": reason})
            per_snapshot.append(0)
            # Reset active streaks across gated invalid operating conditions
            for sid in seen:
                seen[sid]["streak"] = 0
            continue

        site_cloud, explicit_cloud_assets, cloud_detail = _detect_cloud_common_mode(
            observed, irradiance_min
        )
        if site_cloud:
            stage0_stats["filtered_snapshots"] += 1
            stage0_stats["reasons"]["cloud_common_mode"] += 1
            stage0_stats["details"].append(
                {"snapshot_index": index, "reason": "cloud_common_mode", **cloud_detail}
            )
            per_snapshot.append(0)
            for sid in seen:
                seen[sid]["streak"] = 0
            continue

        current = {}
        for asset_id, asset in observed.items():
            if not isinstance(asset, dict) or "strings" not in asset:
                continue
            if asset.get("agc_curtailment") or asset.get("avc_curtailment") or float(asset.get("curtailment_ratio", 0.0) or 0.0) > 0:
                stage0_stats["filtered_strings"] += len(asset["strings"])
                stage0_stats["reasons"]["agc_avc_curtailment"] += 1
                continue
            if asset_id in explicit_cloud_assets:
                stage0_stats["filtered_strings"] += len(asset["strings"])
                stage0_stats["reasons"]["cloud_common_mode"] += 1
                continue

            by_mppt = {}
            for sid, sample in asset["strings"].items():
                by_mppt.setdefault(sample.get("mppt_id", asset_id), []).append((sid, sample))
            for mppt_id, members in by_mppt.items():
                currents = sorted(
                    float(s["current_a"]) for _, s in members
                    if s.get("current_a") is not None
                    and math.isfinite(float(s["current_a"]))
                    and float(s.get("irradiance_w_m2", 0)) >= irradiance_min
                )
                median = (currents[len(currents) // 2] if len(currents) % 2 else
                          (currents[len(currents) // 2 - 1] + currents[len(currents) // 2]) / 2
                          if currents else 0.0)
                for sid, sample in members:
                    if sample.get("agc_curtailment") or sample.get("avc_curtailment"):
                        stage0_stats["filtered_strings"] += 1
                        stage0_stats["reasons"]["agc_avc_curtailment"] += 1
                        continue
                    if sample.get("cloud_transient") or sample.get("cloud_shading"):
                        stage0_stats["filtered_strings"] += 1
                        stage0_stats["reasons"]["cloud_common_mode"] += 1
                        continue

                    # Check immediate L1 safety hazards even before irradiance check
                    dc_arc = bool(sample.get("dc_arc") or asset.get("dc_arc"))
                    overtemp = float(sample.get("combiner_temp_c", asset.get("combiner_temp_c", 0.0)) or 0.0) >= float(overtemp_threshold_c)
                    inv_offline = bool(sample.get("inverter_offline") or asset.get("inverter_offline"))
                    branch_short = bool(sample.get("branch_short"))
                    cluster_id = sample.get("cluster_id")
                    if dc_arc or overtemp or inv_offline or branch_short:
                        hkind = ("dc_arc_fault" if dc_arc else
                                 "combiner_overtemp" if overtemp else
                                 "branch_short" if branch_short else "inverter_offline")
                        current[sid] = {
                            "asset_id": asset_id, "mppt_id": mppt_id, "cluster_id": cluster_id,
                            "kind": hkind, "alarm_level": "L1", "severity": "major",
                            "evidence": {"hazard_flag": hkind, "rule": "L1_safety_hazard_gate"},
                        }
                        continue

                    if any(sample.get(k) is None or not math.isfinite(float(sample[k]))
                           for k in ("current_a", "voltage_v", "irradiance_w_m2")):
                        insufficient.add(asset_id)
                        current[sid] = {
                            "asset_id": asset_id, "mppt_id": mppt_id, "cluster_id": cluster_id,
                            "kind": "missing_data", "alarm_level": "L2", "severity": "warning",
                            "evidence": {"status": "missing"},
                        }
                        continue

                    irradiance = float(sample.get("irradiance_w_m2", 0))
                    if irradiance < irradiance_min:
                        insufficient.add(asset_id)
                        continue

                    value = float(sample["current_a"])
                    design_ref = max(1e-6, float(sample.get("reference_current_a", 0)))
                    peer_ratio = value / max(median, 1e-6) if median > 1e-6 else (value / design_ref)
                    design_ratio = value / design_ref
                    effective_ratio = min(design_ratio, peer_ratio)
                    drop_ratio = max(0.0, 1.0 - effective_ratio)
                    voltage_ratio = float(sample["voltage_v"]) / max(float(asset.get("mppt_voltage_v", 1)), 1e-6)

                    kind = None
                    level = None
                    severity = None
                    if effective_ratio <= open_circuit_ratio:
                        kind, level, severity = "open_circuit_suspected", "L1", "major"
                    elif drop_ratio > float(l1_drop_threshold):
                        kind, level, severity = "severe_current_drop", "L1", "major"
                    elif drop_ratio > float(l2_drop_threshold):
                        kind, level, severity = "low_current_suspected", "L2", "warning"
                    elif voltage_ratio <= 1.0 - float(voltage_drop_ratio):
                        kind, level, severity = "voltage_drop_suspected", "L2", "warning"
                    elif drop_ratio > float(l3_drop_threshold):
                        kind, level, severity = "slow_decay_suspected", "L3", "advisory"

                    if kind:
                        current[sid] = {
                            "asset_id": asset_id, "mppt_id": mppt_id, "cluster_id": cluster_id,
                            "kind": kind, "alarm_level": level, "severity": severity,
                            "evidence": {
                                "current_a": value,
                                "design_reference_current_a": round(design_ref, 3),
                                "design_ratio": round(design_ratio, 4),
                                "peer_median_current_a": round(median, 4),
                                "peer_ratio": round(peer_ratio, 4),
                                "drop_ratio": round(drop_ratio, 4),
                                "voltage_ratio": round(voltage_ratio, 4),
                                "irradiance_w_m2": irradiance,
                                "rule": "stage0_cleaned + L0-L3 design/peer median, persistence gated",
                            },
                        }
        per_snapshot.append(len(current))
        for sid, anomaly in current.items():
            entry = seen.setdefault(sid, {"anomaly": anomaly, "streak": 0})
            if any(entry["anomaly"][field] != anomaly[field]
                   for field in ("kind", "asset_id", "mppt_id", "alarm_level")):
                entry["streak"] = 0
            entry["streak"] += 1
            entry["anomaly"] = anomaly
        for sid in seen:
            if sid not in current:
                seen[sid]["streak"] = 0

    alarms = []
    pending_l3_pool = []
    for sid, entry in sorted(seen.items()):
        if entry["streak"] < int(persistence):
            continue
        anomaly = entry["anomaly"]
        level = anomaly["alarm_level"]
        if level == "L1":
            priority = 100
            deadline_offset = 7200.0   # <= 2h emergency air-ground response
            sensor = "thermal"
        elif level == "L2":
            priority = 80
            deadline_offset = 86400.0  # 24-48h targeted recheck + trigger L3 bundling
            sensor = "thermal" if anomaly["kind"] == "voltage_drop_suspected" else "rgb"
        else:
            priority = 20
            deadline_offset = 604800.0  # weekly / ride-share only
            sensor = "rgb"

        record = {
            "alarm_id": f"ALM-{sid}",
            "asset_id": anomaly["asset_id"],
            "cluster_id": anomaly.get("cluster_id"),
            "string_id": sid,
            "mppt_id": anomaly["mppt_id"],
            "kind": anomaly["kind"],
            "alarm_level": level,
            "severity": anomaly["severity"],
            "priority": priority,
            "release_time_s": float(release_time_s),
            "deadline_s": float(release_time_s) + deadline_offset,
            "sensor": sensor,
            "solo_flight_prohibited": level == "L3",
            "evidence": anomaly["evidence"],
            "persistence_snapshots": entry["streak"],
            "data_source": "simulated_observable_telemetry",
        }
        if level == "L3":
            pending_l3_pool.append(record)
        else:
            alarms.append(record)

    level_counts = {
        "L1": sum(1 for a in alarms if a["alarm_level"] == "L1"),
        "L2": sum(1 for a in alarms if a["alarm_level"] == "L2"),
        "L3": len(pending_l3_pool),
    }
    return {
        "data_source": "screening_rule_v2_4level",
        "parameters": {
            "l1_drop_threshold": l1_drop_threshold,
            "l2_drop_threshold": l2_drop_threshold,
            "l3_drop_threshold": l3_drop_threshold,
            "open_circuit_ratio": open_circuit_ratio,
            "voltage_drop_ratio": voltage_drop_ratio,
            "persistence": persistence,
            "irradiance_min": irradiance_min,
            "extreme_wind_mps": extreme_wind_mps,
            "release_time_s": release_time_s,
        },
        "stage0_cleaning": stage0_stats,
        "snapshots": len(series),
        "anomalies_per_snapshot": per_snapshot,
        "alarms": alarms,
        "pending_l3_pool": pending_l3_pool,
        "stats": {
            "alarm_count": len(alarms),
            "level_counts": level_counts,
            "pending_l3_count": len(pending_l3_pool),
            "pending_l3_asset_ids": sorted({a["asset_id"] for a in pending_l3_pool}),
            "affected_asset_count": len({a["asset_id"] for a in alarms}),
            "affected_asset_ids": sorted({a["asset_id"] for a in alarms}),
            "insufficient_observation_asset_ids": sorted(insufficient),
            "observation_string_count": sum(
                len(v.get("strings", {})) for v in series[-1].get("observed", {}).values()
                if isinstance(v, dict)
            ),
            "stage0_filtered_snapshots": stage0_stats["filtered_snapshots"],
            "stage0_filtered_strings": stage0_stats["filtered_strings"],
            "post_disaster_l0_recommended": stage0_stats["post_disaster_l0_recommended"],
        },
    }


def due_asset_ids(scenario, *, max_scan_age_days=5.0):
    return {a["asset_id"] for a in scenario["assets"]
            if float(a.get("last_scan_age_days", 0)) >= float(max_scan_age_days)}


def _cluster_target_geometry(asset, alarm_records):
    """Build targeted sub-cluster polygons over only the alarmed string-clusters."""
    clusters = asset.get("clusters")
    if not clusters:
        return None, [], [], asset.get("center_xy_m")
    by_cid = {c["cluster_id"]: c for c in clusters}
    s2c = asset.get("string_to_cluster", {})
    cids = sorted({
        a.get("cluster_id") or s2c.get(a.get("string_id"))
        for a in alarm_records
        if (a.get("cluster_id") or s2c.get(a.get("string_id"))) in by_cid
    })
    if not cids:
        return None, [], [], asset.get("center_xy_m")
    chosen = [by_cid[cid] for cid in cids]
    cluster_polys = [copy.deepcopy(c["polygon_xy_m"]) for c in chosen]
    xmin = min(c["bounds_enu_m"][0] for c in chosen)
    ymin = min(c["bounds_enu_m"][1] for c in chosen)
    xmax = max(c["bounds_enu_m"][2] for c in chosen)
    ymax = max(c["bounds_enu_m"][3] for c in chosen)
    bbox_poly = [[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax], [xmin, ymin]]
    center = [round((xmin + xmax) / 2.0, 3), round((ymin + ymax) / 2.0, 3)]
    return bbox_poly, cluster_polys, cids, center


def build_tasks(scenario, screening, *, screened=False, max_scan_age_days=5.0,
                post_disaster_sweep=False, use_string_cluster_recheck=None):
    """Build L0/L1/L2 flight tasks, ground definitions, deferred list, and L3 pool.

    L3 items are NEVER emitted as solo flight tasks; they are returned in the
    optional L3 ride-share list only for spatial bundling within existing sorties.
    """
    if use_string_cluster_recheck is None:
        use_string_cluster_recheck = bool(
            scenario.get("assumptions", {}).get("use_string_cluster_recheck", False)
        )
    alarms = {}
    for alarm in screening["alarms"]:
        alarms.setdefault(alarm["asset_id"], []).append(alarm)
    l3_by_asset = {}
    for item in screening.get("pending_l3_pool", []):
        l3_by_asset.setdefault(item["asset_id"], []).append(item)

    due = due_asset_ids(scenario, max_scan_age_days=max_scan_age_days)
    if post_disaster_sweep or screening.get("stage0_cleaning", {}).get("post_disaster_l0_recommended"):
        due = {a["asset_id"] for a in scenario["assets"]}

    tasks, deferred = [], []
    for asset in scenario["assets"]:
        aid = asset["asset_id"]
        asset_alarms = sorted(alarms.get(aid, []), key=lambda a: (-a["priority"], a["alarm_id"]))
        is_due = aid in due
        if asset_alarms:
            primary = asset_alarms[0]
            sensors = {a["sensor"] for a in asset_alarms}
            highest_level = "L1" if any(a.get("alarm_level") == "L1" for a in asset_alarms) else "L2"
            target_poly, target_cluster_polys, target_cids, target_center = (
                _cluster_target_geometry(asset, asset_alarms)
                if use_string_cluster_recheck else (None, [], [], asset.get("center_xy_m"))
            )
            task_obj = {
                "task_id": f"RECHECK-{aid}",
                "asset_ids": [aid],
                "type": "anomaly_recheck",
                "alarm_level": highest_level,
                "priority": max(a["priority"] for a in asset_alarms),
                "release_time_s": max(a["release_time_s"] for a in asset_alarms),
                "deadline_s": min(a["deadline_s"] for a in asset_alarms),
                "sensor": "thermal" if "thermal" in sensors else primary["sensor"],
                "required_sensors": sorted(sensors),
                "service_s": 45.0,
                "alarm_id": primary["alarm_id"],
                "alarm_ids": [a["alarm_id"] for a in asset_alarms],
                "alarm_kinds": [a["kind"] for a in asset_alarms],
                "alarm_evidence": [
                    {"alarm_id": a["alarm_id"], "string_id": a["string_id"],
                     "cluster_id": a.get("cluster_id"), "alarm_level": a.get("alarm_level"),
                     "kind": a["kind"], "evidence": a["evidence"]}
                    for a in asset_alarms
                ],
                "completion_condition": "simulated_evidence_accepted",
            }
            if target_poly is not None:
                task_obj["target_cluster_ids"] = target_cids
                task_obj["target_cluster_polygons_xy_m"] = target_cluster_polys
                task_obj["target_polygon_xy_m"] = target_poly
                task_obj["target_center_xy_m"] = target_center
                task_obj["granularity"] = "string_cluster"
            tasks.append(task_obj)

        if not screened or is_due:
            tasks.append({
                "task_id": f"ROUTINE-{aid}",
                "asset_ids": [aid],
                "type": "routine_coverage",
                "alarm_level": "L0",
                "priority": 50 if is_due else 30,
                "release_time_s": 0.0,
                "deadline_s": 86400.0,
                "sensor": "rgb",
                "service_s": 0.0,
                "periodic_due": is_due,
                "last_scan_age_days": asset["last_scan_age_days"],
                "completion_condition": "effective_coverage>=0.98",
            })
        elif not asset_alarms:
            insufficient = aid in screening["stats"].get("insufficient_observation_asset_ids", [])
            has_l3 = aid in l3_by_asset
            reason = ("pending_l3_pool_no_solo_flight" if has_l3 else
                      "observation_insufficient" if insufficient else
                      "not_due_and_no_observable_alarm")
            deferred.append({
                "task_id": f"ROUTINE-{aid}",
                "asset_id": aid,
                "reason": reason,
                "l3_alarm_count": len(l3_by_asset.get(aid, [])),
                "last_scan_age_days": asset["last_scan_age_days"],
            })
    return tasks, _ground_definitions(tasks), deferred


def build_l3_rideshare_candidates(scenario, screening):
    """Build candidate L3 ride-share tasks from pending_l3_pool (zero solo flights)."""
    l3_by_asset = {}
    for item in screening.get("pending_l3_pool", []):
        l3_by_asset.setdefault(item["asset_id"], []).append(item)
    candidates = []
    for asset in scenario["assets"]:
        aid = asset["asset_id"]
        items = l3_by_asset.get(aid)
        if not items:
            continue
        target_poly, target_cluster_polys, target_cids, target_center = _cluster_target_geometry(asset, items)
        candidates.append({
            "task_id": f"L3-RIDESHARE-{aid}",
            "asset_ids": [aid],
            "type": "l3_rideshare",
            "alarm_level": "L3",
            "solo_flight_prohibited": True,
            "priority": 20,
            "release_time_s": max(a["release_time_s"] for a in items),
            "deadline_s": min(a["deadline_s"] for a in items),
            "sensor": "rgb",
            "required_sensors": ["rgb"],
            "service_s": 15.0,
            "alarm_id": items[0]["alarm_id"],
            "alarm_ids": [a["alarm_id"] for a in items],
            "alarm_kinds": [a["kind"] for a in items],
            "target_cluster_ids": target_cids,
            "target_cluster_polygons_xy_m": target_cluster_polys,
            "target_polygon_xy_m": target_poly or asset["polygon_xy_m"],
            "target_center_xy_m": target_center or asset["center_xy_m"],
            "granularity": "string_cluster" if target_poly is not None else "cell",
            "completion_condition": "simulated_evidence_accepted",
        })
    return candidates


def _ground_definitions(tasks):
    """Define the independent ground checks for assets in the selected scope."""
    ground = []
    for aid in sorted({aid for task in tasks for aid in task.get("asset_ids", [])}):
        ground.append({"task_id": f"GROUND-{aid}-CABLE", "asset_id": aid,
                       "kind": "under_panel_cable", "required": True,
                       "data_source": "synthetic"})
        ground.append({"task_id": f"GROUND-{aid}-COMBINER", "asset_id": aid,
                       "kind": "combiner_box", "required": True,
                       "data_source": "synthetic"})
    return ground


def _point_on_road(point, road):
    """Return whether a point lies on one of the road's segments."""
    pts = road["polyline_xy_m"]
    for a, b in zip(pts, pts[1:]):
        if abs((b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])) > 1e-6:
            continue
        if (min(a[0], b[0]) - 1e-6 <= point[0] <= max(a[0], b[0]) + 1e-6 and
                min(a[1], b[1]) - 1e-6 <= point[1] <= max(a[1], b[1]) + 1e-6):
            return True
    return False


def _terrain_slope_deg_at(scenario, x, y):
    """Compute local DEM ground slope (degrees) from scenario['terrain'] grid."""
    terrain = scenario["terrain"]
    res = max(1.0, float(terrain["resolution_m"]))
    grid = terrain["elevation_m"]
    rows, cols = len(grid), len(grid[0])
    w = (cols - 1) * res
    h = (rows - 1) * res
    dx = min(res, w * 0.25) if w > 0 else res
    dy = min(res, h * 0.25) if h > 0 else res
    x0, x1 = max(0.0, x - dx), min(w, x + dx)
    y0, y1 = max(0.0, y - dy), min(h, y + dy)
    gx = (_elevation(scenario, x1, y) - _elevation(scenario, x0, y)) / max(1e-3, x1 - x0)
    gy = (_elevation(scenario, x, y1) - _elevation(scenario, x, y0)) / max(1e-3, y1 - y0)
    return round(math.degrees(math.atan(math.hypot(gx, gy))), 3)


def _edge_slope_profile(scenario, a_xy, b_xy, *, step_m=None,
                        steep_thresh=1.2, derate_per_deg=0.08,
                        penalty_thresh=3.0, excess_penalty_w=0.20,
                        severe_grade_w=0.60, slope_penalty_enabled=False,
                        legacy_penalty_weight=None):
    """Sample actual ENU edge longitudinal grade at terrain grid resolution (e.g. 30 m).

    Strictly separates physical driving-time speed derate (``derate_time_factor``)
    from soft steep-grade routing penalty (``slope_penalty_s``), and always computes
    true ``peak_slope_deg`` (max sampled grade) alongside ``p95_slope_deg`` and
    ``mean_slope_deg`` so short steep grades are never hidden behind P95 or averages.
    """
    seg_len = distance(a_xy, b_xy)
    if seg_len < 1e-3:
        return {
            "mean_slope_deg": 0.0,
            "p95_slope_deg": 0.0,
            "peak_slope_deg": 0.0,
            "steep_gt3_m": 0.0,
            "steep_gt5_m": 0.0,
            "excess_gt3_deg_m": 0.0,
            "derate_time_factor": 1.0,
            "slope_penalty_s": 0.0,
            "grade_samples": (),
        }
    terrain_res = max(5.0, float(scenario.get("terrain", {}).get("resolution_m", 30.0)))
    eff_step = float(step_m) if step_m is not None else terrain_res
    n = max(1, int(math.ceil(seg_len / max(5.0, eff_step))))
    ds = seg_len / n
    zs = [
        _elevation(
            scenario,
            a_xy[0] + (b_xy[0] - a_xy[0]) * (k / n),
            a_xy[1] + (b_xy[1] - a_xy[1]) * (k / n),
        )
        for k in range(n + 1)
    ]
    grades = [
        math.degrees(math.atan(abs(zs[k + 1] - zs[k]) / max(1e-6, ds)))
        for k in range(n)
    ]
    ordered = sorted(grades)
    mean_sl = sum(grades) / n
    p95_idx = min(n - 1, int(math.ceil(0.95 * n)) - 1)
    p95_sl = ordered[max(0, p95_idx)]
    peak_sl = ordered[-1]
    gt3_m = sum(ds for g in grades if g > 3.0)
    gt5_m = sum(ds for g in grades if g > 5.0)
    ex3_dm = sum(max(0.0, g - penalty_thresh) * ds for g in grades)
    derate_sum = sum((1.0 + max(0.0, g - steep_thresh) * derate_per_deg) * ds for g in grades)
    derate_factor = derate_sum / seg_len

    slope_pen = 0.0
    if slope_penalty_enabled:
        if excess_penalty_w is not None or severe_grade_w is not None:
            slope_pen = (
                float(excess_penalty_w or 0.0) * ex3_dm
                + float(severe_grade_w or 0.0) * gt5_m
            )
        elif legacy_penalty_weight is not None:
            slope_pen = float(legacy_penalty_weight) * ex3_dm * 0.25

    return {
        "mean_slope_deg": round(mean_sl, 4),
        "p95_slope_deg": round(p95_sl, 4),
        "peak_slope_deg": round(peak_sl, 4),
        "steep_gt3_m": round(gt3_m, 3),
        "steep_gt5_m": round(gt5_m, 3),
        "excess_gt3_deg_m": round(ex3_dm, 3),
        "derate_time_factor": derate_factor,
        "slope_penalty_s": round(max(0.0, slope_pen), 6),
        "grade_samples": tuple((round(g, 3), round(ds, 3)) for g in grades),
    }


def _edge_slope_from_terrain(scenario, a_xy, b_xy, step_m=30.0):
    """Compute longitudinal road grade along edge a_xy -> b_xy (mean, p95, peak)."""
    prof = _edge_slope_profile(scenario, a_xy, b_xy, step_m=step_m)
    return round(prof["mean_slope_deg"], 3), round(prof["p95_slope_deg"], 3), round(prof["peak_slope_deg"], 3)


def _stop_slope_deg(scenario, stop):
    if stop.get("parking_slope_deg") is not None:
        return float(stop["parking_slope_deg"])
    pos = stop["position_m"]
    return _terrain_slope_deg_at(scenario, float(pos[0]), float(pos[1]))


def _stop_is_parking_compliant(scenario, stop, max_parking_slope_deg=None):
    if not stop.get("accessible", True):
        return False
    if max_parking_slope_deg is None:
        return True
    return _stop_slope_deg(scenario, stop) <= float(max_parking_slope_deg) + 1e-6


def _graph(scenario, blocked_road_ids=(), *, terrain_constraints=None, ignore_max_slope=False):
    """Build the runtime road graph with strict blocked-road & peak-grade exclusion.

    When ``terrain_constraints`` is configured, every edge is sampled on the
    scenario terrain grid (e.g. 30 m) so:
      - Hard traversability checks true ``peak_slope_deg <= max_traversable_slope_deg``
        (never P95, never misses short steep grades).
      - Physical travel time (``derate_time_factor``) is ALWAYS separated from soft
        steep-grade routing penalty (``slope_penalty_s``, 0 when slope routing off).
    """
    blocked = set(blocked_road_ids)
    nodes = scenario["road_graph"]["nodes"]
    t_cons = terrain_constraints if terrain_constraints is not None else (scenario.get("terrain_constraints") or {})
    has_terrain_model = bool(t_cons) and any(
        k in t_cons for k in (
            "enable_slope_routing", "max_traversable_slope_deg",
            "slope_speed_derate_per_deg", "steep_excess_penalty_s_per_deg_m",
        )
    )
    slope_enabled = bool(t_cons.get("enable_slope_routing", False))
    step_m = t_cons.get("slope_sampling_step_m")
    steep_thresh = float(t_cons.get("steep_grade_threshold_deg", 1.2))
    derate_per_deg = float(t_cons.get("slope_speed_derate_per_deg", 0.08))
    penalty_thresh = float(t_cons.get("steep_penalty_threshold_deg", 3.0))
    excess_w = t_cons.get("steep_excess_penalty_s_per_deg_m")
    severe_w = t_cons.get("severe_grade_penalty_s_per_m")
    legacy_w = t_cons.get("slope_penalty_weight")
    if excess_w is None and severe_w is None and slope_enabled:
        excess_w = 0.20
        severe_w = 0.60
    max_trav_raw = t_cons.get("max_traversable_slope_deg")
    max_trav_slope = (
        None if (ignore_max_slope or max_trav_raw is None) else float(max_trav_raw)
    )

    graph = {}
    for road in scenario["roads"]:
        road_id = road["road_id"]
        if road_id in blocked:
            continue
        road_speed = float(road.get("speed_mps", 0.0) or 0.0)
        road_class = road.get("road_class", "standard")
        for a, b in scenario.get("road_edges", {}).get(road_id, []):
            length = distance(nodes[a], nodes[b])
            if has_terrain_model:
                prof = _edge_slope_profile(
                    scenario, nodes[a], nodes[b],
                    step_m=step_m,
                    steep_thresh=steep_thresh,
                    derate_per_deg=derate_per_deg,
                    penalty_thresh=penalty_thresh,
                    excess_penalty_w=excess_w,
                    severe_grade_w=severe_w,
                    slope_penalty_enabled=slope_enabled,
                    legacy_penalty_weight=legacy_w,
                )
                # Hard traversability ALWAYS checks actual peak sampled longitudinal grade
                if max_trav_slope is not None and prof["peak_slope_deg"] > max_trav_slope + 1e-6:
                    continue
                base_spd = road_speed if road_speed > 0.0 else 8.0
                graph.setdefault(a, []).append((b, length, base_spd, road_class, prof))
                graph.setdefault(b, []).append((a, length, base_spd, road_class, prof))
            elif road_speed > 0.0:
                graph.setdefault(a, []).append((b, length, road_speed, road_class))
                graph.setdefault(b, []).append((a, length, road_speed, road_class))
            else:
                graph.setdefault(a, []).append((b, length))
                graph.setdefault(b, []).append((a, length))
    return graph


def _route(scenario, graph, start_node, end_node, *, vehicle_speed_mps=None):
    if vehicle_speed_mps is not None:
        result = shortest_terrain_route(graph, start_node, end_node, default_speed_mps=vehicle_speed_mps)
        if result is None:
            return None
        return {
            "distance_m": result["distance_m"],
            "travel_s": result["travel_s"],
            "routing_cost_s": result["routing_cost_s"],
            "slope_penalty_s": result["slope_penalty_s"],
            "mean_slope_deg": result["mean_slope_deg"],
            "p95_slope_deg": result.get("p95_slope_deg", result["max_slope_deg"]),
            "peak_slope_deg": result.get("peak_slope_deg", result["max_slope_deg"]),
            "max_slope_deg": result.get("peak_slope_deg", result["max_slope_deg"]),
            "steep_gt3_m": result.get("steep_gt3_m", 0.0),
            "steep_gt5_m": result.get("steep_gt5_m", 0.0),
            "excess_gt3_deg_m": result.get("excess_gt3_deg_m", 0.0),
            "node_ids": result["node_ids"],
            "road_classes": result["road_classes"],
            "polyline_xy_m": [scenario["road_graph"]["nodes"][n] for n in result["node_ids"]],
        }
    result = shortest_route(graph, start_node, end_node)
    if result is None:
        return None
    length, nodes = result
    return {"distance_m": length, "node_ids": nodes,
            "polyline_xy_m": [scenario["road_graph"]["nodes"][n] for n in nodes]}


def _strip_matched_altitude(scenario, uav, asset_or_poly):
    """Choose an altitude whose swath spacing divides the target height exactly."""
    base_alt = float(uav.get("inspection_altitude_m", 25.0))
    fov = float(uav.get("camera_fov_deg", 70.0))
    overlap = float(uav.get("side_overlap", 0.25))
    ring = asset_or_poly["polygon_xy_m"] if isinstance(asset_or_poly, dict) else asset_or_poly
    ys = [p[1] for p in ring]
    height = max(ys) - min(ys)
    nominal = 2 * base_alt * math.tan(math.radians(fov) / 2) * (1 - overlap)
    count = max(1, math.ceil(height / nominal))
    exact_spacing = height / count
    return exact_spacing / (2 * math.tan(math.radians(fov) / 2) * (1 - overlap)), count


def _is_full_cell_routine(task):
    """Return True ONLY for an unsplit full-cell routine_coverage task."""
    return (
        task.get("type") == "routine_coverage"
        and not task.get("split_parent_task_id")
        and not task.get("target_polygon_xy_m")
        and not task.get("target_cluster_polygons_xy_m")
    )


def _is_energy_failure_reason(reason):
    """Return True only when failure reason genuinely indicates a battery/energy limit."""
    if not reason:
        return False
    r = str(reason).lower()
    return "energy" in r or "battery" in r


def _effective_target_geom(scenario, task, force_full_cell=False):
    """Return the polygon & center a task needs covered (split part, cluster, or full cell)."""
    aid = task["asset_ids"][0]
    asset = scenario_asset(scenario, aid)
    if not force_full_cell and task.get("target_polygon_xy_m"):
        return task["target_polygon_xy_m"], task.get("target_center_xy_m", asset["center_xy_m"])
    return asset["polygon_xy_m"], asset["center_xy_m"]


def _task_target_rings(scenario, tasks):
    """Resolve the exact list of (aid, ring) geometries that a sortie must cover."""
    has_full_routine_on = {
        t["asset_ids"][0] for t in tasks if _is_full_cell_routine(t)
    }
    out = []
    seen_keys = set()
    for task in tasks:
        aid = task["asset_ids"][0]
        force_full = aid in has_full_routine_on
        if not force_full and task.get("target_cluster_polygons_xy_m"):
            polys = task["target_cluster_polygons_xy_m"]
        else:
            poly, _ = _effective_target_geom(scenario, task, force_full_cell=force_full)
            polys = [poly]
        for poly in polys:
            key = (aid, tuple((round(float(p[0]), 2), round(float(p[1]), 2)) for p in poly))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            out.append((aid, poly))
    return out


def _analytical_energy_estimate(scenario, base_pos, uav, tasks, altitude):
    """Fast analytical energy lower-bound & approximate Wh for pre-filtering oversized blocks.

    Returns ``(lower_bound_wh, approx_wh, usable_wh, transit_lb_wh)``.
    ``lower_bound_wh`` is strictly conservative so feasible sorties are NEVER falsely rejected;
    final accepted sorties ALWAYS pass full core.Planner + core.simulate independent replay.
    """
    from pv_inspection_sim.core import _area as _ring_area

    batt_wh = float(uav.get("battery_wh", 0.0))
    res_wh = float(uav.get("reserve_wh", 0.0))
    usable_wh = max(0.0, batt_wh - res_wh)
    speed = max(0.5, float(uav.get("cruise_speed_mps", 10.0)))
    cruise_w = float(uav.get("cruise_power_w", 240.0))
    hover_w = float(uav.get("hover_power_w", 260.0))
    climb_wh_m = float(uav.get("climb_wh_per_m", 1.5))
    launch_wh = float(uav.get("takeoff_land_wh", 15.0))
    fov = float(uav.get("camera_fov_deg", 70.0))
    overlap = float(uav.get("side_overlap", 0.25))
    swath = max(1.0, 2.0 * float(altitude) * math.tan(math.radians(fov) / 2.0) * (1.0 - overlap))

    rings = _task_target_rings(scenario, tasks)
    total_area = 0.0
    min_dist_base = math.inf
    max_dist_base = 0.0
    bx, by = float(base_pos[0]), float(base_pos[1])
    dh_rates = []

    for _, ring in rings:
        area = _ring_area(ring)
        total_area += area
        xs = [float(p[0]) for p in ring]
        ys = [float(p[1]) for p in ring]
        minx, maxx = min(xs), max(xs)
        miny, maxy = min(ys), max(ys)
        dx = 0.0 if minx <= bx <= maxx else min(abs(bx - minx), abs(bx - maxx))
        dy = 0.0 if miny <= by <= maxy else min(abs(by - miny), abs(by - maxy))
        d_near = math.hypot(dx, dy)
        d_ctr = math.hypot(bx - 0.5 * (minx + maxx), by - 0.5 * (miny + maxy))
        min_dist_base = min(min_dist_base, d_near)
        max_dist_base = max(max_dist_base, d_ctr)
        # Sample 3 horizontal transects across the bbox to estimate dune climb rate (m/m)
        span_x = max(1.0, maxx - minx)
        n_samp = max(4, min(24, int(span_x / 60.0)))
        row_climb = 0.0
        row_dist = 0.0
        for frac in (0.25, 0.5, 0.75):
            yy = miny + frac * (maxy - miny)
            zs = [_elevation(scenario, minx + span_x * (k / n_samp), yy) for k in range(n_samp + 1)]
            row_climb += sum(max(0.0, zs[k + 1] - zs[k]) for k in range(n_samp))
            row_dist += span_x
        if row_dist > 0.0:
            dh_rates.append(row_climb / row_dist)

    if not math.isfinite(min_dist_base):
        min_dist_base = 0.0
    mean_dh_rate = (sum(dh_rates) / len(dh_rates)) if dh_rates else 0.0
    total_service_s = sum(float(t.get("service_s", 0.0)) for t in tasks)
    hover_wh = hover_w * total_service_s / 3600.0

    # Strict conservative lower bound (never rejects a feasible sortie)
    l_sweep_lb = 0.80 * (total_area / swath)
    l_transit_lb = 2.0 * min_dist_base * 0.92
    t_flight_lb = (l_sweep_lb + l_transit_lb) / speed
    transit_lb_wh = cruise_w * (l_transit_lb / speed) / 3600.0 + launch_wh
    climb_lb_wh = 0.35 * mean_dh_rate * l_sweep_lb * climb_wh_m
    lower_bound_wh = cruise_w * t_flight_lb / 3600.0 + hover_wh + climb_lb_wh + launch_wh

    # Realistic approximation used ONLY to pick initial pre-split count
    l_sweep_est = 1.06 * (total_area / swath)
    l_transit_est = 2.0 * max_dist_base
    t_flight_est = (l_sweep_est + l_transit_est) / speed
    climb_est_wh = (mean_dh_rate * (l_sweep_est + l_transit_est) + float(altitude)) * climb_wh_m
    approx_wh = cruise_w * t_flight_est / 3600.0 + hover_wh + climb_est_wh + launch_wh
    return lower_bound_wh, approx_wh, usable_wh, transit_lb_wh


def _diagnose_planner_failure(view, strategy, uav, base, start_s, tasks):
    """Distinguish energy vs deadline vs no-safe-path vs weather failures accurately."""
    weather_wind = float(view.get("weather", {}).get("wind_speed_mps", 0.0))
    if weather_wind > float(uav.get("max_wind_mps", 12.0)):
        return "weather_exceeds_uav_limit"
    if any(t.get("sensor", "rgb") not in uav.get("sensors", []) for t in tasks):
        return "no_compatible_aircraft"
    min_deadline = min(float(t.get("deadline_s", math.inf)) for t in tasks)
    if float(start_s) >= min_deadline:
        return "deadline_missed_after_release"

    # Re-evaluate candidate path & energy directly without mutating the scenario
    planner = Planner(view, strategy)
    assets = {a["asset_id"]: a for a in view["assets"]}
    comp_task = view["tasks"][0]
    pos = tuple(base["position_m"][:2])
    all_xy = []
    for aid in comp_task["asset_ids"]:
        route, _, _, _, _ = planner.coverage_path(assets[aid], pos)
        if route is None and strategy == "S4":
            route, _, _, _, _ = Planner(view, "S2").coverage_path(assets[aid], pos)
        if route is None:
            return "no_safe_flight_path"
        all_xy.extend(route[1:] if all_xy else route)
        pos = route[-1]
    back = planner.astar(pos, tuple(base["position_m"][:2]))
    if back is None:
        return "no_safe_flight_path"
    all_xy.extend(back[1:])
    wp, flight_s, _, climb = planner._waypoints(
        all_xy, float(start_s), uav, float(base["position_m"][2]), float(base["position_m"][2])
    )
    if wp is None:
        return "no_safe_flight_path"
    service = float(comp_task.get("service_s", 0.0))
    energy = (
        float(uav["cruise_power_w"]) * flight_s / 3600.0
        + float(uav["hover_power_w"]) * service / 3600.0
        + climb * float(uav.get("climb_wh_per_m", 1.5))
        + float(uav.get("takeoff_land_wh", 15.0))
    )
    if energy + float(uav["reserve_wh"]) > float(uav["battery_wh"]):
        return "energy_exceeds_battery_with_return_and_reserve"
    finish = float(start_s) + flight_s + service + float(base.get("turnaround_s", 0.0))
    if finish > min_deadline:
        return "deadline_missed_after_release"
    return "no_feasible_plan"


def _planner_view(scenario, base, uav, tasks, altitude):
    """Build a core.Planner scenario view supporting single, split-part, or bundled sorties.

    Split sub-tasks (carrying ``split_parent_task_id`` or explicit target polygons)
    are NEVER reverted to the full parent cell.
    """
    has_full_routine_on = {
        t["asset_ids"][0] for t in tasks if _is_full_cell_routine(t)
    }
    view_assets = []
    ordered_geom_ids = []
    seen_geom_keys = set()

    for idx, task in enumerate(tasks):
        aid = task["asset_ids"][0]
        force_full = aid in has_full_routine_on
        if not force_full and task.get("target_cluster_polygons_xy_m"):
            polys = task["target_cluster_polygons_xy_m"]
        else:
            poly, _ = _effective_target_geom(scenario, task, force_full_cell=force_full)
            polys = [poly]
        for sub_idx, poly in enumerate(polys):
            geom_key = (aid, tuple((round(float(p[0]), 2), round(float(p[1]), 2)) for p in poly))
            if geom_key in seen_geom_keys:
                continue
            seen_geom_keys.add(geom_key)
            gid = (aid if (len(tasks) == 1 and len(polys) == 1 and not task.get("target_polygon_xy_m")
                           and not task.get("split_parent_task_id"))
                   else f"{aid}__G{idx}_{sub_idx}")
            src_asset = copy.deepcopy(scenario_asset(scenario, aid))
            src_asset["asset_id"] = gid
            src_asset["polygon_xy_m"] = copy.deepcopy(poly)
            xs = [p[0] for p in poly]
            ys = [p[1] for p in poly]
            src_asset["center_xy_m"] = [round((min(xs) + max(xs)) / 2.0, 3), round((min(ys) + max(ys)) / 2.0, 3)]
            view_assets.append(src_asset)
            ordered_geom_ids.append(gid)

    composite_task = copy.deepcopy(tasks[0])
    composite_task["asset_ids"] = ordered_geom_ids
    composite_task["release_time_s"] = max(float(t.get("release_time_s", 0.0)) for t in tasks)
    composite_task["deadline_s"] = min(float(t.get("deadline_s", 86400.0)) for t in tasks)
    composite_task["service_s"] = round(sum(float(t.get("service_s", 0.0)) for t in tasks), 3)

    return {
        "schema_version": "1.0",
        "scenario_id": scenario["scenario_id"],
        "data_source": scenario["data_source"],
        "coordinate_system": copy.deepcopy(scenario["coordinate_system"]),
        "terrain": scenario["terrain"],
        "assets": view_assets,
        "obstacles": copy.deepcopy(scenario.get("obstacles", [])),
        "no_fly_zones": copy.deepcopy(scenario.get("no_fly_zones", [])),
        "bases": [copy.deepcopy(base)],
        "uavs": [{**copy.deepcopy(uav), "base_id": base["base_id"]}],
        "tasks": [composite_task],
        "weather": copy.deepcopy(scenario.get("weather", {"wind_speed_mps": 0})),
        "assumptions": {
            "inspection_altitude_m": float(altitude),
            "strip_alignment": "centered",
            "high_precision_waypoints": True,
            "camera_fov_deg": float(uav.get("camera_fov_deg", 70.0)),
            "side_overlap": float(uav.get("side_overlap", 0.25)),
            "obstacle_clearance_m": float(scenario["assumptions"].get("obstacle_clearance_m", 8)),
            "minimum_ground_clearance_m": float(scenario["assumptions"].get("minimum_ground_clearance_m", 12)),
        },
    }


def _uav_spec_key(uav):
    return (
        uav.get("platform", "multirotor"),
        tuple(sorted(uav.get("sensors", ()))),
        round(float(uav.get("battery_wh", 0.0)), 3),
        round(float(uav.get("reserve_wh", 0.0)), 3),
        round(float(uav.get("cruise_speed_mps", 10.0)), 3),
        round(float(uav.get("max_climb_mps", 4.0)), 3),
        round(float(uav.get("max_descent_mps", 4.0)), 3),
        round(float(uav.get("cruise_power_w", 240.0)), 3),
        round(float(uav.get("hover_power_w", 260.0)), 3),
        round(float(uav.get("climb_wh_per_m", 1.5)), 4),
        round(float(uav.get("takeoff_land_wh", 15.0)), 3),
        round(float(uav.get("inspection_altitude_m", 25.0)), 3),
        round(float(uav.get("camera_fov_deg", 70.0)), 3),
        round(float(uav.get("side_overlap", 0.25)), 4),
        round(float(uav.get("max_wind_mps", 12.0)), 3),
    )


def _sortie(scenario, base, uav, tasks, start_s, strategy, phase, stop_id,
            *, bundling_mode="single_task", template_cache=None):
    has_full_routine_on = {
        t["asset_ids"][0] for t in tasks if _is_full_cell_routine(t)
    }
    first_is_full = tasks[0]["asset_ids"][0] in has_full_routine_on
    if not first_is_full and tasks[0].get("target_cluster_polygons_xy_m"):
        # Match strip altitude to the tallest piece so separated wings never force low altitude
        primary_poly = max(
            tasks[0]["target_cluster_polygons_xy_m"],
            key=lambda ring: max(p[1] for p in ring) - min(p[1] for p in ring),
        )
    else:
        primary_poly, _ = _effective_target_geom(scenario, tasks[0], force_full_cell=first_is_full)
    altitude, strips = _strip_matched_altitude(scenario, uav, primary_poly)
    min_clear = float(scenario["assumptions"].get("minimum_ground_clearance_m", 12))
    if altitude < min_clear + 2:
        # Clamp safely up to nominal inspection altitude if sub-cluster is narrow
        altitude = max(float(uav.get("inspection_altitude_m", 25.0)), min_clear + 3.0)
        if altitude < min_clear + 2:
            return None, {"reason": "terrain_clearance_insufficient_for_full_strip_coverage"}

    actual_start = round(max(float(start_s), max(float(t.get("release_time_s", 0)) for t in tasks)), 3)
    min_deadline = min(float(t.get("deadline_s", math.inf)) for t in tasks)
    if actual_start >= min_deadline:
        return None, {"reason": "deadline_missed_after_release"}

    weather_wind = float(scenario.get("weather", {}).get("wind_speed_mps", 0.0))
    if weather_wind > float(uav.get("max_wind_mps", 12.0)):
        return None, {"reason": "weather_exceeds_uav_limit"}

    # Fast conservative analytical lower-bound filter (skips futile 2-opt on clearly oversized blocks)
    lb_wh, _, usable_wh, _ = _analytical_energy_estimate(scenario, base["position_m"], uav, tasks, altitude)
    if lb_wh > usable_wh + 1e-6:
        return None, {
            "reason": "energy_exceeds_battery_with_return_and_reserve",
            "pre_filtered": True,
            "energy_lower_bound_wh": round(lb_wh, 3),
        }

    view = _planner_view(scenario, base, uav, tasks, altitude)
    cache_key = None
    if template_cache is not None:
        task_sig = tuple(
            (t["task_id"], t["type"], round(float(t.get("service_s", 0.0)), 3),
             len(t.get("target_cluster_polygons_xy_m") or ()),
             round(float(t.get("target_area_m2", 0.0)), 1))
            for t in tasks
        )
        cache_key = (
            base["base_id"],
            tuple(round(float(v), 2) for v in base["position_m"][:2]),
            _uav_spec_key(uav),
            strategy,
            round(float(altitude), 3),
            task_sig,
        )

    plan = None
    if cache_key is not None and cache_key in template_cache:
        cached = template_cache[cache_key]
        if cached["ok"]:
            plan = copy.deepcopy(cached["plan"])
            plan["missions"][0]["uav_id"] = uav["uav_id"]
        else:
            # Non-deadline cached failure is identical for identical UAV specs at this stop
            if cached["reason"] != "deadline_missed_after_release":
                return None, {"reason": cached["reason"]}

    if plan is None:
        # Plan with unconstrained deadline in template when caching so start_s shifts remain reusable
        plan_view = copy.deepcopy(view)
        if cache_key is not None:
            plan_view["tasks"][0]["release_time_s"] = 0.0
            plan_view["tasks"][0]["deadline_s"] = 1e9
        plan = Planner(plan_view, strategy).plan(f"{phase}-{uav['uav_id']}")
        if not plan["missions"]:
            raw_reason = plan["unassigned_tasks"][0]["reason"] if plan["unassigned_tasks"] else "no_plan"
            if raw_reason == "energy_insufficient_or_no_safe_path_or_deadline":
                raw_reason = _diagnose_planner_failure(view, strategy, uav, base, actual_start, tasks)
            elif "energy" in raw_reason:
                raw_reason = "energy_exceeds_battery_with_return_and_reserve"
            if cache_key is not None:
                template_cache[cache_key] = {"ok": False, "reason": raw_reason}
            return None, {"reason": raw_reason, "plan": plan}
        if cache_key is not None:
            template_cache[cache_key] = {"ok": True, "plan": copy.deepcopy(plan)}

    mission = copy.deepcopy(plan["missions"][0])
    mission["uav_id"] = uav["uav_id"]
    planner_start = float(mission["waypoints"][0]["timestamp_s"])
    shift = actual_start - planner_start
    for point in mission["waypoints"]:
        point["timestamp_s"] = round(float(point["timestamp_s"]) + shift, 6)

    # Insert inspect_hold waypoints for every task in the sortie with service_s > 0
    total_service_s = 0.0
    for t in tasks:
        svc = float(t.get("service_s", 0.0))
        if svc <= 0.0:
            continue
        points = mission["waypoints"]
        _, center = _effective_target_geom(scenario, t, force_full_cell=False)
        if len(points) >= 3:
            i = min(
                range(1, len(points) - 1),
                key=lambda j: distance((points[j]["x_m"], points[j]["y_m"]), center),
            )
            hold = dict(points[i], action="inspect_hold", target_asset_id=t["asset_ids"][0])
            points.insert(i + 1, hold)
            for point in points[i + 1:]:
                point["timestamp_s"] = round(point["timestamp_s"] + svc, 6)
            total_service_s += svc
    if total_service_s > 0.0:
        mission["service_in_trace"] = True
        mission["service_s"] = round(total_service_s, 3)

    last = mission["waypoints"][-1]
    last["timestamp_s"] = round(last["timestamp_s"], 3)
    attempt = max(int(t.get("attempt", 1)) for t in tasks)
    ordered_asset_ids = []
    for t in tasks:
        for aid in t["asset_ids"]:
            if aid not in ordered_asset_ids:
                ordered_asset_ids.append(aid)

    # Unified flight_time_s: FULL airborne duration including all hover service_s
    airborne_s = round(max(0.0, float(last["timestamp_s"]) - float(actual_start)), 3)
    all_target_clusters = sorted({
        cid for t in tasks for cid in t.get("target_cluster_ids", [])
    })

    # ALWAYS run full independent replay before accepting any sortie (never skipped!)
    mission_for_replay = copy.deepcopy(mission)
    mission_for_replay["start_time_s"] = round(actual_start, 3)
    mission_for_replay["end_s"] = last["timestamp_s"]
    replay = simulate(view, {**plan, "missions": [mission_for_replay]})
    if replay["metrics"]["simulation_hard_constraint_violations"]:
        return None, {"reason": "independent_replay_violation", "replay": replay["metrics"]}

    # Clean virtual geometry suffixes from waypoint target_asset_id
    for wp in mission["waypoints"]:
        tid_val = wp.get("target_asset_id")
        if isinstance(tid_val, str) and "__G" in tid_val:
            wp["target_asset_id"] = tid_val.split("__G")[0]

    batt_wh = float(uav.get("battery_wh", 0.0))
    res_wh = float(uav.get("reserve_wh", 0.0))
    est_wh = float(mission.get("estimated_energy_wh", 0.0))
    hover_wh = float(uav.get("hover_power_w", 260.0)) * total_service_s / 3600.0
    usable_wh = max(0.0, batt_wh - res_wh)
    margin_wh = batt_wh - res_wh - est_wh
    if margin_wh < -1e-6:
        return None, {"reason": "energy_exceeds_battery_with_return_and_reserve"}

    parent_ids = []
    for t in tasks:
        pid = t.get("split_parent_task_id") or t["task_id"]
        if pid not in parent_ids:
            parent_ids.append(pid)

    mission.update({
        "mission_id": f"M-{tasks[0]['task_id']}-{attempt:02d}",
        "task_ids": [t["task_id"] for t in tasks],
        "parent_task_ids": parent_ids,
        "asset_ids": ordered_asset_ids,
        "target_cluster_ids": all_target_clusters,
        "bundling_mode": bundling_mode if len(tasks) > 1 else ("energy_split_part" if bundling_mode == "energy_split_part" else "single_task"),
        "start_time_s": round(actual_start, 3),
        "end_s": last["timestamp_s"],
        "base_id": base["base_id"],
        "stop_id": stop_id,
        "carrier_id": uav.get("carrier_id"),
        "platform": uav.get("platform", "multirotor"),
        "phase": phase,
        "flight_distance_m": mission["estimated_distance_m"],
        "flight_time_s": airborne_s,
        "hover_service_s": round(total_service_s, 3),
        "airborne_transit_inspect_s": round(max(0.0, airborne_s - total_service_s), 3),
        "inspection_altitude_m": round(altitude, 3),
        "strip_count": strips,
        "plan_status": plan["plan_status"],
        "sensors_used": sorted({sensor for t in tasks for sensor in t.get("required_sensors", [t["sensor"]])}),
        "executed": True,
        "status": "completed",
        "attempt": attempt,
        "task_attempt_ids": {t["task_id"]: int(t.get("attempt", 1)) for t in tasks},
        "independent_replay": replay["metrics"],
        "energy_verification": {
            "battery_wh": round(batt_wh, 3),
            "reserve_wh": round(res_wh, 3),
            "usable_budget_wh": round(usable_wh, 3),
            "estimated_energy_wh": round(est_wh, 3),
            "hover_energy_wh": round(hover_wh, 3),
            "return_distance_m": round(float(mission.get("return_distance_m", 0.0)), 3),
            "return_reserve_margin_wh": round(margin_wh, 3),
            "includes_full_return_and_hover": True,
            "passed": margin_wh >= -1e-6,
        },
    })
    deadline_violation = [
        t["task_id"] for t in tasks
        if mission["end_s"] > float(t.get("deadline_s", math.inf))
    ]
    if deadline_violation:
        return None, {"reason": "deadline_missed_after_release", "task_ids": deadline_violation}
    return mission, {"reason": None, "raw_plan": plan}


def scenario_asset(scenario, asset_id):
    return next(a for a in scenario["assets"] if a["asset_id"] == asset_id)


def _extend_deadline(task, event_s):
    """Push a deadline that the event itself makes unreachable, and say so."""
    original = float(task.get("deadline_s", math.inf))
    if original < event_s:
        task["deadline_s"] = event_s + 7200
        task["deadline_extended_by_event"] = True
        task["original_deadline_s"] = original
    return task


def _priority(task):
    return (-int(task.get("priority", 0)), float(task.get("deadline_s", 86400)), task["task_id"])


def _group_by_asset(tasks):
    groups = {}
    for task in tasks:
        aid = task["asset_ids"][0]
        groups.setdefault(aid, []).append(task)
    return groups


def _nearest_reachable_stop(scenario, graph, depot_node, asset_id, *,
                            vehicle_speed_mps=None, max_parking_slope_deg=None):
    target = scenario_asset(scenario, asset_id)
    best = None
    for stop in scenario["stops"]:
        if not _stop_is_parking_compliant(scenario, stop, max_parking_slope_deg):
            continue
        route = _route(scenario, graph, depot_node, stop["node"], vehicle_speed_mps=vehicle_speed_mps)
        if route is None:
            continue
        d = distance(stop["position_m"][:2], target["center_xy_m"])
        if best is None or (d, stop["stop_id"]) < best[0]:
            best = ((d, stop["stop_id"]), stop)
    return best[1] if best else None


def _candidate_energy_launch_stops(scenario, graph, from_node, target_xy, *,
                                   vehicle_speed_mps=None, max_parking_slope_deg=None,
                                   exclude_stop_ids=(), limit=6):
    """Return reachable, parking-slope-compliant candidate launch pads near target_xy."""
    cands = []
    seen_nodes = set()
    for stop in scenario["stops"]:
        if stop["stop_id"] in exclude_stop_ids:
            continue
        if not _stop_is_parking_compliant(scenario, stop, max_parking_slope_deg):
            continue
        if stop["node"] in seen_nodes:
            continue
        leg = _route(scenario, graph, from_node, stop["node"], vehicle_speed_mps=vehicle_speed_mps)
        if leg is None:
            continue
        seen_nodes.add(stop["node"])
        d_target = distance(stop["position_m"][:2], target_xy)
        cands.append((d_target, leg["travel_s"], stop, leg))
    # Also check reachable flat road-graph nodes near target_xy when stops are sparse
    nodes = scenario.get("road_graph", {}).get("nodes", {})
    for nid, nxy in nodes.items():
        if nid in seen_nodes or nid not in graph:
            continue
        d_target = distance(nxy, target_xy)
        if d_target > 2200.0:
            continue
        sl = _terrain_slope_deg_at(scenario, nxy[0], nxy[1])
        if max_parking_slope_deg is not None and sl > float(max_parking_slope_deg) + 1e-6:
            continue
        leg = _route(scenario, graph, from_node, nid, vehicle_speed_mps=vehicle_speed_mps)
        if leg is None:
            continue
        seen_nodes.add(nid)
        z = _elevation(scenario, nxy[0], nxy[1])
        syn_stop = {
            "stop_id": f"PAD-{nid}",
            "asset_id": None,
            "node": nid,
            "position_m": [nxy[0], nxy[1], z],
            "parking_slope_deg": sl,
            "parking_slope_compliant": True,
            "accessible": True,
        }
        cands.append((d_target, leg["travel_s"], syn_stop, leg))
    cands.sort(key=lambda item: (round(item[0], 2), round(item[1], 2), item[2]["stop_id"]))
    return [(stop, leg) for _, _, stop, leg in cands[:limit]]


def _clean_ring_coords(coords):
    """Return a valid, deduplicated, non-self-intersecting 2D ring for core.Planner."""
    from pv_inspection_sim.core import _valid_polygon

    raw = list(coords)
    if len(raw) >= 2 and raw[0] == raw[-1]:
        raw = raw[:-1]
    for dec in (2, 4):
        pts = []
        for x, y in raw:
            p = [round(float(x), dec), round(float(y), dec)]
            if not pts or p != pts[-1]:
                pts.append(p)
        if len(pts) >= 2 and pts[0] == pts[-1]:
            pts.pop()
        if len(pts) >= 3 and _valid_polygon(pts):
            return pts
    return [[float(x), float(y)] for x, y in raw]


def _extract_shapely_polygons(geom, min_area_m2=1.0):
    """Recursively collect ALL Polygon components >= min_area_m2 (never drops separated wings)."""
    from shapely.geometry import GeometryCollection as _GC, MultiPolygon as _MP, Polygon as _P

    out = []
    if geom is None or geom.is_empty:
        return out
    if isinstance(geom, _P):
        g = geom if geom.is_valid else geom.buffer(0)
        if isinstance(g, _P) and g.area >= min_area_m2:
            out.append(g)
        elif isinstance(g, (_MP, _GC)):
            out.extend(_extract_shapely_polygons(g, min_area_m2=min_area_m2))
    elif isinstance(geom, (_MP, _GC)):
        for sub in geom.geoms:
            out.extend(_extract_shapely_polygons(sub, min_area_m2=min_area_m2))
    return out


def _task_target_shapely_polygons(scenario, task):
    """Reconstruct exact Shapely Polygons (with interior holes subtracted) for a task."""
    from shapely.geometry import Polygon as _P

    aid = task["asset_ids"][0]
    asset = scenario_asset(scenario, aid)
    raw_geoms = []
    if task.get("target_polygons_with_holes"):
        for item in task["target_polygons_with_holes"]:
            raw_geoms.append(_P(item["exterior"], item.get("interiors", [])))
    elif _is_full_cell_routine(task):
        raw_geoms.append(_P(asset["polygon_xy_m"], asset.get("interior_rings_xy_m", [])))
    elif task.get("target_cluster_polygons_xy_m"):
        for r in task["target_cluster_polygons_xy_m"]:
            raw_geoms.append(_P(r))
    else:
        ring = task.get("target_polygon_xy_m") or asset["polygon_xy_m"]
        holes = asset.get("interior_rings_xy_m", []) if task["type"] == "routine_coverage" and not task.get("target_polygon_xy_m") else []
        raw_geoms.append(_P(ring, holes))
    out = []
    for g in raw_geoms:
        out.extend(_extract_shapely_polygons(g, min_area_m2=1.0))
    return out


def _subtask_from_shapely_polygons(parent_task, poly_geoms, idx_label, service_s):
    """Build a split execution sub-task keeping EVERY polygon & its interior holes."""
    from shapely.ops import unary_union as _uu

    root_parent = parent_task.get("split_parent_task_id") or parent_task["task_id"]
    with_holes = []
    ext_rings = []
    for g in poly_geoms:
        ext = _clean_ring_coords(g.exterior.coords)
        interiors = [_clean_ring_coords(ir.coords) for ir in g.interiors if len(ir.coords) >= 4]
        with_holes.append({"exterior": ext, "interiors": interiors})
        ext_rings.append(ext)
    merged = _uu(poly_geoms)
    minx, miny, maxx, maxy = merged.bounds
    main_g = max(poly_geoms, key=lambda g: g.area)
    rp = main_g.representative_point()
    sub_t = copy.deepcopy(parent_task)
    sub_t["task_id"] = f"{root_parent}__P{idx_label}"
    sub_t["split_parent_task_id"] = root_parent
    sub_t["target_polygons_with_holes"] = with_holes
    sub_t["target_cluster_polygons_xy_m"] = ext_rings
    sub_t["target_polygon_xy_m"] = (
        ext_rings[0] if len(ext_rings) == 1
        else [[round(minx, 2), round(miny, 2)], [round(maxx, 2), round(miny, 2)],
              [round(maxx, 2), round(maxy, 2)], [round(minx, 2), round(maxy, 2)],
              [round(minx, 2), round(miny, 2)]]
    )
    sub_t["target_center_xy_m"] = [round(float(rp.x), 2), round(float(rp.y), 2)]
    sub_t["target_area_m2"] = round(sum(float(g.area) for g in poly_geoms), 2)
    sub_t["service_s"] = round(float(service_s), 3)
    return sub_t


def _verify_split_union_coverage(scenario, parent_task, sub_tasks):
    """Compute exact Shapely area union coverage of split sub-tasks vs hole-subtracted parent."""
    try:
        from shapely.ops import unary_union as _uu

        target_polys = _task_target_shapely_polygons(scenario, parent_task)
        target_union = _uu(target_polys)
        sub_polys = []
        for st in sub_tasks:
            sub_polys.extend(_task_target_shapely_polygons(scenario, st))
        sub_union = _uu(sub_polys) if sub_polys else target_union.difference(target_union)
        target_area = float(target_union.area)
        union_area = float(sub_union.area)
        uncovered = float(target_union.difference(sub_union).area)
        ratio = max(0.0, min(1.0, (target_area - uncovered) / max(1e-6, target_area)))
        return {
            "target_area_m2": round(target_area, 2),
            "split_union_area_m2": round(union_area, 2),
            "uncovered_area_m2": round(uncovered, 2),
            "union_coverage_ratio": round(ratio, 6),
        }
    except Exception:
        return {
            "target_area_m2": None,
            "split_union_area_m2": None,
            "uncovered_area_m2": None,
            "union_coverage_ratio": None,
        }


def _split_task_for_energy(scenario, task, parts=2):
    """Exhaustively partition one oversized task into sub-tasks covering 100% of target geometry.

    Preserves EVERY substantial separated wing (never takes only ``max(geoms)``) and
    subtracts interior holes cleanly so the split union covers the hole-subtracted target.
    """
    is_routine = task["type"] == "routine_coverage"
    root_parent = task.get("split_parent_task_id") or task["task_id"]

    # Case 1: Multi-cluster targeted task -> partition cluster polygons evenly
    cl_polys = task.get("target_cluster_polygons_xy_m") or []
    cl_ids = task.get("target_cluster_ids") or []
    if not is_routine and len(cl_polys) >= 2 and not task.get("target_polygons_with_holes"):
        k = min(max(2, int(parts)), len(cl_polys))
        chunks = []
        for idx in range(k):
            sub_polys = cl_polys[idx::k]
            sub_cids = cl_ids[idx::k] if len(cl_ids) == len(cl_polys) else []
            if not sub_polys:
                continue
            xs = [p[0] for poly in sub_polys for p in poly]
            ys = [p[1] for poly in sub_polys for p in poly]
            sub_t = copy.deepcopy(task)
            sub_t["task_id"] = f"{root_parent}__P{len(chunks) + 1}"
            sub_t["split_parent_task_id"] = root_parent
            sub_t["target_cluster_polygons_xy_m"] = sub_polys
            sub_t["target_cluster_ids"] = sub_cids
            sub_t["target_polygon_xy_m"] = sub_polys[0] if len(sub_polys) == 1 else [
                [min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)], [min(xs), min(ys)]
            ]
            sub_t["target_center_xy_m"] = [round((min(xs) + max(xs)) / 2.0, 2), round((min(ys) + max(ys)) / 2.0, 2)]
            sub_t["service_s"] = round(float(task.get("service_s", 0.0)) / k, 3)
            chunks.append(sub_t)
        if len(chunks) >= 2:
            return chunks

    # Case 2: Exact Shapely exhaustive split (keeps ALL separated wings & subtracts interior holes)
    try:
        from shapely.geometry import box as _box
        from shapely.ops import unary_union as _uu

        target_geoms = _task_target_shapely_polygons(scenario, task)
        if not target_geoms:
            return []
        poly_union = _uu(target_geoms)
        minx, miny, maxx, maxy = poly_union.bounds
        span_x, span_y = max(1e-3, maxx - minx), max(1e-3, maxy - miny)
        n_parts = max(2, int(parts))

        if n_parts == 2:
            if span_x >= span_y:
                nx, ny = 2, 1
            else:
                nx, ny = 1, 2
        elif n_parts == 4:
            nx, ny = 2, 2
        else:
            aspect = span_x / span_y
            best_grid = None
            for cand_nx in range(1, n_parts + 1):
                cand_ny = int(math.ceil(n_parts / cand_nx))
                err = abs((cand_nx / cand_ny) - aspect) + 0.15 * (cand_nx * cand_ny - n_parts)
                if best_grid is None or err < best_grid[0]:
                    best_grid = (err, cand_nx, cand_ny)
            _, nx, ny = best_grid

        xs_edges = [minx + span_x * (i / nx) for i in range(nx + 1)]
        ys_edges = [miny + span_y * (j / ny) for j in range(ny + 1)]
        boxes = [
            _box(xs_edges[ix], ys_edges[iy], xs_edges[ix + 1], ys_edges[iy + 1])
            for iy in range(ny) for ix in range(nx)
        ]

        raw_chunks = []
        for b in boxes:
            part = poly_union.intersection(b)
            geoms = _extract_shapely_polygons(part, min_area_m2=1.0)
            if geoms:
                raw_chunks.append(geoms)

        # Fallback: if all geometry fell inside one box but has >= 2 disjoint polygons, separate them
        if len(raw_chunks) < 2 and len(target_geoms) >= 2:
            raw_chunks = [[g] for g in sorted(target_geoms, key=lambda g: g.area, reverse=True)]

        if len(raw_chunks) >= 2:
            svc_each = float(task.get("service_s", 0.0)) / len(raw_chunks)
            return [
                _subtask_from_shapely_polygons(task, geoms, idx, svc_each)
                for idx, geoms in enumerate(raw_chunks, 1)
            ]
    except Exception:
        pass
    return []


def _earliest_vehicle_launch_time(ready_s, pad_free_s, uav_free_s, active_intervals,
                                  max_concurrent, stagger_s):
    """Compute earliest valid takeoff time obeying pad ready, stagger, turnaround, & concurrency."""
    t = max(float(ready_s), float(pad_free_s), float(uav_free_s))
    cap = max(1, int(max_concurrent))
    while True:
        airborne_ends = [end for (st, end) in active_intervals if st <= t + 1e-9 and end > t + 1e-9]
        if len(airborne_ends) < cap:
            return t
        t = max(t, min(airborne_ends) + float(stagger_s))


def _count_blocked_edge_violations(scenario, vehicle_segments, blocked_road_ids):
    """Verify strictly zero vehicle segments traverse any blocked road edge."""
    if not blocked_road_ids:
        return 0
    blocked = set(blocked_road_ids)
    active_edges = set()
    blocked_edges = set()
    for road in scenario.get("roads", []):
        rid = road["road_id"]
        for u, v in scenario.get("road_edges", {}).get(rid, []):
            pair = (u, v) if u <= v else (v, u)
            if rid in blocked:
                blocked_edges.add(pair)
            else:
                active_edges.add(pair)
    exclusively_blocked = blocked_edges - active_edges
    violations = 0
    for seg in vehicle_segments:
        nids = seg.get("road_node_ids") or []
        for u, v in zip(nids, nids[1:]):
            pair = (u, v) if u <= v else (v, u)
            if pair in exclusively_blocked:
                violations += 1
    return violations


def _ground_work(scenario, stop, vehicle_id, start_s, reachable=True):
    results = []
    for kind, point_key, label in (("under_panel_cable", "cable_point_xy_m", "CABLE"),
                                   ("combiner_box", "combiner_point_xy_m", "COMBINER")):
        target = stop[point_key]
        walk = distance(stop["position_m"][:2], target) * 2
        duration = walk / float(stop.get("walk_speed_mps", 1.2)) + 120.0
        reachable = reachable and stop.get("accessible", True)
        results.append({
            "task_id": f"GROUND-{stop['asset_id']}-{label}",
            "asset_id": stop["asset_id"],
            "kind": kind,
            "required": True,
            "status": "completed" if reachable else "unassigned",
            "reason": None if reachable else "ground_unreachable",
            "vehicle_id": vehicle_id if reachable else None,
            "stop_id": stop["stop_id"] if reachable else None,
            "walk_distance_m": round(walk, 3) if reachable else 0.0,
            "walk_speed_mps": float(stop.get("walk_speed_mps", 1.2)),
            "target_xy_m": target,
            "start_s": round(start_s, 3) if reachable else None,
            "end_s": round(start_s + duration, 3) if reachable else None,
            "evidence": "simulated_ground_check" if reachable else None,
        })
    return results


def _dedupe_ground_results(results):
    """Keep one result per ground task, preferring completed work."""
    chosen = {}
    for result in results:
        current = chosen.get(result["task_id"])
        if current is None or (current["status"] != "completed" and result["status"] == "completed"):
            chosen[result["task_id"]] = result
    return sorted(chosen.values(), key=lambda item: item["task_id"])


def _unscheduled_ground(definition, reason="not_scheduled"):
    """Explicit unassigned record for a required check that no route covered."""
    return {"task_id": definition["task_id"], "asset_id": definition["asset_id"],
            "kind": definition["kind"], "required": True, "status": "unassigned",
            "reason": reason, "vehicle_id": None, "stop_id": None,
            "walk_distance_m": 0.0, "start_s": None, "end_s": None, "evidence": None}


def _ground_unassigned(scenario, asset_id, reason="ground_unreachable"):
    """Create explicit unassigned ground results with no fabricated timestamps."""
    return [{"task_id": f"GROUND-{asset_id}-{label}", "asset_id": asset_id,
             "kind": kind, "required": True, "status": "unassigned",
             "reason": reason, "vehicle_id": None, "stop_id": None,
             "walk_distance_m": 0.0, "start_s": None, "end_s": None,
             "evidence": None}
            for kind, label in (("under_panel_cable", "CABLE"),
                                ("combiner_box", "COMBINER"))]


def _eligible_aircraft(aircraft, tasks, unavailable, use_vtol):
    """Select the aircraft role without letting coarse VTOL replace close work."""
    candidates = [
        u for u in aircraft
        if u["uav_id"] not in unavailable and u.get("available")
        and all(sensor in u.get("sensors", []) for t in tasks
                for sensor in t.get("required_sensors", [t.get("sensor", "rgb")]))
    ]
    multirotors = [u for u in candidates if u.get("platform") == "multirotor"]
    if not use_vtol or any(t["type"] in ("anomaly_recheck", "l3_rideshare") for t in tasks):
        return multirotors
    vtols = [u for u in candidates if u.get("platform") == "vtol"]
    return vtols or multirotors


def _build_asset_buckets(group, *, allow_shared_evidence_merge=False, use_vtol=False):
    """Partition an asset's tasks into sortie buckets, applying same-cell merge when enabled."""
    ordered = sorted(group, key=_priority)
    if (allow_shared_evidence_merge and not use_vtol
            and len(ordered) >= 2
            and any(t["type"] == "anomaly_recheck" for t in ordered)
            and any(t["type"] == "routine_coverage" for t in ordered)):
        return [(ordered, "same_cell_shared_evidence")]
    return [([t], "single_task") for t in ordered]


def _match_l3_rideshares(scenario, buckets_by_asset, l3_candidates,
                         *, max_rideshare_distance_m=450.0):
    """Match pending L3 pool items to nearby active L2/L1/L0 buckets (zero solo flights).

    Returns dict mapping (asset_id, bucket_idx) -> list[l3_task] and list of
    unmatched l3_tasks. Prefers L2 anomaly_recheck buckets first, then L1/L0.
    """
    assignments = {}
    unmatched = []
    for l3 in l3_candidates:
        l3_center = l3.get("target_center_xy_m") or scenario_asset(scenario, l3["asset_ids"][0])["center_xy_m"]
        best = None
        for aid, buckets in buckets_by_asset.items():
            for b_idx, (btasks, _bmode) in enumerate(buckets):
                if not btasks:
                    continue
                # Do not overload a single sortie with too many extra L3 tasks
                already = len(assignments.get((aid, b_idx), []))
                if already >= 2:
                    continue
                # Prefer L2 buckets (rank 0), then L1 (rank 1), then L0 (rank 2)
                levels = {t.get("alarm_level") for t in btasks}
                pref_rank = 0 if "L2" in levels else (1 if "L1" in levels else 2)
                # Prefer targeted cluster buckets so endurance margin is high
                has_routine = any(_is_full_cell_routine(t) for t in btasks)
                _, b_center = _effective_target_geom(scenario, btasks[0], force_full_cell=has_routine)
                d = distance(l3_center, b_center)
                if d > float(max_rideshare_distance_m):
                    continue
                key = (pref_rank, 1 if has_routine else 0, already, round(d, 3), aid, b_idx)
                if best is None or key < best[0]:
                    best = (key, aid, b_idx)
        if best is not None:
            _, aid, b_idx = best
            assignments.setdefault((aid, b_idx), []).append(l3)
        else:
            unmatched.append(l3)
    return assignments, unmatched


def plan_mission(scenario, *, launch_mode="mobile", screened=False, use_vtol=False,
                 blocked_road_ids=(), unavailable_uavs=(), unavailable_vehicles=(),
                 strategy="S4", max_scan_age_days=5.0, task_overrides=None,
                 ground_overrides=None, start_time_s=0.0,
                 allow_shared_evidence_merge=None, enable_spatial_bundling=None,
                 use_string_cluster_recheck=None, post_disaster_sweep=False,
                 max_rideshare_distance_m=450.0, enable_slope_routing=None,
                 terrain_constraints_override=None,
                 enable_fleet_route_optimization=None):
    """Plan one stop-level air-ground mission with 4-level alarms, slope routing & energy checks."""
    if launch_mode not in ("mobile", "fixed"):
        raise ValueError("launch_mode must be mobile or fixed")
    if not math.isfinite(float(start_time_s)) or float(start_time_s) < 0:
        raise ValueError("start_time_s must be finite and non-negative")
    start_time_s = float(start_time_s)
    assumptions = scenario.get("assumptions", {})
    if allow_shared_evidence_merge is None:
        allow_shared_evidence_merge = bool(assumptions.get("allow_shared_evidence_merge", False))
    if enable_spatial_bundling is None:
        enable_spatial_bundling = bool(assumptions.get("enable_spatial_bundling", False))
    if use_string_cluster_recheck is None:
        use_string_cluster_recheck = bool(assumptions.get("use_string_cluster_recheck", False))

    t_cons = copy.deepcopy(scenario.get("terrain_constraints") or {})
    if terrain_constraints_override:
        t_cons.update(terrain_constraints_override)
    if enable_slope_routing is not None:
        t_cons["enable_slope_routing"] = bool(enable_slope_routing)
    max_parking_slope = (
        float(t_cons["max_parking_slope_deg"])
        if "max_parking_slope_deg" in t_cons and t_cons["max_parking_slope_deg"] is not None
        else None
    )
    enable_stop_reloc = bool(assumptions.get("enable_stop_relocation_on_energy", False))
    enable_task_split = bool(assumptions.get("enable_task_splitting_on_energy", False))

    blocked = set(blocked_road_ids) | {r["road_id"] for r in scenario["roads"] if r.get("blocked")}
    unavailable = set(unavailable_uavs)
    unavailable_vehicles = set(unavailable_vehicles)
    for supplied, collection, field in ((blocked, "roads", "road_id"),
                                        (unavailable, "uavs", "uav_id"),
                                        (unavailable_vehicles, "vehicles", "vehicle_id")):
        unknown = supplied - {item[field] for item in scenario[collection]}
        if unknown:
            raise ValueError(f"unknown {field}: {sorted(unknown)}")

    site_cfg = scenario.get("site_config") or {}
    scr_cfg = site_cfg.get("screening") or {}
    disp_cfg = site_cfg.get("dispatch") or {}
    if enable_fleet_route_optimization is None:
        enable_fleet_route_optimization = bool(
            disp_cfg.get("enable_fleet_route_optimization", assumptions.get("enable_fleet_route_optimization", False))
        )
    fleet_makespan_weight = float(disp_cfg.get("fleet_makespan_weight", 0.35))
    fleet_local_search_iters = int(disp_cfg.get("fleet_local_search_max_iters", 60))
    if max_rideshare_distance_m == 450.0 and "max_rideshare_distance_m" in disp_cfg:
        max_rideshare_distance_m = float(disp_cfg["max_rideshare_distance_m"])
    if max_scan_age_days == 5.0 and "scan_due_threshold_days" in (site_cfg.get("site") or {}):
        max_scan_age_days = float(site_cfg["site"]["scan_due_threshold_days"])

    screening = screen_alarms(
        scenario["telemetry"],
        open_circuit_ratio=float(scr_cfg.get("open_circuit_ratio", 0.05)),
        voltage_drop_ratio=float(scr_cfg.get("voltage_drop_ratio", 0.12)),
        persistence=int(scr_cfg.get("persistence", 2)),
        irradiance_min=float(scr_cfg.get("irradiance_min_w_m2", 250.0)),
        l1_drop_threshold=float(scr_cfg.get("l1_drop_threshold", 0.50)),
        l2_drop_threshold=float(scr_cfg.get("l2_drop_threshold", 0.15)),
        l3_drop_threshold=float(scr_cfg.get("l3_drop_threshold", 0.05)),
        extreme_wind_mps=float(scr_cfg.get("extreme_wind_mps", 15.0)),
        overtemp_threshold_c=float(scr_cfg.get("overtemp_threshold_c", 75.0)),
    )
    l3_candidates = (
        build_l3_rideshare_candidates(scenario, screening)
        if task_overrides is None else []
    )
    if task_overrides is None:
        tasks, ground_defs, deferred = build_tasks(
            scenario, screening, screened=screened, max_scan_age_days=max_scan_age_days,
            post_disaster_sweep=post_disaster_sweep,
            use_string_cluster_recheck=use_string_cluster_recheck,
        )
    else:
        tasks = copy.deepcopy(task_overrides)
        ground_defs = (copy.deepcopy(ground_overrides) if ground_overrides is not None
                       else _ground_definitions(tasks))
        deferred = []

    groups = _group_by_asset(tasks)
    ground_task_scope = {d["task_id"] for d in ground_defs}
    ground_assets = {d["asset_id"] for d in ground_defs}
    for aid in ground_assets:
        groups.setdefault(aid, [])

    # Pre-build sortie buckets per asset & match L3 ride-shares (0 solo flights!)
    buckets_by_asset = {
        aid: _build_asset_buckets(
            grp, allow_shared_evidence_merge=allow_shared_evidence_merge, use_vtol=use_vtol
        )
        for aid, grp in groups.items()
    }
    if enable_spatial_bundling and l3_candidates and not use_vtol:
        l3_matches, unbundled_l3 = _match_l3_rideshares(
            scenario, buckets_by_asset, l3_candidates,
            max_rideshare_distance_m=max_rideshare_distance_m,
        )
    else:
        l3_matches, unbundled_l3 = {}, list(l3_candidates)

    bundled_l3_committed = []
    stops = {s["asset_id"]: s for s in scenario["stops"]}
    graph = _graph(scenario, blocked, terrain_constraints=t_cons)
    depot = scenario["depot"]
    sorties, vehicle_segments, ground_results, events, unassigned = [], [], [], [], []
    warnings = []
    energy_relocations = []
    task_splits = []
    parking_slope_relocations = []
    template_cache = {}
    execution_tasks = [copy.deepcopy(t) for t in tasks]

    def _replace_in_execution_tasks(parent_tid, sub_list):
        idx = next((i for i, t in enumerate(execution_tasks) if t["task_id"] == parent_tid), None)
        if idx is not None:
            execution_tasks[idx:idx + 1] = [copy.deepcopy(st) for st in sub_list]
        else:
            execution_tasks.extend(copy.deepcopy(st) for st in sub_list)
        for t in tasks:
            if t["task_id"] == parent_tid:
                t["is_split_parent"] = True
                t["split_subtask_ids"] = [st["task_id"] for st in sub_list]

    def record_ground(stop, vehicle_id, start_s, reachable=True):
        work = [g for g in _ground_work(scenario, stop, vehicle_id, start_s, reachable)
                if g["task_id"] in ground_task_scope]
        ground_results.extend(work)
        return max([g["end_s"] for g in ground_results
                    if g.get("stop_id") == stop["stop_id"] and g.get("end_s") is not None]
                   + [start_s])

    def stop_priority(item):
        aid, group = item
        if not group:
            return ((0, 0.0, ""), aid)
        return (_priority(sorted(group, key=_priority)[0]), aid)

    def _plan_bucket_with_optional_l3(base, uav, batch, bmode, extra_l3, start, phase, stop_id):
        """Try planning primary batch + ride-shared L3; fall back cleanly to primary alone."""
        if extra_l3:
            combined = list(batch) + list(extra_l3)
            cmode = ("same_cell_and_l3_rideshare" if bmode != "single_task"
                     else "cross_cell_l2_l3_rideshare")
            mission, info = _sortie(
                scenario, base, uav, combined, start, strategy, phase, stop_id,
                bundling_mode=cmode, template_cache=template_cache,
            )
            if mission is not None:
                return mission, info, list(extra_l3)
        mission, info = _sortie(
            scenario, base, uav, batch, start, strategy, phase, stop_id,
            bundling_mode=bmode, template_cache=template_cache,
        )
        return mission, info, []

    def _pick_failure_reason(reasons):
        """Choose the most specific non-empty failure reason without mislabeling non-energy errors."""
        valid = [r for r in reasons if r]
        if not valid:
            return "no_feasible_plan"
        for pref in (
            "deadline_missed_after_release",
            "weather_exceeds_uav_limit",
            "no_safe_flight_path",
            "terrain_clearance_insufficient_for_full_strip_coverage",
            "independent_replay_violation",
            "no_compatible_aircraft",
            "energy_exceeds_battery_with_return_and_reserve",
        ):
            if pref in valid:
                return pref
        return valid[0]

    def _adaptive_split_plan_mobile(parent_task, candidates, base_dict, stop_id, ready_s,
                                    uav_free_in, charger_free_in, pad_free_in,
                                    active_intervals_in, uav_cnt_in,
                                    max_concurrent, stagger_s, turnaround_s):
        """Adaptively split one oversized task into exhaustive sub-parts verified by full replay.

        Returns ``(ok, final_subtasks, planned_triples, new_state, fail_reason)``.
        Never drops separated wings, subtracts interior holes, obeys concurrency/stagger/turnaround,
        and preserves exact failure reasons on non-energy failures.
        """
        # Conservative initial split hint from analytical approximation
        best_uav = max(candidates, key=lambda u: float(u.get("battery_wh", 0.0)) - float(u.get("reserve_wh", 0.0)))
        primary_ring, _ = _effective_target_geom(
            scenario, parent_task, force_full_cell=_is_full_cell_routine(parent_task)
        )
        est_alt, _ = _strip_matched_altitude(scenario, best_uav, primary_ring)
        min_cl = float(scenario["assumptions"].get("minimum_ground_clearance_m", 12))
        if est_alt < min_cl + 2:
            est_alt = max(float(best_uav.get("inspection_altitude_m", 25.0)), min_cl + 3.0)
        _, approx_wh, usable_wh, transit_lb_wh = _analytical_energy_estimate(
            scenario, base_dict["position_m"], best_uav, [parent_task], est_alt
        )
        if usable_wh <= 1e-6 or transit_lb_wh >= usable_wh:
            return False, [], [], None, "energy_exceeds_battery_with_return_and_reserve"

        ratio = approx_wh / max(1.0, usable_wh)
        init_parts = max(2, min(8, int(math.ceil(ratio / 0.72))))
        if init_parts == 3:
            init_parts = 4
        initial_subs = _split_task_for_energy(scenario, parent_task, parts=init_parts)
        if not initial_subs:
            initial_subs = _split_task_for_energy(scenario, parent_task, parts=2)
        if not initial_subs:
            return False, [], [], None, "energy_exceeds_battery_with_return_and_reserve"

        s_free = dict(uav_free_in)
        s_chg = list(charger_free_in)
        s_pad = float(pad_free_in)
        s_active = list(active_intervals_in)
        s_cnt = dict(uav_cnt_in)
        planned = []  # list of (sub_task, uav, mission)
        queue = [(st, 1) for st in initial_subs]
        max_depth = 4
        max_total_parts = 20

        while queue:
            cur_st, depth = queue.pop(0)
            # Order candidates by earliest valid launch time obeying concurrency, stagger, turnaround
            cand_order = sorted(
                candidates,
                key=lambda u: (
                    _earliest_vehicle_launch_time(
                        ready_s, s_pad, s_free[u["uav_id"]], s_active, max_concurrent, stagger_s
                    ),
                    u["uav_id"],
                ),
            )
            sub_best = None
            fail_reasons = []
            seen_specs_failed = {}
            for uav in cand_order:
                uid = uav["uav_id"]
                u_start = _earliest_vehicle_launch_time(
                    ready_s, s_pad, s_free[uid], s_active, max_concurrent, stagger_s
                )
                spec_k = _uav_spec_key(uav)
                if spec_k in seen_specs_failed and seen_specs_failed[spec_k] != "deadline_missed_after_release":
                    fail_reasons.append(seen_specs_failed[spec_k])
                    continue
                m_sub, info_sub = _sortie(
                    scenario, base_dict, uav, [cur_st], u_start, strategy, "mobile",
                    stop_id, bundling_mode="energy_split_part", template_cache=template_cache,
                )
                if m_sub is not None:
                    w_t = max(0.0, s_free[uid] - ready_s) if s_cnt[uid] > 0 else 0.0
                    if sub_best is None or (m_sub["end_s"], uid) < (sub_best[0], sub_best[1]["uav_id"]):
                        sub_best = (m_sub["end_s"], uav, m_sub, w_t)
                    # Since candidates are sorted by earliest launch, identical-spec later UAVs cannot beat this end_s
                    if all(_uav_spec_key(c) == spec_k for c in cand_order):
                        break
                else:
                    r_sub = info_sub.get("reason")
                    fail_reasons.append(r_sub)
                    seen_specs_failed[spec_k] = r_sub

            if sub_best is not None:
                _, s_uav, m_sub, w_t = sub_best
                suid = s_uav["uav_id"]
                m_sub["battery_swap_applied"] = s_cnt[suid] > 0 and turnaround_s > 0.0
                m_sub["turnaround_wait_s"] = round(w_t, 3)
                planned.append((cur_st, s_uav, m_sub))
                s_cnt[suid] += 1
                s_active.append((m_sub["start_time_s"], m_sub["end_s"]))
                if turnaround_s > 0.0:
                    ci = min(range(len(s_chg)), key=s_chg.__getitem__)
                    se = max(m_sub["end_s"], s_chg[ci]) + turnaround_s
                    s_chg[ci] = se
                    s_free[suid] = se
                else:
                    s_free[suid] = m_sub["end_s"]
                s_pad = (m_sub["start_time_s"] + stagger_s) if max_concurrent > 1 else (m_sub["end_s"] + stagger_s)
                continue

            reason = _pick_failure_reason(fail_reasons)
            if _is_energy_failure_reason(reason) and depth < max_depth and (len(planned) + len(queue) + 2) <= max_total_parts:
                # Check if transit alone makes even a tiny part impossible from this stop
                _, _, u_wh, t_lb = _analytical_energy_estimate(
                    scenario, base_dict["position_m"], best_uav, [cur_st], est_alt
                )
                if t_lb < 0.88 * u_wh:
                    children = _split_task_for_energy(scenario, cur_st, parts=2)
                    if len(children) >= 2:
                        queue = [(ch, depth + 1) for ch in children] + queue
                        continue
            return False, [], [], None, reason

        # Re-index final leaf sub-tasks cleanly as parent__P1 .. parent__Pk
        root_pid = parent_task["task_id"]
        final_subs = []
        final_planned = []
        for idx_p, (st, s_uav, m_sub) in enumerate(planned, 1):
            new_tid = f"{root_pid}__P{idx_p}"
            st = copy.deepcopy(st)
            st["task_id"] = new_tid
            st["split_parent_task_id"] = root_pid
            attempt = int(st.get("attempt", 1))
            m_sub = copy.deepcopy(m_sub)
            m_sub["mission_id"] = f"M-{new_tid}-{attempt:02d}"
            m_sub["task_ids"] = [new_tid]
            m_sub["parent_task_ids"] = [root_pid]
            m_sub["split_parent_task_id"] = root_pid
            m_sub["task_attempt_ids"] = {new_tid: attempt}
            final_subs.append(st)
            final_planned.append((st, s_uav, m_sub))

        return True, final_subs, final_planned, (s_free, s_chg, s_pad, s_active, s_cnt), None

    def _adaptive_split_plan_fixed(parent_task, candidates, base_dict, base_id,
                                   free_in, pads_in, uav_cnt_in):
        """Adaptively split one oversized task for fixed-base launch mode."""
        best_uav = max(candidates, key=lambda u: float(u.get("battery_wh", 0.0)) - float(u.get("reserve_wh", 0.0)))
        primary_ring, _ = _effective_target_geom(
            scenario, parent_task, force_full_cell=_is_full_cell_routine(parent_task)
        )
        est_alt, _ = _strip_matched_altitude(scenario, best_uav, primary_ring)
        min_cl = float(scenario["assumptions"].get("minimum_ground_clearance_m", 12))
        if est_alt < min_cl + 2:
            est_alt = max(float(best_uav.get("inspection_altitude_m", 25.0)), min_cl + 3.0)
        _, approx_wh, usable_wh, transit_lb_wh = _analytical_energy_estimate(
            scenario, base_dict["position_m"], best_uav, [parent_task], est_alt
        )
        if usable_wh <= 1e-6 or transit_lb_wh >= usable_wh:
            return False, [], [], None, "energy_exceeds_battery_with_return_and_reserve"

        ratio = approx_wh / max(1.0, usable_wh)
        init_parts = max(2, min(8, int(math.ceil(ratio / 0.72))))
        if init_parts == 3:
            init_parts = 4
        initial_subs = _split_task_for_energy(scenario, parent_task, parts=init_parts) or _split_task_for_energy(scenario, parent_task, parts=2)
        if not initial_subs:
            return False, [], [], None, "energy_exceeds_battery_with_return_and_reserve"

        s_free = dict(free_in)
        s_pads = list(pads_in)
        s_cnt = dict(uav_cnt_in)
        planned = []
        queue = [(st, 1) for st in initial_subs]
        max_depth = 4
        max_total_parts = 20

        while queue:
            cur_st, depth = queue.pop(0)
            pad_i = min(range(len(s_pads)), key=s_pads.__getitem__)
            cand_order = sorted(candidates, key=lambda u: (max(s_free[u["uav_id"]], s_pads[pad_i]), u["uav_id"]))
            sub_best = None
            fail_reasons = []
            seen_specs_failed = {}
            for uav in cand_order:
                uid = uav["uav_id"]
                u_start = max(s_free[uid], s_pads[pad_i])
                spec_k = _uav_spec_key(uav)
                if spec_k in seen_specs_failed and seen_specs_failed[spec_k] != "deadline_missed_after_release":
                    fail_reasons.append(seen_specs_failed[spec_k])
                    continue
                m_sub, info_sub = _sortie(
                    scenario, base_dict, uav, [cur_st], u_start, strategy, "fixed",
                    base_id, bundling_mode="energy_split_part", template_cache=template_cache,
                )
                if m_sub is not None:
                    if sub_best is None or (m_sub["end_s"], uid) < (sub_best[0], sub_best[1]["uav_id"]):
                        sub_best = (m_sub["end_s"], uav, m_sub)
                    if all(_uav_spec_key(c) == spec_k for c in cand_order):
                        break
                else:
                    r_sub = info_sub.get("reason")
                    fail_reasons.append(r_sub)
                    seen_specs_failed[spec_k] = r_sub

            if sub_best is not None:
                _, s_uav, m_sub = sub_best
                suid = s_uav["uav_id"]
                m_sub["battery_swap_applied"] = s_cnt[suid] > 0
                m_sub["turnaround_wait_s"] = round(float(base_dict["turnaround_s"]) if s_cnt[suid] > 0 else 0.0, 3)
                planned.append((cur_st, s_uav, m_sub))
                s_cnt[suid] += 1
                s_free[suid] = m_sub["end_s"] + float(base_dict["turnaround_s"])
                s_pads[pad_i] = m_sub["end_s"] + float(base_dict["slot_occupancy_s"])
                continue

            reason = _pick_failure_reason(fail_reasons)
            if _is_energy_failure_reason(reason) and depth < max_depth and (len(planned) + len(queue) + 2) <= max_total_parts:
                _, _, u_wh, t_lb = _analytical_energy_estimate(
                    scenario, base_dict["position_m"], best_uav, [cur_st], est_alt
                )
                if t_lb < 0.88 * u_wh:
                    children = _split_task_for_energy(scenario, cur_st, parts=2)
                    if len(children) >= 2:
                        queue = [(ch, depth + 1) for ch in children] + queue
                        continue
            return False, [], [], None, reason

        root_pid = parent_task["task_id"]
        final_subs = []
        final_planned = []
        for idx_p, (st, s_uav, m_sub) in enumerate(planned, 1):
            new_tid = f"{root_pid}__P{idx_p}"
            st = copy.deepcopy(st)
            st["task_id"] = new_tid
            st["split_parent_task_id"] = root_pid
            attempt = int(st.get("attempt", 1))
            m_sub = copy.deepcopy(m_sub)
            m_sub["mission_id"] = f"M-{new_tid}-{attempt:02d}"
            m_sub["task_ids"] = [new_tid]
            m_sub["parent_task_ids"] = [root_pid]
            m_sub["split_parent_task_id"] = root_pid
            m_sub["task_attempt_ids"] = {new_tid: attempt}
            final_subs.append(st)
            final_planned.append((st, s_uav, m_sub))

        return True, final_subs, final_planned, (s_free, s_pads, s_cnt), None

    if launch_mode == "mobile":
        vehicles = [v for v in scenario["vehicles"] if v.get("available")
                    and v["vehicle_id"] not in unavailable_vehicles]
        if not vehicles:
            for task in tasks:
                unassigned.append({"task_id": task["task_id"], "reason": "no_vehicle"})
            for aid in sorted(ground_assets):
                ground_results.extend(_ground_unassigned(scenario, aid, "no_vehicle"))
            groups.clear()
            warnings.append("no available vehicle")

        routes = {v["vehicle_id"]: [] for v in vehicles}
        fleet = {
            vid: [u for u in scenario["uavs"] if u.get("carrier_id") == vid
                  and not u.get("fixed_launch") and u.get("available")
                  and u["uav_id"] not in unavailable]
            for vid in routes
        }
        launch_overrides = {}
        ground_unavailable = set()
        default_v_speed = float(vehicles[0]["speed_mps"]) if vehicles else 6.0

        # Lazy diagnostic graphs to distinguish roadblock vs hard road-grade vs parking-slope rejection
        _diag_graphs = {}

        def _diagnose_stop_reason(target_stop, own_compliant, *, is_ground=False):
            if not own_compliant:
                return "parking_slope_exceeded"
            # Check if road is reachable when ignoring max_traversable_slope_deg
            if "no_slope_cap" not in _diag_graphs:
                _diag_graphs["no_slope_cap"] = _graph(
                    scenario, blocked, terrain_constraints=t_cons, ignore_max_slope=True
                )
            if _route(scenario, _diag_graphs["no_slope_cap"], depot["node"], target_stop["node"],
                      vehicle_speed_mps=default_v_speed) is not None:
                return "road_slope_exceeded"
            if blocked:
                if "unblocked" not in _diag_graphs:
                    _diag_graphs["unblocked"] = _graph(
                        scenario, (), terrain_constraints=t_cons, ignore_max_slope=True
                    )
                if _route(scenario, _diag_graphs["unblocked"], depot["node"], target_stop["node"],
                          vehicle_speed_mps=default_v_speed) is not None:
                    return "ground_blocked" if is_ground else "road_blocked"
            return "ground_unreachable" if is_ground else "road_unreachable"

        def _diagnose_aerial_no_alternate(own_stop, own_compliant):
            # If own stop failed parking slope OR any stop is reachable ignoring parking slope -> parking limit!
            if max_parking_slope is not None:
                any_road_stop = _nearest_reachable_stop(
                    scenario, graph, depot["node"], own_stop["asset_id"],
                    vehicle_speed_mps=default_v_speed, max_parking_slope_deg=None,
                )
                if any_road_stop is not None:
                    return "parking_slope_exceeded"
            return _diagnose_stop_reason(own_stop, own_compliant=True, is_ground=False)

        routable_assets = []
        for aid, group in sorted(groups.items(), key=stop_priority):
            own_stop = stops[aid]
            own_compliant = _stop_is_parking_compliant(scenario, own_stop, max_parking_slope)
            own_route = _route(
                scenario, graph, depot["node"], own_stop["node"],
                vehicle_speed_mps=default_v_speed,
            ) if own_compliant else None
            if not own_compliant or not own_route:
                g_reason = _diagnose_stop_reason(own_stop, own_compliant, is_ground=True)
                ground_results.extend(_ground_unassigned(scenario, aid, g_reason))
                ground_unavailable.add(aid)
                if not group:
                    continue
                alternate = _nearest_reachable_stop(
                    scenario, graph, depot["node"], aid,
                    vehicle_speed_mps=default_v_speed,
                    max_parking_slope_deg=max_parking_slope,
                )
                if alternate is None:
                    a_reason = _diagnose_aerial_no_alternate(own_stop, own_compliant)
                    unassigned.extend({"task_id": t["task_id"], "reason": a_reason}
                                      for t in group)
                    continue
                launch_overrides[aid] = alternate
                if not own_compliant:
                    parking_slope_relocations.append({
                        "asset_id": aid,
                        "original_stop_id": own_stop["stop_id"],
                        "original_slope_deg": _stop_slope_deg(scenario, own_stop),
                        "relocated_stop_id": alternate["stop_id"],
                        "relocated_slope_deg": _stop_slope_deg(scenario, alternate),
                    })
                warnings.append(f"{aid}: aerial launch from {alternate['stop_id']} ({g_reason}), ground work unassigned")
            routable_assets.append(aid)

        if enable_fleet_route_optimization and vehicles and routable_assets:
            # Configurable polynomial-time fleet route optimizer:
            # precomputes O(K^2) road legs, models realistic split-sortie + ground dwell & L1/L2 SLA,
            # builds multi-start fleet-marginal candidates, and runs bounded 2-opt/relocate/swap local search.
            v_ids = [v["vehicle_id"] for v in vehicles]
            v_cfg = {v["vehicle_id"]: v for v in vehicles}
            node_of = {aid: launch_overrides.get(aid, stops[aid])["node"] for aid in routable_assets}
            leg_cache = {}

            def _get_leg(a_node, b_node, spd):
                key = (a_node, b_node, round(float(spd), 3))
                if key not in leg_cache:
                    leg_cache[key] = _route(scenario, graph, a_node, b_node, vehicle_speed_mps=spd)
                return leg_cache[key]

            # Estimate per-asset realistic dwell (deploy + max(aerial_wave_time, ground_check_time) + recover)
            dwell_est = {}
            urgent_air_est = {}
            urgent_due = {}
            routine_due = {}
            unsupported_by_v = {vid: {} for vid in v_ids}
            for aid in routable_assets:
                grp = groups.get(aid, [])
                l_stop = launch_overrides.get(aid, stops[aid])
                l_pos = l_stop["position_m"]
                # Ground check duration at own stop
                g_dur = 0.0
                if aid not in ground_unavailable and l_stop.get("asset_id") == aid:
                    gw = [g for g in _ground_work(scenario, stops[aid], v_ids[0], 0.0, True)
                          if g["task_id"] in ground_task_scope and g.get("end_s") is not None]
                    if gw:
                        g_dur = max(float(g["end_s"]) for g in gw)
                # Aerial duration estimate across multi-UAV parallel waves & split sub-parts
                rep_v = vehicles[0]
                rep_conc = max(1, int(rep_v.get("max_concurrent_uavs", 1)))
                rep_turn = float(rep_v.get("battery_turnaround_s", 0.0))
                rep_uavs = fleet.get(v_ids[0]) or [u for u in scenario["uavs"] if not u.get("fixed_launch")]
                rep_u = rep_uavs[0] if rep_uavs else None
                u_spd = float(rep_u.get("cruise_speed_mps", 10.0)) if rep_u else 10.0
                u_usable = max(100.0, float(rep_u.get("battery_wh", 900.0)) - float(rep_u.get("reserve_wh", 180.0))) if rep_u else 720.0
                u_alt = float(rep_u.get("inspection_altitude_m", 38.0)) if rep_u else 38.0

                sortie_durs = []
                urg_dur = 0.0
                u_dl = math.inf
                r_dl = math.inf
                for tk in grp:
                    dl = float(tk.get("deadline_s", 86400.0))
                    is_urg = tk.get("alarm_level") in ("L1", "L2") or tk["type"] == "anomaly_recheck"
                    if is_urg:
                        u_dl = min(u_dl, dl)
                    else:
                        r_dl = min(r_dl, dl)
                    if rep_u is not None:
                        _, approx_wh, _, _ = _analytical_energy_estimate(scenario, l_pos, rep_u, [tk], u_alt)
                        # Physical flight time directly from geometry/speed (avoid inflating seconds with climb Wh!)
                        from pv_inspection_sim.core import _area as _r_area
                        swath_w = max(4.0, 2.0 * u_alt * math.tan(math.radians(float(rep_u.get("camera_fov_deg", 70.0)) / 2.0)) * (1.0 - float(rep_u.get("side_overlap", 0.25))))
                        t_rings = _task_target_rings(scenario, [tk])
                        t_area = sum(_r_area(r) for _, r in t_rings)
                        t_dist = max((distance(l_pos[:2], (sum(p[0] for p in r) / len(r), sum(p[1] for p in r) / len(r))) for _, r in t_rings), default=0.0)
                        est_s = max(120.0, (1.06 * (t_area / swath_w) + 2.0 * t_dist) / max(1.0, u_spd))
                        if _is_full_cell_routine(tk) and approx_wh > u_usable * 0.9:
                            n_parts = max(2, int(math.ceil(approx_wh / (0.72 * u_usable))))
                            part_s = (1.06 * (t_area / swath_w) / n_parts + 2.0 * t_dist) / max(1.0, u_spd)
                            sortie_durs.extend([part_s] * n_parts)
                        else:
                            sortie_durs.append(est_s + float(tk.get("service_s", 0.0)))
                            if is_urg:
                                urg_dur = max(urg_dur, est_s + float(tk.get("service_s", 0.0)))
                    else:
                        d_s = 600.0 + float(tk.get("service_s", 0.0))
                        sortie_durs.append(d_s)
                        if is_urg:
                            urg_dur = max(urg_dur, d_s)

                # Simulate parallel wave completion on rep_conc slots with battery turnaround
                slots = [0.0] * rep_conc
                for sd in sorted(sortie_durs, reverse=True):
                    si = min(range(rep_conc), key=slots.__getitem__)
                    slots[si] = (slots[si] + rep_turn if slots[si] > 0.0 else 0.0) + sd
                air_dur = max(slots) if slots else 0.0
                dep_s = float(rep_v.get("deploy_s", 90.0))
                rec_s = float(rep_v.get("recover_s", 90.0))
                dwell_est[aid] = dep_s + max(air_dur, g_dur) + rec_s
                urgent_air_est[aid] = dep_s + (urg_dur if urg_dur > 0.0 else air_dur)
                urgent_due[aid] = u_dl
                routine_due[aid] = r_dl
                for vid in v_ids:
                    unsupported_by_v[vid][aid] = sum(
                        not _eligible_aircraft(fleet[vid], [t], unavailable, use_vtol) for t in grp
                    )

            def _eval_vehicle_route(vid, r_list):
                spd = float(v_cfg[vid]["speed_mps"])
                cur = depot["node"]
                t_cur = float(start_time_s)
                rcost = 0.0
                dist_m = 0.0
                gt5_m = 0.0
                unsup = 0
                urg_miss = 0
                l0_miss = 0
                for aid in r_list:
                    nxt = node_of[aid]
                    leg = _get_leg(cur, nxt, spd)
                    if leg is None:
                        return None
                    unsup += unsupported_by_v[vid][aid]
                    rcost += float(leg.get("routing_cost_s", leg["travel_s"]))
                    dist_m += float(leg["distance_m"])
                    gt5_m += float(leg.get("steep_gt5_m", 0.0))
                    arr = t_cur + float(leg["travel_s"])
                    # Check L1/L2 SLA with headroom (L1 gets tighter headroom + heavy weight so L0/L2 never crowd L1!)
                    if urgent_due[aid] < 1e9:
                        urg_fin = arr + urgent_air_est[aid]
                        sla_margin = 0.85 if urgent_due[aid] <= 10800.0 else 0.95
                        if urg_fin > sla_margin * urgent_due[aid]:
                            urg_miss += 10 if urgent_due[aid] <= 10800.0 else 1
                    t_cur = arr + dwell_est[aid]
                    if routine_due[aid] < 1e9 and t_cur > 0.92 * routine_due[aid]:
                        l0_miss += 1
                    cur = nxt
                return (unsup, urg_miss, l0_miss, rcost, t_cur, gt5_m, dist_m)

            def _eval_fleet(r_map):
                tot_unsup = 0
                tot_urg = 0
                tot_l0 = 0
                tot_rcost = 0.0
                max_end = float(start_time_s)
                tot_gt5 = 0.0
                tot_dist = 0.0
                for vid in v_ids:
                    ev = _eval_vehicle_route(vid, r_map[vid])
                    if ev is None:
                        return None
                    u, um, lm, rc, end_t, g5, dm = ev
                    tot_unsup += u
                    tot_urg += um
                    tot_l0 += lm
                    tot_rcost += rc
                    if end_t > max_end:
                        max_end = end_t
                    tot_gt5 += g5
                    tot_dist += dm
                comp_score = tot_rcost + fleet_makespan_weight * (max_end - float(start_time_s))
                return (
                    tot_unsup,
                    tot_urg,
                    tot_l0,
                    round(comp_score, 3),
                    round(tot_gt5, 2),
                    round(tot_dist, 2),
                )

            def _greedy_build(asset_order, seed_split=False):
                cand_routes = {vid: [] for vid in v_ids}
                remaining = list(asset_order)
                if seed_split and len(v_ids) >= 2 and len(remaining) >= 2:
                    # Seed distinct vehicles with top-priority / urgent stops first
                    for idx_v, vid in enumerate(v_ids):
                        if remaining:
                            cand_routes[vid].append(remaining.pop(0))
                for aid in remaining:
                    best_ins = None
                    for vid in v_ids:
                        r_cur = cand_routes[vid]
                        for pos in range(len(r_cur) + 1):
                            trial = {k: list(v) for k, v in cand_routes.items()}
                            trial[vid].insert(pos, aid)
                            sc = _eval_fleet(trial)
                            if sc is None:
                                continue
                            cand_key = (sc, vid, pos)
                            if best_ins is None or cand_key < best_ins[0]:
                                best_ins = (cand_key, vid, pos)
                    if best_ins is None:
                        return None
                    _, b_vid, b_pos = best_ins
                    cand_routes[b_vid].insert(b_pos, aid)
                return cand_routes

            def _local_search(init_routes):
                cur_r = {vid: list(init_routes[vid]) for vid in v_ids}
                cur_sc = _eval_fleet(cur_r)
                if cur_sc is None:
                    return None, None
                for _ in range(max(1, fleet_local_search_iters)):
                    best_nb = None
                    best_nb_sc = cur_sc
                    # 1. Intra-vehicle 2-opt segment reversals
                    for vid in v_ids:
                        rl = cur_r[vid]
                        n_r = len(rl)
                        for i in range(n_r - 1):
                            for j in range(i + 1, n_r):
                                cand = {k: list(v) for k, v in cur_r.items()}
                                cand[vid] = rl[:i] + rl[i:j + 1][::-1] + rl[j + 1:]
                                sc = _eval_fleet(cand)
                                if sc is not None and sc < best_nb_sc:
                                    best_nb, best_nb_sc = cand, sc
                    # 2. Intra- and inter-vehicle single-stop relocate
                    for v1 in v_ids:
                        for i in range(len(cur_r[v1])):
                            item = cur_r[v1][i]
                            for v2 in v_ids:
                                max_p = len(cur_r[v2]) if v2 != v1 else len(cur_r[v2]) - 1
                                for j in range(max_p + 1):
                                    if v1 == v2 and j == i:
                                        continue
                                    cand = {k: list(v) for k, v in cur_r.items()}
                                    cand[v1].pop(i)
                                    cand[v2].insert(j, item)
                                    sc = _eval_fleet(cand)
                                    if sc is not None and sc < best_nb_sc:
                                        best_nb, best_nb_sc = cand, sc
                    # 3. Inter-vehicle stop swap
                    for a_idx in range(len(v_ids)):
                        for b_idx in range(a_idx + 1, len(v_ids)):
                            v1, v2 = v_ids[a_idx], v_ids[b_idx]
                            for i in range(len(cur_r[v1])):
                                for j in range(len(cur_r[v2])):
                                    cand = {k: list(v) for k, v in cur_r.items()}
                                    cand[v1][i], cand[v2][j] = cand[v2][j], cand[v1][i]
                                    sc = _eval_fleet(cand)
                                    if sc is not None and sc < best_nb_sc:
                                        best_nb, best_nb_sc = cand, sc
                    if best_nb is None:
                        break
                    cur_r, cur_sc = best_nb, best_nb_sc
                return cur_r, cur_sc

            # Multi-start deterministic candidates (no exhaustive enumeration, O(K^2) polynomial)
            order_urgent = sorted(routable_assets, key=lambda a: (urgent_due[a], -dwell_est[a], a))
            order_dwell = sorted(routable_assets, key=lambda a: (-dwell_est[a], urgent_due[a], a))
            order_dist = sorted(
                routable_assets,
                key=lambda a: (
                    0 if urgent_due[a] <= 10800.0 else 1,
                    -(_get_leg(depot["node"], node_of[a], default_v_speed) or {}).get("distance_m", 0.0),
                    a,
                ),
            )
            best_opt = None
            for ord_list, sp_flag in (
                (order_urgent, False),
                (order_urgent, True),
                (order_dwell, True),
                (order_dist, True),
            ):
                built = _greedy_build(ord_list, seed_split=sp_flag)
                if built is None:
                    continue
                improved_r, improved_sc = _local_search(built)
                if improved_r is not None and (best_opt is None or improved_sc < best_opt[0]):
                    best_opt = (improved_sc, improved_r)
            if best_opt is not None:
                routes = best_opt[1]
            else:
                for aid in routable_assets:
                    ground_results.extend(_ground_unassigned(scenario, aid))
                    unassigned.extend({"task_id": t["task_id"], "reason": "road_unreachable"} for t in groups[aid])
        else:
            for aid in routable_assets:
                group = groups[aid]
                own_stop = stops[aid]
                target_node = launch_overrides.get(aid, own_stop)["node"]

                def _est_asset_dwell_s(a_id):
                    grp = groups.get(a_id, [])
                    if not grp:
                        return 300.0
                    dwell = 180.0
                    for tk in grp:
                        if _is_full_cell_routine(tk):
                            a_area = float(scenario_asset(scenario, a_id).get("area_m2", 0.0))
                            if a_area <= 0.0:
                                from pv_inspection_sim.core import _area as _r_area
                                a_area = _r_area(scenario_asset(scenario, a_id)["polygon_xy_m"])
                            dwell += max(600.0, a_area / 650.0)
                        else:
                            dwell += 450.0 + float(tk.get("service_s", 0.0))
                    return dwell

                def _asset_min_deadline(a_id):
                    grp = groups.get(a_id, [])
                    return min((float(t.get("deadline_s", 86400.0)) for t in grp), default=86400.0)

                best = None
                for vehicle in vehicles:
                    vid = vehicle["vehicle_id"]
                    v_speed = float(vehicle["speed_mps"])
                    unsupported = sum(not _eligible_aircraft(fleet[vid], [t], unavailable, use_vtol)
                                      for t in group)
                    route = routes[vid]
                    sequence = [depot["node"]] + [launch_overrides.get(g, stops[g])["node"] for g in route]
                    for position in range(len(route) + 1):
                        trial_assets = route[:position] + [aid] + route[position:]
                        trial = sequence[:position + 1] + [target_node] + sequence[position + 1:]
                        total_cost = 0.0
                        cum_time = float(start_time_s)
                        sla_risk = 0
                        feasible = True
                        for idx_leg, (a, b) in enumerate(zip(trial, trial[1:])):
                            leg = _route(scenario, graph, a, b, vehicle_speed_mps=v_speed)
                            if leg is None:
                                feasible = False
                                break
                            total_cost += float(leg.get("routing_cost_s", leg["travel_s"]))
                            cum_time += float(leg["travel_s"]) + _est_asset_dwell_s(trial_assets[idx_leg])
                            if cum_time > 0.85 * _asset_min_deadline(trial_assets[idx_leg]):
                                sla_risk += 1
                        if not feasible:
                            continue
                        key = (unsupported, sla_risk, round(total_cost, 3), vid, position)
                        if best is None or key < best[0]:
                            best = (key, vehicle["vehicle_id"], position)
                if best is None:
                    ground_results.extend(_ground_unassigned(scenario, aid))
                    unassigned.extend({"task_id": t["task_id"], "reason": "road_unreachable"} for t in group)
                    continue
                _, vid, position = best
                routes[vid].insert(position, aid)

        stop_free = {}
        for vehicle in vehicles:
            vid = vehicle["vehicle_id"]
            v_speed = float(vehicle["speed_mps"])
            max_concurrent = int(vehicle.get("max_concurrent_uavs", 1))
            stagger_s = float(vehicle.get("launch_stagger_s", 30.0))
            turnaround_s = float(vehicle.get("battery_turnaround_s", 0.0))
            charger_channels = max(1, int(vehicle.get("charger_channels", max_concurrent)))
            deploy_s = float(vehicle["deploy_s"])
            recover_s = float(vehicle["recover_s"])

            current_node = depot["node"]
            current_time = start_time_s
            aircraft = fleet[vid]
            # Persist UAV availability & charger queue across vehicle stops!
            uav_free = {u["uav_id"]: start_time_s for u in aircraft}
            uav_sortie_count = {u["uav_id"]: 0 for u in aircraft}
            charger_free = [start_time_s] * charger_channels

            def _commit_mobile_sortie(uav, mission, used_l3, wait_turnaround, aid_ctx, stop_id_ctx,
                                      stop_sorties_list, active_intervals_list, pad_ref):
                uid = uav["uav_id"]
                if used_l3:
                    bundled_l3_committed.extend(used_l3)
                    tasks.extend(copy.deepcopy(used_l3))
                    execution_tasks.extend(copy.deepcopy(used_l3))
                had_prev = uav_sortie_count[uid] > 0
                mission["battery_swap_applied"] = had_prev and turnaround_s > 0.0
                mission["turnaround_wait_s"] = round(wait_turnaround, 3)
                sorties.append(mission)
                stop_sorties_list.append(mission)
                active_intervals_list.append((mission["start_time_s"], mission["end_s"]))
                uav_sortie_count[uid] += 1
                if turnaround_s > 0.0:
                    ch_idx = min(range(len(charger_free)), key=charger_free.__getitem__)
                    swap_start = max(mission["end_s"], charger_free[ch_idx])
                    swap_end = swap_start + turnaround_s
                    charger_free[ch_idx] = swap_end
                    uav_free[uid] = swap_end
                else:
                    uav_free[uid] = mission["end_s"]
                new_pad = (mission["start_time_s"] + stagger_s) if max_concurrent > 1 else (mission["end_s"] + stagger_s)
                events.append({
                    "timestamp_s": mission["start_time_s"],
                    "event": "takeoff",
                    "mission_id": mission["mission_id"],
                    "uav_id": uid,
                    "carrier_id": vid,
                    "stop_id": stop_id_ctx,
                    "target_asset_id": aid_ctx,
                    "task_ids": list(mission["task_ids"]),
                    "bundling_mode": mission["bundling_mode"],
                    "platform": mission["platform"],
                })
                return max(pad_ref, new_pad)

            for aid in routes[vid]:
                group = groups[aid]
                stop = stops[aid]
                launch_stop = launch_overrides.get(aid, stop)
                leg = _route(scenario, graph, current_node, launch_stop["node"],
                             vehicle_speed_mps=v_speed)
                if leg is None:
                    for task in group:
                        unassigned.append({"task_id": task["task_id"], "reason": "road_unreachable"})
                    if aid not in ground_unavailable:
                        ground_results.extend(_ground_unassigned(scenario, aid))
                    continue
                travel = float(leg["travel_s"])
                current_time = max(current_time, stop_free.get(launch_stop["stop_id"], 0.0) - travel)
                arrival = current_time + travel
                detour_used = launch_stop["stop_id"] != stop["stop_id"] or bool(blocked)
                vehicle_segments.append({
                    "vehicle_id": vid,
                    "stop_id": launch_stop["stop_id"],
                    "target_asset_id": aid,
                    "phase": "mobile_nest",
                    "distance_m": round(leg["distance_m"], 3),
                    "travel_s": round(travel, 3),
                    "deploy_s": round(deploy_s, 3),
                    "recover_s": round(recover_s, 3),
                    "road_classes": leg.get("road_classes", []),
                    "mean_slope_deg": leg.get("mean_slope_deg", 0.0),
                    "p95_slope_deg": leg.get("p95_slope_deg", 0.0),
                    "peak_slope_deg": leg.get("peak_slope_deg", leg.get("max_slope_deg", 0.0)),
                    "max_slope_deg": leg.get("peak_slope_deg", leg.get("max_slope_deg", 0.0)),
                    "steep_gt3_m": leg.get("steep_gt3_m", 0.0),
                    "steep_gt5_m": leg.get("steep_gt5_m", 0.0),
                    "excess_gt3_deg_m": leg.get("excess_gt3_deg_m", 0.0),
                    "slope_penalty_s": round(float(leg.get("slope_penalty_s", 0.0)), 3),
                    "routing_cost_s": round(float(leg.get("routing_cost_s", travel)), 3),
                    "stop_parking_slope_deg": round(_stop_slope_deg(scenario, launch_stop), 3),
                    "detour_used": detour_used,
                    "start_s": round(current_time, 3),
                    "end_s": round(arrival, 3),
                    "ready_s": round(arrival + deploy_s, 3),
                    "recovered_s": None,
                    "polyline_xy_m": leg["polyline_xy_m"],
                    "road_node_ids": leg["node_ids"],
                })
                events.append({
                    "timestamp_s": round(arrival, 3),
                    "event": "vehicle_arrived",
                    "vehicle_id": vid,
                    "stop_id": launch_stop["stop_id"],
                    "target_asset_id": aid,
                })
                ready = arrival + deploy_s
                pad_free = ready
                base_position = [
                    launch_stop["position_m"][0],
                    launch_stop["position_m"][1],
                    _elevation(scenario, launch_stop["position_m"][0], launch_stop["position_m"][1]),
                ]
                stop_sorties = []
                active_intervals = []
                ground_done_for_aid = False
                buckets = buckets_by_asset.get(aid, [])

                def _close_current_stop():
                    nonlocal current_time, current_node, ground_done_for_aid
                    landing = max([m["end_s"] for m in stop_sorties] + [ready])
                    if (not ground_done_for_aid and aid not in ground_unavailable
                            and launch_stop.get("asset_id") == aid):
                        ground_end = record_ground(stop, vid, ready)
                        ground_done_for_aid = True
                    else:
                        ground_end = landing
                    depart_s = max(landing, ground_end) + recover_s
                    stop_free[launch_stop["stop_id"]] = depart_s
                    vehicle_segments[-1]["recovered_s"] = round(depart_s, 3)
                    events.append({
                        "timestamp_s": round(depart_s, 3),
                        "event": "vehicle_recovered",
                        "vehicle_id": vid,
                        "stop_id": launch_stop["stop_id"],
                    })
                    current_time = depart_s
                    current_node = launch_stop["node"]
                    stop_sorties.clear()
                    active_intervals.clear()
                    return depart_s

                def _try_plan_at_current_stop(cand_list, t_batch, t_bmode, t_extra_l3):
                    """Try planning t_batch at current launch_stop obeying all vehicle constraints."""
                    best_local = None
                    fail_reasons = []
                    base_local = {
                        "base_id": launch_stop["stop_id"],
                        "position_m": base_position,
                        "available": True,
                        "capacity": max_concurrent,
                        "turnaround_s": turnaround_s,
                        "slot_occupancy_s": stagger_s,
                    }
                    cand_ordered = sorted(
                        cand_list,
                        key=lambda u: (
                            _earliest_vehicle_launch_time(
                                ready, pad_free, uav_free[u["uav_id"]], active_intervals, max_concurrent, stagger_s
                            ),
                            u["uav_id"],
                        ),
                    )
                    for uav in cand_ordered:
                        uid = uav["uav_id"]
                        start = _earliest_vehicle_launch_time(
                            ready, pad_free, uav_free[uid], active_intervals, max_concurrent, stagger_s
                        )
                        wait_turnaround = max(0.0, uav_free[uid] - ready) if uav_sortie_count[uid] > 0 else 0.0
                        mission, info, used_l3 = _plan_bucket_with_optional_l3(
                            base_local, uav, t_batch, t_bmode, t_extra_l3, start, "mobile",
                            launch_stop["stop_id"],
                        )
                        if mission is None:
                            fail_reasons.append(info.get("reason"))
                            continue
                        key = (0 if used_l3 else 1, mission["end_s"], uid)
                        if best_local is None or key < best_local[0]:
                            best_local = (key, uav, mission, used_l3, wait_turnaround)
                    return best_local, _pick_failure_reason(fail_reasons)

                def _try_energy_relocate_single(cand_list, single_batch, single_bmode, single_l3):
                    """Safely close current stop, drive to closer compliant pad, and launch single_batch."""
                    nonlocal launch_stop, base_position, ready, pad_free
                    # Fast check: if sweep-only energy (0 m transit) already exceeds usable battery, relocation cannot help
                    max_u = max(cand_list, key=lambda u: float(u.get("battery_wh", 0.0)) - float(u.get("reserve_wh", 0.0)))
                    t_poly, tgt_xy = _effective_target_geom(
                        scenario, single_batch[0], force_full_cell=_is_full_cell_routine(single_batch[0])
                    )
                    est_alt, _ = _strip_matched_altitude(scenario, max_u, t_poly)
                    min_cl = float(scenario["assumptions"].get("minimum_ground_clearance_m", 12))
                    if est_alt < min_cl + 2:
                        est_alt = max(float(max_u.get("inspection_altitude_m", 25.0)), min_cl + 3.0)
                    lb0, _, u_wh0, _ = _analytical_energy_estimate(
                        scenario, [tgt_xy[0], tgt_xy[1], 0.0], max_u, single_batch, est_alt
                    )
                    if lb0 > u_wh0 + 1e-6:
                        return None, "energy_exceeds_battery_with_return_and_reserve"

                    # Compute exact earliest departure time from current stop (after ALL airborne UAVs + ground work + recover)
                    est_landing = max([m["end_s"] for m in stop_sorties] + [ready])
                    est_gnd = est_landing
                    if (not ground_done_for_aid and aid not in ground_unavailable
                            and launch_stop.get("asset_id") == aid):
                        est_gnd = max([g["end_s"] for g in _ground_work(scenario, stop, vid, ready, True)
                                       if g["task_id"] in ground_task_scope and g.get("end_s") is not None] + [ready])
                    est_depart = max(est_landing, est_gnd) + recover_s

                    cur_stop_dist = distance(launch_stop["position_m"][:2], tgt_xy)
                    alt_cands = [
                        (s_alt, l_alt)
                        for s_alt, l_alt in _candidate_energy_launch_stops(
                            scenario, graph, launch_stop["node"], tgt_xy,
                            vehicle_speed_mps=v_speed, max_parking_slope_deg=max_parking_slope,
                            exclude_stop_ids=(launch_stop["stop_id"],), limit=5,
                        )
                        if distance(s_alt["position_m"][:2], tgt_xy) < cur_stop_dist - 15.0
                    ]
                    if not alt_cands:
                        return None, "energy_exceeds_battery_with_return_and_reserve"
                    reloc_reasons = []
                    for alt_stop, alt_leg in alt_cands:
                        alt_pos = [
                            alt_stop["position_m"][0], alt_stop["position_m"][1],
                            _elevation(scenario, alt_stop["position_m"][0], alt_stop["position_m"][1]),
                        ]
                        alt_travel = float(alt_leg["travel_s"])
                        reloc_depart = max(est_depart, stop_free.get(alt_stop["stop_id"], 0.0) - alt_travel)
                        alt_arr = reloc_depart + alt_travel
                        alt_ready = alt_arr + deploy_s
                        alt_base = {
                            "base_id": alt_stop["stop_id"],
                            "position_m": alt_pos,
                            "available": True,
                            "capacity": max_concurrent,
                            "turnaround_s": turnaround_s,
                            "slot_occupancy_s": stagger_s,
                        }
                        alt_best = None
                        seen_alt_fail = {}
                        for uav in cand_list:
                            uid = uav["uav_id"]
                            u_start = max(alt_ready, uav_free[uid])
                            spec_k = _uav_spec_key(uav)
                            if spec_k in seen_alt_fail and seen_alt_fail[spec_k] != "deadline_missed_after_release":
                                reloc_reasons.append(seen_alt_fail[spec_k])
                                continue
                            m_alt, info_alt, u_l3_alt = _plan_bucket_with_optional_l3(
                                alt_base, uav, single_batch, single_bmode, single_l3,
                                u_start, "mobile", alt_stop["stop_id"],
                            )
                            if m_alt is not None:
                                w_t = max(0.0, uav_free[uid] - alt_ready) if uav_sortie_count[uid] > 0 else 0.0
                                if alt_best is None or m_alt["end_s"] < alt_best[0]:
                                    alt_best = (m_alt["end_s"], uav, m_alt, u_l3_alt, w_t)
                            else:
                                r_alt = info_alt.get("reason")
                                reloc_reasons.append(r_alt)
                                seen_alt_fail[spec_k] = r_alt
                        if alt_best is not None:
                            # Cleanly close & recover previous stop BEFORE moving vehicle!
                            prev_stop_id = launch_stop["stop_id"]
                            actual_depart = _close_current_stop()
                            actual_reloc_depart = max(actual_depart, stop_free.get(alt_stop["stop_id"], 0.0) - alt_travel)
                            actual_arr = actual_reloc_depart + alt_travel
                            actual_ready = actual_arr + deploy_s
                            # Re-verify mission at exact actual_ready if clock shifted
                            _, uav, mission, used_l3, wait_turnaround = alt_best
                            if abs(actual_ready - alt_ready) > 1e-3:
                                u_start = max(actual_ready, uav_free[uav["uav_id"]])
                                mission, _, used_l3 = _plan_bucket_with_optional_l3(
                                    alt_base, uav, single_batch, single_bmode, single_l3,
                                    u_start, "mobile", alt_stop["stop_id"],
                                )
                                if mission is None:
                                    continue
                                wait_turnaround = max(0.0, uav_free[uav["uav_id"]] - actual_ready) if uav_sortie_count[uav["uav_id"]] > 0 else 0.0
                            vehicle_segments.append({
                                "vehicle_id": vid,
                                "stop_id": alt_stop["stop_id"],
                                "target_asset_id": aid,
                                "phase": "mobile_nest_energy_reloc",
                                "distance_m": round(alt_leg["distance_m"], 3),
                                "travel_s": round(alt_travel, 3),
                                "deploy_s": round(deploy_s, 3),
                                "recover_s": round(recover_s, 3),
                                "road_classes": alt_leg.get("road_classes", []),
                                "mean_slope_deg": alt_leg.get("mean_slope_deg", 0.0),
                                "p95_slope_deg": alt_leg.get("p95_slope_deg", 0.0),
                                "peak_slope_deg": alt_leg.get("peak_slope_deg", alt_leg.get("max_slope_deg", 0.0)),
                                "max_slope_deg": alt_leg.get("peak_slope_deg", alt_leg.get("max_slope_deg", 0.0)),
                                "steep_gt3_m": alt_leg.get("steep_gt3_m", 0.0),
                                "steep_gt5_m": alt_leg.get("steep_gt5_m", 0.0),
                                "excess_gt3_deg_m": alt_leg.get("excess_gt3_deg_m", 0.0),
                                "slope_penalty_s": round(float(alt_leg.get("slope_penalty_s", 0.0)), 3),
                                "routing_cost_s": round(float(alt_leg.get("routing_cost_s", alt_travel)), 3),
                                "stop_parking_slope_deg": round(_stop_slope_deg(scenario, alt_stop), 3),
                                "detour_used": True,
                                "energy_relocated": True,
                                "start_s": round(actual_reloc_depart, 3),
                                "end_s": round(actual_arr, 3),
                                "ready_s": round(actual_ready, 3),
                                "recovered_s": None,
                                "polyline_xy_m": alt_leg["polyline_xy_m"],
                                "road_node_ids": alt_leg["node_ids"],
                            })
                            events.append({
                                "timestamp_s": round(actual_arr, 3),
                                "event": "vehicle_arrived",
                                "vehicle_id": vid,
                                "stop_id": alt_stop["stop_id"],
                                "target_asset_id": aid,
                            })
                            launch_stop = alt_stop
                            base_position = alt_pos
                            ready = actual_ready
                            pad_free = actual_ready
                            mission["energy_relocated_from_stop"] = prev_stop_id
                            energy_relocations.append({
                                "asset_id": aid,
                                "task_ids": [t["task_id"] for t in single_batch],
                                "from_stop_id": prev_stop_id,
                                "to_stop_id": alt_stop["stop_id"],
                            })
                            return ((0, mission["end_s"], uav["uav_id"]), uav, mission, used_l3, wait_turnaround), None
                    return None, _pick_failure_reason(reloc_reasons) if reloc_reasons else "energy_exceeds_battery_with_return_and_reserve"

                for b_idx, (batch, bmode) in enumerate(buckets):
                    extra_l3 = l3_matches.get((aid, b_idx), [])
                    candidates = _eligible_aircraft(aircraft, batch, unavailable, use_vtol)
                    if not candidates:
                        for task in batch:
                            unassigned.append({"task_id": task["task_id"],
                                               "reason": "no_compatible_aircraft"})
                        unbundled_l3.extend(extra_l3)
                        continue

                    best, primary_fail_reason = _try_plan_at_current_stop(candidates, batch, bmode, extra_l3)
                    if best is not None:
                        _, uav, mission, used_l3, wait_turnaround = best
                        if extra_l3 and not used_l3:
                            unbundled_l3.extend(extra_l3)
                        pad_free = _commit_mobile_sortie(
                            uav, mission, used_l3, wait_turnaround, aid, launch_stop["stop_id"],
                            stop_sorties, active_intervals, pad_free,
                        )
                        continue

                    # Merged-bucket fallback: ALWAYS un-merge first so independent high-priority RECHECK
                    # is never dragged down by an oversized ROUTINE task!
                    sub_work_items = sorted(batch, key=_priority) if len(batch) > 1 else list(batch)
                    remaining_l3 = list(extra_l3)
                    for item_idx, single_task in enumerate(sub_work_items):
                        item_cands = _eligible_aircraft(aircraft, [single_task], unavailable, use_vtol)
                        if not item_cands:
                            unassigned.append({"task_id": single_task["task_id"], "reason": "no_compatible_aircraft"})
                            continue
                        attach_l3 = remaining_l3 if item_idx == 0 else []
                        single_mode = "unmerged_single_task" if len(batch) > 1 else bmode

                        # 1. If un-merged from a failed multi-task bucket, try single_task directly at current stop!
                        if len(batch) > 1:
                            s_best, s_reason = _try_plan_at_current_stop(item_cands, [single_task], single_mode, attach_l3)
                            if s_best is not None:
                                _, suav, smis, sused_l3, swait = s_best
                                if attach_l3 and sused_l3:
                                    remaining_l3 = []
                                pad_free = _commit_mobile_sortie(
                                    suav, smis, sused_l3, swait, aid, launch_stop["stop_id"],
                                    stop_sorties, active_intervals, pad_free,
                                )
                                continue
                        else:
                            s_reason = primary_fail_reason

                        # 2. Only trigger energy recovery when the root cause is genuinely energy!
                        if _is_energy_failure_reason(s_reason):
                            # 2a. Try relocating to a closer reachable, slope-compliant pad (safely after recovery)
                            if enable_stop_reloc:
                                r_best, r_reason = _try_energy_relocate_single(
                                    item_cands, [single_task], single_mode, attach_l3
                                )
                                if r_best is not None:
                                    _, ruav, rmis, rused_l3, rwait = r_best
                                    if attach_l3 and rused_l3:
                                        remaining_l3 = []
                                    pad_free = _commit_mobile_sortie(
                                        ruav, rmis, rused_l3, rwait, aid, launch_stop["stop_id"],
                                        stop_sorties, active_intervals, pad_free,
                                    )
                                    continue
                                if r_reason and not _is_energy_failure_reason(r_reason):
                                    s_reason = r_reason

                            # 2b. Exhaustive adaptive splitting preserving ALL separated wings & interior holes
                            if enable_task_split:
                                split_base = {
                                    "base_id": launch_stop["stop_id"],
                                    "position_m": base_position,
                                    "available": True,
                                    "capacity": max_concurrent,
                                    "turnaround_s": turnaround_s,
                                    "slot_occupancy_s": stagger_s,
                                }
                                ok_sp, final_subs, planned_subs, new_state, sp_reason = _adaptive_split_plan_mobile(
                                    single_task, item_cands, split_base, launch_stop["stop_id"],
                                    ready, uav_free, charger_free, pad_free, active_intervals,
                                    uav_sortie_count, max_concurrent, stagger_s, turnaround_s,
                                )
                                if ok_sp:
                                    cov_check = _verify_split_union_coverage(scenario, single_task, final_subs)
                                    _replace_in_execution_tasks(single_task["task_id"], final_subs)
                                    task_splits.append({
                                        "parent_task_id": single_task["task_id"],
                                        "asset_id": single_task["asset_ids"][0],
                                        "sub_task_ids": [st["task_id"] for st in final_subs],
                                        "sub_task_count": len(final_subs),
                                        **cov_check,
                                        "reason": "energy_exceeds_single_battery_split_exhaustive",
                                    })
                                    for st, s_uav, m_sub in planned_subs:
                                        sorties.append(m_sub)
                                        stop_sorties.append(m_sub)
                                        events.append({
                                            "timestamp_s": m_sub["start_time_s"],
                                            "event": "takeoff",
                                            "mission_id": m_sub["mission_id"],
                                            "uav_id": s_uav["uav_id"],
                                            "carrier_id": vid,
                                            "stop_id": launch_stop["stop_id"],
                                            "target_asset_id": aid,
                                            "task_ids": list(m_sub["task_ids"]),
                                            "bundling_mode": m_sub["bundling_mode"],
                                            "platform": m_sub["platform"],
                                        })
                                    s_free_n, s_chg_n, s_pad_n, s_act_n, s_cnt_n = new_state
                                    uav_free.update(s_free_n)
                                    charger_free[:] = s_chg_n
                                    pad_free = s_pad_n
                                    active_intervals[:] = s_act_n
                                    uav_sortie_count.update(s_cnt_n)
                                    continue
                                if sp_reason:
                                    s_reason = sp_reason

                        unassigned.append({"task_id": single_task["task_id"], "reason": s_reason})
                    if remaining_l3:
                        unbundled_l3.extend(remaining_l3)

                _close_current_stop()
                if not ground_done_for_aid and aid not in ground_unavailable:
                    ground_results.extend(_ground_unassigned(scenario, aid))
    else:
        fixed = scenario["fixed_base"]
        base = {
            "base_id": fixed["base_id"],
            "position_m": [fixed["position_m"][0], fixed["position_m"][1],
                           _elevation(scenario, fixed["position_m"][0], fixed["position_m"][1])],
            "available": True,
            "capacity": fixed["capacity"],
            "turnaround_s": float(fixed.get("turnaround_s", 120.0)),
            "slot_occupancy_s": fixed["slot_occupancy_s"],
        }
        aircraft = [u for u in scenario["uavs"] if u["uav_id"] not in unavailable
                    and (u.get("fixed_launch") or (use_vtol and u.get("platform") == "vtol"))]
        free = {u["uav_id"]: start_time_s for u in aircraft}
        uav_sortie_count = {u["uav_id"]: 0 for u in aircraft}
        pads = [start_time_s] * int(base["capacity"])

        ground_vehicle = next((v for v in scenario["vehicles"]
                               if v.get("available") and v["vehicle_id"] not in unavailable_vehicles), None)
        ground_clock = start_time_s
        ground_node = depot["node"]

        for aid, group in sorted(groups.items(), key=stop_priority):
            stop = stops[aid]
            if aid not in ground_assets:
                pass
            elif ground_vehicle is None:
                ground_results.extend(_ground_unassigned(scenario, aid, "no_ground_vehicle"))
            else:
                gv_speed = float(ground_vehicle["speed_mps"])
                leg = _route(scenario, graph, ground_node, stop["node"], vehicle_speed_mps=gv_speed)
                if leg is None or not stop.get("accessible", True):
                    ground_results.extend(_ground_unassigned(scenario, aid))
                else:
                    travel = float(leg["travel_s"])
                    arrival = ground_clock + travel
                    vehicle_segments.append({
                        "vehicle_id": ground_vehicle["vehicle_id"],
                        "stop_id": stop["stop_id"],
                        "target_asset_id": aid,
                        "phase": "ground_crew",
                        "distance_m": round(leg["distance_m"], 3),
                        "travel_s": round(travel, 3),
                        "deploy_s": 0.0,
                        "recover_s": 0.0,
                        "road_classes": leg.get("road_classes", []),
                        "mean_slope_deg": leg.get("mean_slope_deg", 0.0),
                        "p95_slope_deg": leg.get("p95_slope_deg", 0.0),
                        "peak_slope_deg": leg.get("peak_slope_deg", leg.get("max_slope_deg", 0.0)),
                        "max_slope_deg": leg.get("peak_slope_deg", leg.get("max_slope_deg", 0.0)),
                        "steep_gt3_m": leg.get("steep_gt3_m", 0.0),
                        "steep_gt5_m": leg.get("steep_gt5_m", 0.0),
                        "excess_gt3_deg_m": leg.get("excess_gt3_deg_m", 0.0),
                        "slope_penalty_s": round(float(leg.get("slope_penalty_s", 0.0)), 3),
                        "routing_cost_s": round(float(leg.get("routing_cost_s", travel)), 3),
                        "stop_parking_slope_deg": round(_stop_slope_deg(scenario, stop), 3),
                        "start_s": round(ground_clock, 3),
                        "end_s": round(arrival, 3),
                        "polyline_xy_m": leg["polyline_xy_m"],
                        "road_node_ids": leg["node_ids"],
                    })
                    ground_clock = record_ground(stop, ground_vehicle["vehicle_id"], arrival)
                    vehicle_segments[-1].update(ready_s=round(arrival, 3), recovered_s=round(ground_clock, 3))
                    ground_node = stop["node"]

            buckets = buckets_by_asset.get(aid, [])
            for b_idx, (batch, bmode) in enumerate(buckets):
                extra_l3 = l3_matches.get((aid, b_idx), [])
                candidates = _eligible_aircraft(aircraft, batch, unavailable, use_vtol)
                if not candidates:
                    for task in batch:
                        unassigned.append({"task_id": task["task_id"],
                                           "reason": "no_compatible_aircraft"})
                    unbundled_l3.extend(extra_l3)
                    continue

                def _try_fixed_batch(cand_list, t_batch, t_bmode, t_l3):
                    best_f = None
                    f_reasons = []
                    pad_i = min(range(len(pads)), key=pads.__getitem__)
                    for uav in cand_list:
                        uid = uav["uav_id"]
                        start = max(free[uid], pads[pad_i])
                        mission, info, used_l3 = _plan_bucket_with_optional_l3(
                            base, uav, t_batch, t_bmode, t_l3, start, "fixed", fixed["base_id"],
                        )
                        if mission is None:
                            f_reasons.append(info.get("reason"))
                            continue
                        key = (0 if used_l3 else 1, mission["end_s"], uid)
                        if best_f is None or key < best_f[0]:
                            best_f = (key, uav, mission, used_l3, pad_i)
                    return best_f, _pick_failure_reason(f_reasons)

                def _commit_fixed(uav, mission, used_l3, pad_i):
                    uid = uav["uav_id"]
                    if used_l3:
                        bundled_l3_committed.extend(used_l3)
                        tasks.extend(copy.deepcopy(used_l3))
                        execution_tasks.extend(copy.deepcopy(used_l3))
                    mission["battery_swap_applied"] = uav_sortie_count[uid] > 0
                    mission["turnaround_wait_s"] = round(float(base["turnaround_s"]) if uav_sortie_count[uid] > 0 else 0.0, 3)
                    sorties.append(mission)
                    uav_sortie_count[uid] += 1
                    free[uid] = mission["end_s"] + float(base["turnaround_s"])
                    pads[pad_i] = mission["end_s"] + float(base["slot_occupancy_s"])
                    events.append({
                        "timestamp_s": mission["start_time_s"],
                        "event": "takeoff",
                        "mission_id": mission["mission_id"],
                        "uav_id": uid,
                        "base_id": fixed["base_id"],
                        "target_asset_id": aid,
                        "task_ids": list(mission["task_ids"]),
                        "bundling_mode": mission["bundling_mode"],
                        "platform": mission["platform"],
                    })

                best, f_reason = _try_fixed_batch(candidates, batch, bmode, extra_l3)
                if best is not None:
                    _, uav, mission, used_l3, pad_i = best
                    if extra_l3 and not used_l3:
                        unbundled_l3.extend(extra_l3)
                    _commit_fixed(uav, mission, used_l3, pad_i)
                    continue

                # Un-merge failed multi-task bucket in fixed mode too so RECHECK is never dropped
                sub_work_items = sorted(batch, key=_priority) if len(batch) > 1 else list(batch)
                remaining_l3 = list(extra_l3)
                for item_idx, single_task in enumerate(sub_work_items):
                    item_cands = _eligible_aircraft(aircraft, [single_task], unavailable, use_vtol)
                    if not item_cands:
                        unassigned.append({"task_id": single_task["task_id"], "reason": "no_compatible_aircraft"})
                        continue
                    attach_l3 = remaining_l3 if item_idx == 0 else []
                    single_mode = "unmerged_single_task" if len(batch) > 1 else bmode
                    if len(batch) > 1:
                        sb, sr = _try_fixed_batch(item_cands, [single_task], single_mode, attach_l3)
                        if sb is not None:
                            _, suav, smis, sused_l3, spadi = sb
                            if attach_l3 and sused_l3:
                                remaining_l3 = []
                            _commit_fixed(suav, smis, sused_l3, spadi)
                            continue
                    else:
                        sr = f_reason

                    if _is_energy_failure_reason(sr) and enable_task_split:
                        ok_sp, final_subs, planned_subs, new_state, sp_reason = _adaptive_split_plan_fixed(
                            single_task, item_cands, base, fixed["base_id"],
                            free, pads, uav_sortie_count,
                        )
                        if ok_sp:
                            cov_check = _verify_split_union_coverage(scenario, single_task, final_subs)
                            _replace_in_execution_tasks(single_task["task_id"], final_subs)
                            task_splits.append({
                                "parent_task_id": single_task["task_id"],
                                "asset_id": single_task["asset_ids"][0],
                                "sub_task_ids": [st["task_id"] for st in final_subs],
                                "sub_task_count": len(final_subs),
                                **cov_check,
                                "reason": "energy_exceeds_single_battery_split_exhaustive",
                            })
                            for st, s_uav, m_sub in planned_subs:
                                sorties.append(m_sub)
                                events.append({
                                    "timestamp_s": m_sub["start_time_s"],
                                    "event": "takeoff",
                                    "mission_id": m_sub["mission_id"],
                                    "uav_id": s_uav["uav_id"],
                                    "base_id": fixed["base_id"],
                                    "target_asset_id": aid,
                                    "task_ids": list(m_sub["task_ids"]),
                                    "bundling_mode": m_sub["bundling_mode"],
                                    "platform": m_sub["platform"],
                                })
                            s_free_n, s_pads_n, s_cnt_n = new_state
                            free.update(s_free_n)
                            pads[:] = s_pads_n
                            uav_sortie_count.update(s_cnt_n)
                            continue
                        if sp_reason:
                            sr = sp_reason
                    unassigned.append({"task_id": single_task["task_id"], "reason": sr})
                if remaining_l3:
                    unbundled_l3.extend(remaining_l3)

    # If any L3 asset got ride-shared, annotate deferred record cleanly
    bundled_l3_assets = {t["asset_ids"][0] for t in bundled_l3_committed}
    for d in deferred:
        if d["asset_id"] in bundled_l3_assets:
            d["l3_rideshared"] = True

    blocked_edge_violations = _count_blocked_edge_violations(scenario, vehicle_segments, blocked)
    if blocked_edge_violations > 0:
        raise RuntimeError(f"Blocked road edge violation detected: {blocked_edge_violations}")

    margins = [
        float(s["energy_verification"]["return_reserve_margin_wh"])
        for s in sorties
        if s.get("executed", True) and isinstance(s.get("energy_verification"), dict)
    ]
    traversed_peak_slopes = [float(v.get("peak_slope_deg", v.get("max_slope_deg", 0.0))) for v in vehicle_segments]
    traversed_p95_slopes = [float(v.get("p95_slope_deg", 0.0)) for v in vehicle_segments]
    parking_slopes_used = [float(v.get("stop_parking_slope_deg", 0.0)) for v in vehicle_segments if v.get("stop_parking_slope_deg") is not None]
    tot_seg_dist = sum(float(v.get("distance_m", 0.0)) for v in vehicle_segments)
    mean_long_slope = (
        sum(float(v.get("mean_slope_deg", 0.0)) * float(v.get("distance_m", 0.0)) for v in vehicle_segments) / tot_seg_dist
        if tot_seg_dist > 1e-6 else 0.0
    )
    terrain_opt_summary = {
        "slope_routing_enabled": bool(t_cons.get("enable_slope_routing", False)),
        "fleet_route_optimization_enabled": bool(enable_fleet_route_optimization),
        "thresholds": {
            "slope_sampling_step_m": t_cons.get("slope_sampling_step_m", scenario.get("terrain", {}).get("resolution_m")),
            "steep_grade_threshold_deg": t_cons.get("steep_grade_threshold_deg"),
            "slope_speed_derate_per_deg": t_cons.get("slope_speed_derate_per_deg"),
            "steep_penalty_threshold_deg": t_cons.get("steep_penalty_threshold_deg", 3.0),
            "steep_excess_penalty_s_per_deg_m": t_cons.get("steep_excess_penalty_s_per_deg_m"),
            "severe_grade_penalty_s_per_m": t_cons.get("severe_grade_penalty_s_per_m"),
            "max_traversable_slope_deg": t_cons.get("max_traversable_slope_deg"),
            "max_parking_slope_deg": max_parking_slope,
            "source_note": t_cons.get("source_note", "default_no_slope_constraint"),
        },
        "slope_metric_definitions": {
            "peak_longitudinal_slope_deg": "True maximum longitudinal grade sampled at terrain grid resolution (30 m on South) along traversed ENU road segments; enforced as hard max_traversable_slope_deg gate.",
            "p95_longitudinal_slope_deg": "95th-percentile longitudinal grade across 30 m sampled road steps.",
            "mean_longitudinal_slope_deg": "Distance-weighted mean longitudinal grade across traversed road segments.",
            "max_parking_slope_used_deg": "Maximum local 2D DEM surface slope at occupied vehicle parking pads; enforced as hard max_parking_slope_deg gate.",
            "travel_s_vs_slope_penalty_s": "vehicle_segments[].travel_s is pure physical driving time (with grade speed derate); slope_penalty_s is strictly separate soft steep-grade routing cost.",
        },
        "blocked_road_ids": sorted(blocked),
        "blocked_edge_violations": blocked_edge_violations,
        "peak_longitudinal_slope_deg": round(max(traversed_peak_slopes, default=0.0), 3),
        "max_traversed_road_slope_deg": round(max(traversed_peak_slopes, default=0.0), 3),
        "p95_longitudinal_slope_deg": round(max(traversed_p95_slopes, default=0.0), 3),
        "mean_longitudinal_slope_deg": round(mean_long_slope, 3),
        "steep_gt3_m": round(sum(float(v.get("steep_gt3_m", 0.0)) for v in vehicle_segments), 2),
        "steep_gt5_m": round(sum(float(v.get("steep_gt5_m", 0.0)) for v in vehicle_segments), 2),
        "excess_gt3_deg_m": round(sum(float(v.get("excess_gt3_deg_m", 0.0)) for v in vehicle_segments), 2),
        "max_parking_slope_used_deg": round(max(parking_slopes_used, default=0.0), 3),
        "total_slope_penalty_s": round(sum(float(v.get("slope_penalty_s", 0.0)) for v in vehicle_segments), 3),
        "parking_slope_relocations": parking_slope_relocations,
        "energy_stop_relocations": energy_relocations,
        "energy_task_splits": task_splits,
        "min_return_reserve_margin_wh": round(min(margins), 3) if margins else None,
        "all_sorties_return_energy_verified": all(m >= -1e-6 for m in margins),
    }

    return _result(
        scenario, launch_mode, screened, use_vtol, screening, tasks,
        ground_defs, deferred, sorties, vehicle_segments,
        ground_results, unassigned, events, warnings,
        plan_kwargs={
            "strategy": strategy,
            "max_scan_age_days": max_scan_age_days,
            "blocked_road_ids": blocked,
            "unavailable_uavs": unavailable,
            "unavailable_vehicles": unavailable_vehicles,
            "task_overrides_applied": task_overrides is not None,
            "start_time_s": start_time_s,
            "allow_shared_evidence_merge": allow_shared_evidence_merge,
            "enable_spatial_bundling": enable_spatial_bundling,
            "use_string_cluster_recheck": use_string_cluster_recheck,
            "enable_slope_routing": bool(t_cons.get("enable_slope_routing", False)),
            "terrain_constraints_override": terrain_constraints_override,
            "terrain_optimization": terrain_opt_summary,
            "bundled_l3_tasks": bundled_l3_committed,
            "unbundled_l3_pool": unbundled_l3,
            "execution_tasks": execution_tasks,
            "task_splits": task_splits,
        },
    )


def _assign_event_ids(events, plan_version=1):
    """Attach monotonic immutable event metadata without altering timestamps."""
    ordered = sorted(events, key=lambda e: (e["timestamp_s"], e.get("seq", 0), e["event"]))
    for idx, ev in enumerate(ordered, 1):
        ev.setdefault("event_id", f"EV-V{plan_version}-{idx:04d}")
        ev.setdefault("plan_version", plan_version)
        ev["seq"] = idx
    return ordered


def _result(scenario, launch_mode, screened, use_vtol, screening, tasks,
            ground_defs, deferred, sorties, vehicle_segments, ground_results,
            unassigned, events, warnings, plan_kwargs=None):
    pk = plan_kwargs or {}
    execution_tasks = pk.get("execution_tasks") if pk.get("execution_tasks") is not None else tasks
    task_splits = list(pk.get("task_splits", []))
    sorties.sort(key=lambda s: (s["start_time_s"], s["uav_id"], s["mission_id"]))
    vehicle_segments.sort(key=lambda v: (v["start_s"], v["vehicle_id"]))
    for m in sorties:
        if m.get("executed", True):
            events.append({
                "timestamp_s": m["end_s"],
                "event": "landed",
                "mission_id": m["mission_id"],
                "uav_id": m["uav_id"],
                "carrier_id": m.get("carrier_id"),
                "stop_id": m["stop_id"],
                "task_ids": m["task_ids"],
            })
    scope = {d["task_id"] for d in ground_defs}
    ground_results = _dedupe_ground_results([g for g in ground_results if g["task_id"] in scope])
    present = {g["task_id"] for g in ground_results}
    ground_results = _dedupe_ground_results(ground_results + [
        _unscheduled_ground(d) for d in ground_defs if d["task_id"] not in present
    ])
    ground_unassigned = sorted(g["task_id"] for g in ground_results if g["status"] != "completed")
    metrics = plan_metrics(
        sorties, vehicle_segments, tasks,
        ground_results=ground_results, unassigned=unassigned,
        execution_tasks=execution_tasks, task_splits=task_splits,
    )
    bundled_l3 = pk.get("bundled_l3_tasks", [])
    unbundled_l3 = pk.get("unbundled_l3_pool", [])
    metrics.update({
        "launch_mode": launch_mode,
        "screened": bool(screened),
        "use_vtol": bool(use_vtol),
        "deferred_task_count": len(deferred),
        "ground_task_completed_count": sum(g["status"] == "completed" for g in ground_results),
        "ground_task_count": len(ground_results),
        "ground_task_required_count": len(ground_defs),
        "ground_unassigned_task_ids": ground_unassigned,
        "screened_alarm_count": screening["stats"]["alarm_count"],
        "screened_affected_assets": screening["stats"]["affected_asset_count"],
        "pending_l3_count": screening["stats"].get("pending_l3_count", 0),
        "bundled_l3_count": len(bundled_l3),
        "unbundled_l3_pool_count": len(unbundled_l3),
        "total_assets": len(scenario["assets"]),
    })
    if deferred:
        warnings.append("non-due no-alarm periodic tasks are deferred, not counted as covered")

    mobile_bases = [
        {
            "vehicle_id": v["vehicle_id"],
            "platform": v.get("platform", "mobile_nest"),
            "max_concurrent_uavs": v.get("max_concurrent_uavs", 1),
            "battery_turnaround_s": v.get("battery_turnaround_s", 0.0),
            "available": v.get("available", True),
        }
        for v in scenario.get("vehicles", [])
    ]
    indexed_events = _assign_event_ids(events, plan_version=1)

    return {
        "schema_version": "1.0",
        "station_id": scenario.get("station_id", scenario["scenario_id"]),
        "environment_id": scenario.get("environment_id", scenario["scenario_id"]),
        "plan_id": f"AIRGROUND-{launch_mode}-{'screened' if screened else 'full'}-{'vtol' if use_vtol else 'mr'}",
        "plan_version": 1,
        "scenario_id": scenario["scenario_id"],
        "boundary_status": scenario.get("boundary_status", "unverified_boundary"),
        "data_source": ("synthetic_air_ground_simulation"
                        if scenario["data_source"] == "synthetic_air_ground"
                        else scenario["data_source"]),
        "plan_status": "feasible" if not unassigned and not ground_unassigned else "partial",
        "launch_mode": launch_mode,
        "screened": bool(screened),
        "use_vtol": bool(use_vtol),
        "strategy": pk.get("strategy", "S4"),
        "mobile_bases": mobile_bases,
        "screening": screening,
        "pending_l3_pool": screening.get("pending_l3_pool", []),
        "bundled_l3_tasks": [t["task_id"] for t in bundled_l3],
        "unbundled_l3_pool": [t["task_id"] for t in unbundled_l3],
        "tasks": tasks,
        "execution_tasks": execution_tasks,
        "task_splits": task_splits,
        "ground_task_definitions": ground_defs,
        "deferred_tasks": deferred,
        "sorties": sorties,
        "missions": sorties,
        "interrupted_sorties": [],
        "vehicle_segments": vehicle_segments,
        "terrain_optimization": pk.get("terrain_optimization", {}),
        "ground_tasks": ground_results,
        "unassigned_tasks": unassigned,
        "events": indexed_events,
        "warnings": warnings,
        "metrics": metrics,
        "planning_assumptions": {
            "launch_mode": launch_mode,
            "screened": bool(screened),
            "use_vtol": bool(use_vtol),
            "strategy": pk.get("strategy", "S4"),
            "max_scan_age_days": pk.get("max_scan_age_days", 5.0),
            "blocked_road_ids": sorted(pk.get("blocked_road_ids", ())),
            "unavailable_uavs": sorted(pk.get("unavailable_uavs", ())),
            "unavailable_vehicles": sorted(pk.get("unavailable_vehicles", ())),
            "start_time_s": float(pk.get("start_time_s", 0.0)),
            "task_overrides_applied": pk.get("task_overrides_applied", False),
            "allow_shared_evidence_merge": bool(pk.get("allow_shared_evidence_merge", False)),
            "enable_spatial_bundling": bool(pk.get("enable_spatial_bundling", False)),
            "use_string_cluster_recheck": bool(pk.get("use_string_cluster_recheck", False)),
            "enable_slope_routing": pk.get("enable_slope_routing"),
            "terrain_constraints_override": pk.get("terrain_constraints_override"),
            "event_boundary": "immutable_event_sourcing; completed work frozen, in-flight interrupted",
        },
    }


from .closure import replan_closed_loop, run_closed_loop  # noqa: E402,F401
