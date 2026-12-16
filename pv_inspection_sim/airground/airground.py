"""Stage-0 telemetry cleaning, L0-L3 4-level alarm screening, spatial bundling,
and stop-level air-ground scheduling.
"""
from __future__ import annotations

import copy
import math
import statistics

from pv_inspection_sim.core import Planner, simulate

from .model import distance, plan_metrics, shortest_route, shortest_time_route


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


def _graph(scenario, blocked_road_ids=()):
    """Build the runtime road graph with edge lengths and optional road speed classes."""
    blocked = set(blocked_road_ids)
    nodes = scenario["road_graph"]["nodes"]
    graph = {}
    for road in scenario["roads"]:
        road_id = road["road_id"]
        if road_id in blocked:
            continue
        road_speed = float(road.get("speed_mps", 0.0) or 0.0)
        road_class = road.get("road_class", "standard")
        for a, b in scenario.get("road_edges", {}).get(road_id, []):
            length = distance(nodes[a], nodes[b])
            if road_speed > 0.0:
                graph.setdefault(a, []).append((b, length, road_speed, road_class))
                graph.setdefault(b, []).append((a, length, road_speed, road_class))
            else:
                graph.setdefault(a, []).append((b, length))
                graph.setdefault(b, []).append((a, length))
    return graph


def _route(scenario, graph, start_node, end_node, *, vehicle_speed_mps=None):
    if vehicle_speed_mps is not None:
        result = shortest_time_route(graph, start_node, end_node, default_speed_mps=vehicle_speed_mps)
        if result is None:
            return None
        travel_s, length, nodes, classes = result
        return {
            "distance_m": length,
            "travel_s": travel_s,
            "node_ids": nodes,
            "road_classes": classes,
            "polyline_xy_m": [scenario["road_graph"]["nodes"][n] for n in nodes],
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


def _effective_target_geom(scenario, task, force_full_cell=False):
    """Return the polygon & center a task needs covered (cluster or full cell)."""
    aid = task["asset_ids"][0]
    asset = scenario_asset(scenario, aid)
    if not force_full_cell and task.get("target_polygon_xy_m"):
        return task["target_polygon_xy_m"], task.get("target_center_xy_m", asset["center_xy_m"])
    return asset["polygon_xy_m"], asset["center_xy_m"]


def _planner_view(scenario, base, uav, tasks, altitude):
    """Build a core.Planner scenario view supporting single or bundled multi-task sorties.

    When a sortie bundles multiple tasks (same-cell L2+L0 merge or cross-cell
    L2+L3 ride-sharing), constructs ONE composite core task whose ``asset_ids``
    visit each unique target geometry sequentially in a single terrain-following
    flight with one battery budget and one independent replay check.
    """
    has_routine_on = {t["asset_ids"][0] for t in tasks if t["type"] == "routine_coverage"}
    view_assets = []
    ordered_geom_ids = []
    seen_geom_keys = set()

    for idx, task in enumerate(tasks):
        aid = task["asset_ids"][0]
        force_full = aid in has_routine_on
        if not force_full and task.get("target_cluster_polygons_xy_m"):
            polys = task["target_cluster_polygons_xy_m"]
        else:
            poly, _ = _effective_target_geom(scenario, task, force_full_cell=force_full)
            polys = [poly]
        for sub_idx, poly in enumerate(polys):
            geom_key = (aid, tuple((round(p[0], 2), round(p[1], 2)) for p in poly))
            if geom_key in seen_geom_keys:
                continue
            seen_geom_keys.add(geom_key)
            gid = (aid if (len(tasks) == 1 and len(polys) == 1 and not task.get("target_polygon_xy_m"))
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


def _sortie(scenario, base, uav, tasks, start_s, strategy, phase, stop_id,
            *, bundling_mode="single_task"):
    has_routine_on = {t["asset_ids"][0] for t in tasks if t["type"] == "routine_coverage"}
    first_is_full = tasks[0]["asset_ids"][0] in has_routine_on
    if not first_is_full and tasks[0].get("target_cluster_polygons_xy_m"):
        primary_poly = tasks[0]["target_cluster_polygons_xy_m"][0]
    else:
        primary_poly, _ = _effective_target_geom(scenario, tasks[0], force_full_cell=first_is_full)
    altitude, strips = _strip_matched_altitude(scenario, uav, primary_poly)
    min_clear = float(scenario["assumptions"].get("minimum_ground_clearance_m", 12))
    if altitude < min_clear + 2:
        # Clamp safely up to nominal inspection altitude if sub-cluster is narrow
        altitude = max(float(uav.get("inspection_altitude_m", 25.0)), min_clear + 3.0)
        if altitude < min_clear + 2:
            return None, {"reason": "terrain_clearance_insufficient_for_full_strip_coverage"}

    view = _planner_view(scenario, base, uav, tasks, altitude)
    plan = Planner(view, strategy).plan(f"{phase}-{uav['uav_id']}")
    if not plan["missions"]:
        return None, {
            "reason": plan["unassigned_tasks"][0]["reason"] if plan["unassigned_tasks"] else "no_plan",
            "plan": plan,
        }
    mission = copy.deepcopy(plan["missions"][0])
    planner_start = float(mission["waypoints"][0]["timestamp_s"])
    actual_start = round(max(float(start_s), max(float(t.get("release_time_s", 0)) for t in tasks)), 3)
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

    # Verify independent replay before renaming virtual asset_ids back to real asset_ids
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

    mission.update({
        "mission_id": f"M-{tasks[0]['task_id']}-{attempt:02d}",
        "task_ids": [t["task_id"] for t in tasks],
        "asset_ids": ordered_asset_ids,
        "target_cluster_ids": all_target_clusters,
        "bundling_mode": bundling_mode if len(tasks) > 1 else "single_task",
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


def _nearest_reachable_stop(scenario, graph, depot_node, asset_id, *, vehicle_speed_mps=None):
    target = scenario_asset(scenario, asset_id)
    best = None
    for stop in scenario["stops"]:
        if not stop.get("accessible", True):
            continue
        route = _route(scenario, graph, depot_node, stop["node"], vehicle_speed_mps=vehicle_speed_mps)
        if route is None:
            continue
        d = distance(stop["position_m"][:2], target["center_xy_m"])
        if best is None or (d, stop["stop_id"]) < best[0]:
            best = ((d, stop["stop_id"]), stop)
    return best[1] if best else None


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
                has_routine = any(t["type"] == "routine_coverage" for t in btasks)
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
                 max_rideshare_distance_m=450.0):
    """Plan one stop-level air-ground mission with 4-level alarms & spatial bundling."""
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
    graph = _graph(scenario, blocked)
    depot = scenario["depot"]
    sorties, vehicle_segments, ground_results, events, unassigned = [], [], [], [], []
    warnings = []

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
                bundling_mode=cmode,
            )
            if mission is not None:
                return mission, info, list(extra_l3)
        mission, info = _sortie(
            scenario, base, uav, batch, start, strategy, phase, stop_id,
            bundling_mode=bmode,
        )
        return mission, info, []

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

        for aid, group in sorted(groups.items(), key=stop_priority):
            own_stop = stops[aid]
            if not own_stop.get("accessible", True) or not _route(
                    scenario, graph, depot["node"], own_stop["node"],
                    vehicle_speed_mps=default_v_speed):
                ground_results.extend(_ground_unassigned(scenario, aid))
                ground_unavailable.add(aid)
                if not group:
                    continue
                alternate = _nearest_reachable_stop(
                    scenario, graph, depot["node"], aid, vehicle_speed_mps=default_v_speed
                )
                if alternate is None:
                    unassigned.extend({"task_id": t["task_id"], "reason": "road_unreachable"}
                                      for t in group)
                    continue
                launch_overrides[aid] = alternate
                warnings.append(f"{aid}: aerial launch from {alternate['stop_id']}, ground work unassigned")
            target_node = launch_overrides.get(aid, own_stop)["node"]
            best = None
            for vehicle in vehicles:
                vid = vehicle["vehicle_id"]
                v_speed = float(vehicle["speed_mps"])
                unsupported = sum(not _eligible_aircraft(fleet[vid], [t], unavailable, use_vtol)
                                  for t in group)
                route = routes[vid]
                sequence = [depot["node"]] + [launch_overrides.get(g, stops[g])["node"] for g in route]
                for position in range(len(route) + 1):
                    trial = sequence[:position + 1] + [target_node] + sequence[position + 1:]
                    total_cost = 0.0
                    feasible = True
                    for a, b in zip(trial, trial[1:]):
                        leg = _route(scenario, graph, a, b, vehicle_speed_mps=v_speed)
                        if leg is None:
                            feasible = False
                            break
                        total_cost += leg["travel_s"]
                    if not feasible:
                        continue
                    key = (unsupported, round(total_cost, 3), vid, position)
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
                    "detour_used": detour_used,
                    "start_s": round(current_time, 3),
                    "end_s": round(arrival, 3),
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
                vehicle_segments[-1]["ready_s"] = round(ready, 3)

                pad_free = ready
                base_position = [
                    launch_stop["position_m"][0],
                    launch_stop["position_m"][1],
                    _elevation(scenario, launch_stop["position_m"][0], launch_stop["position_m"][1]),
                ]
                stop_sorties = []
                active_end_times = []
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
                    best = None
                    for uav in candidates:
                        uid = uav["uav_id"]
                        # Respect vehicle concurrency limit & staggered pad slot
                        slot_ready = pad_free
                        if len(active_end_times) >= max_concurrent:
                            earliest_slot = sorted(active_end_times)[-max_concurrent]
                            slot_ready = max(slot_ready, earliest_slot + stagger_s)
                        uav_ready = max(ready, uav_free[uid])
                        wait_turnaround = max(0.0, uav_free[uid] - ready) if uav_sortie_count[uid] > 0 else 0.0
                        start = max(slot_ready, uav_ready)
                        base = {
                            "base_id": launch_stop["stop_id"],
                            "position_m": base_position,
                            "available": True,
                            "capacity": max_concurrent,
                            "turnaround_s": turnaround_s,
                            "slot_occupancy_s": stagger_s,
                        }
                        mission, info, used_l3 = _plan_bucket_with_optional_l3(
                            base, uav, batch, bmode, extra_l3, start, "mobile",
                            launch_stop["stop_id"],
                        )
                        if mission is None:
                            continue
                        key = (0 if used_l3 else 1, mission["end_s"], uid)
                        if best is None or key < best[0]:
                            best = (key, uav, mission, used_l3, wait_turnaround)
                    if best is None:
                        for task in batch:
                            unassigned.append({"task_id": task["task_id"],
                                               "reason": "energy_or_path_infeasible"})
                        unbundled_l3.extend(extra_l3)
                        continue
                    _, uav, mission, used_l3, wait_turnaround = best
                    uid = uav["uav_id"]
                    if extra_l3 and not used_l3:
                        unbundled_l3.extend(extra_l3)
                    elif used_l3:
                        bundled_l3_committed.extend(used_l3)
                        tasks.extend(copy.deepcopy(used_l3))
                    had_prev = uav_sortie_count[uid] > 0
                    mission["battery_swap_applied"] = had_prev and turnaround_s > 0.0
                    mission["turnaround_wait_s"] = round(wait_turnaround, 3)

                    sorties.append(mission)
                    stop_sorties.append(mission)
                    active_end_times.append(mission["end_s"])
                    uav_sortie_count[uid] += 1

                    # Schedule battery swap / charge queue on the vehicle
                    if turnaround_s > 0.0:
                        ch_idx = min(range(len(charger_free)), key=charger_free.__getitem__)
                        swap_start = max(mission["end_s"], charger_free[ch_idx])
                        swap_end = swap_start + turnaround_s
                        charger_free[ch_idx] = swap_end
                        uav_free[uid] = swap_end
                    else:
                        uav_free[uid] = mission["end_s"]

                    if max_concurrent <= 1:
                        pad_free = mission["end_s"] + stagger_s
                    else:
                        # Parallel staggered launch: pad frees after takeoff clearance
                        pad_free = mission["start_time_s"] + stagger_s

                    events.append({
                        "timestamp_s": mission["start_time_s"],
                        "event": "takeoff",
                        "mission_id": mission["mission_id"],
                        "uav_id": uid,
                        "carrier_id": vid,
                        "stop_id": launch_stop["stop_id"],
                        "target_asset_id": aid,
                        "task_ids": list(mission["task_ids"]),
                        "bundling_mode": mission["bundling_mode"],
                        "platform": mission["platform"],
                    })

                landing = max([m["end_s"] for m in stop_sorties] + [ready])
                if aid not in ground_unavailable and launch_stop["asset_id"] == aid:
                    ground_end = record_ground(stop, vid, ready)
                else:
                    if aid not in ground_unavailable:
                        ground_results.extend(_ground_unassigned(scenario, aid))
                    ground_end = landing
                current_time = max(landing, ground_end) + recover_s
                stop_free[launch_stop["stop_id"]] = current_time
                vehicle_segments[-1]["recovered_s"] = round(current_time, 3)
                events.append({
                    "timestamp_s": round(current_time, 3),
                    "event": "vehicle_recovered",
                    "vehicle_id": vid,
                    "stop_id": launch_stop["stop_id"],
                })
                current_node = launch_stop["node"]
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
                best = None
                pad = min(range(len(pads)), key=pads.__getitem__)
                for uav in candidates:
                    uid = uav["uav_id"]
                    start = max(free[uid], pads[pad])
                    mission, info, used_l3 = _plan_bucket_with_optional_l3(
                        base, uav, batch, bmode, extra_l3, start, "fixed", fixed["base_id"],
                    )
                    if mission is None:
                        continue
                    key = (0 if used_l3 else 1, mission["end_s"], uid)
                    if best is None or key < best[0]:
                        best = (key, uav, mission, used_l3)
                if best is None:
                    for task in batch:
                        unassigned.append({"task_id": task["task_id"],
                                           "reason": "energy_or_path_infeasible"})
                    unbundled_l3.extend(extra_l3)
                    continue
                _, uav, mission, used_l3 = best
                uid = uav["uav_id"]
                if extra_l3 and not used_l3:
                    unbundled_l3.extend(extra_l3)
                elif used_l3:
                    bundled_l3_committed.extend(used_l3)
                    tasks.extend(copy.deepcopy(used_l3))
                mission["battery_swap_applied"] = uav_sortie_count[uid] > 0
                mission["turnaround_wait_s"] = round(float(base["turnaround_s"]) if uav_sortie_count[uid] > 0 else 0.0, 3)
                sorties.append(mission)
                uav_sortie_count[uid] += 1
                free[uid] = mission["end_s"] + float(base["turnaround_s"])
                pads[pad] = mission["end_s"] + float(base["slot_occupancy_s"])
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

    # If any L3 asset got ride-shared, annotate deferred record cleanly
    bundled_l3_assets = {t["asset_ids"][0] for t in bundled_l3_committed}
    for d in deferred:
        if d["asset_id"] in bundled_l3_assets:
            d["l3_rideshared"] = True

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
            "bundled_l3_tasks": bundled_l3_committed,
            "unbundled_l3_pool": unbundled_l3,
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
        "ground_task_definitions": ground_defs,
        "deferred_tasks": deferred,
        "sorties": sorties,
        "missions": sorties,
        "interrupted_sorties": [],
        "vehicle_segments": vehicle_segments,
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
            "event_boundary": "immutable_event_sourcing; completed work frozen, in-flight interrupted",
        },
    }


from .closure import replan_closed_loop, run_closed_loop  # noqa: E402,F401
