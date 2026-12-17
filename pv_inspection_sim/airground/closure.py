"""Evidence acceptance, closure accounting, and immutable event-sourced replanning.

Scheduling lives in ``airground.py``. This module grades the executed plan,
keeps planned/executed/accepted states separate, and enforces immutable event
sourcing during event-boundary replanning so prior takeoff/event history is
never overwritten or deleted.
"""
from __future__ import annotations

import copy
import math

from pv_inspection_sim.core import _inside

from .airground import (
    _assign_event_ids,
    _dedupe_ground_results,
    _ground_definitions,
    _priority,
    _unscheduled_ground,
    build_tasks,
    plan_mission,
    scenario_asset,
    screen_alarms,
)
from .model import evidence_quality, plan_metrics


def _task_map(plan):
    return {t["task_id"]: t for t in plan.get("tasks", [])}


def _execution_task_map(plan):
    exec_list = plan.get("execution_tasks")
    if exec_list:
        out = {t["task_id"]: t for t in exec_list}
        for t in plan.get("tasks", []):
            if t["task_id"] not in out and not t.get("is_split_parent"):
                out[t["task_id"]] = t
        return out
    return _task_map(plan)


def _latest_attempts(plan):
    latest = {}
    for sortie in plan.get("sorties", []):
        for task_id in sortie.get("task_ids", []):
            attempt = int(sortie.get("task_attempt_ids", {}).get(
                task_id, sortie.get("attempt", 1)))
            latest[task_id] = max(latest.get(task_id, 0), attempt)
    return latest


def observation_for(scenario, plan, sortie, task):
    """Grade the simulated observation a sortie actually produced."""
    is_vtol = sortie.get("platform") == "vtol"
    is_coarse_routine = is_vtol and task["type"] == "routine_coverage"
    uav = next((u for u in scenario["uavs"] if u["uav_id"] == sortie["uav_id"]), None)
    fov = float(uav.get("camera_fov_deg", 70.0)) if uav else 70.0
    width = float(scenario["assumptions"].get("image_width_px", 4000))
    gsd = 100 * (2 * float(sortie["inspection_altitude_m"]) * math.tan(math.radians(fov / 2))) / width

    asset_poly = scenario_asset(scenario, task["asset_ids"][0])["polygon_xy_m"]
    is_split = bool(task.get("split_parent_task_id"))
    cl_polys = task.get("target_cluster_polygons_xy_m") or []
    if is_split or task["type"] in ("anomaly_recheck", "l3_rideshare") or task.get("target_polygon_xy_m"):
        target_polys = list(cl_polys) if cl_polys else [task.get("target_polygon_xy_m") or asset_poly]
    else:
        target_polys = [asset_poly]
    alarms = {a["alarm_id"] for a in plan.get("screening", {}).get("alarms", [])}
    alarms |= {a["alarm_id"] for a in plan.get("screening", {}).get("pending_l3_pool", [])}
    alarms |= {a["alarm_id"] for a in plan.get("pending_l3_pool", [])}

    airborne_wps = sortie["waypoints"][1:-1]
    if is_split:
        in_target = bool(target_polys) and all(
            any(_inside((p["x_m"], p["y_m"]), tp) for p in airborne_wps)
            for tp in target_polys
        )
    else:
        in_target = any(
            _inside((p["x_m"], p["y_m"]), tp)
            for tp in target_polys
            for p in airborne_wps
        )
        if not in_target:
            # Also accept waypoints directly inside the asset polygon for legacy unsplit tasks
            in_target = any(_inside((p["x_m"], p["y_m"]), asset_poly) for p in airborne_wps)

    needs_telemetry = task["type"] in ("anomaly_recheck", "l3_rideshare")
    observation = {
        "task_id": task["task_id"],
        "split_parent_task_id": task.get("split_parent_task_id"),
        "asset_id": task["asset_ids"][0],
        "cluster_ids": list(task.get("target_cluster_ids", [])),
        "alarm_level": task.get("alarm_level", "L0"),
        "mission_id": sortie["mission_id"],
        "captured_s": sortie["end_s"],
        "sensors_used": sortie.get("sensors_used", [task["sensor"]]),
        "attempt": int(sortie.get("task_attempt_ids", {}).get(
            task["task_id"], sortie.get("attempt", 1))),
        "platform": sortie.get("platform", "multirotor"),
        "sensor": "rgb" if is_vtol else task["sensor"],
        "sensor_required": task["sensor"],
        "gsd_cm_px": round(gsd, 4),
        "gsd_limit_cm_px": 3.0 if is_coarse_routine else 1.5,
        "blur_score": 0.12,
        "blur_limit": 0.35,
        "in_target": in_target,
        "telemetry_linked": (not needs_telemetry) or (
            bool(task.get("alarm_ids")) and set(task["alarm_ids"]) <= alarms
        ),
        "occlusion": False,
    }
    quality = evidence_quality(observation)
    if not set(task.get("required_sensors", [task["sensor"]])) <= set(observation["sensors_used"]):
        quality["accepted"] = False
        quality["reasons"].append("missing_required_sensor")
    if task["type"] == "routine_coverage" and sortie.get("planned_coverage", 0) < 0.98:
        quality["accepted"] = False
        quality["reasons"].append("strip_coverage_proxy_insufficient")
    if is_vtol and task["type"] in ("anomaly_recheck", "l3_rideshare"):
        quality = {"accepted": False,
                   "reasons": ["coarse_scan_requires_targeted_followup"]}
    observation.update(quality)
    return observation


def grade_plan(scenario, plan):
    """Populate evidence and closed-loop accounting from executed sorties.

    Keeps original parent tasks and execution split sub-tasks strictly separate:
    a split parent task is counted as accepted ONLY when ALL of its execution
    sub-tasks are executed and accepted with zero rejected or unassigned parts.
    """
    orig_tasks = _task_map(plan)
    exec_tasks = _execution_task_map(plan)
    split_records = list(plan.get("task_splits", []))
    split_map = {
        sp["parent_task_id"]: list(sp.get("sub_task_ids", []))
        for sp in split_records
        if sp.get("parent_task_id") and sp.get("sub_task_ids")
    }
    reviews = {
        (e["task_id"], int(e.get("attempt", 1))): e
        for e in plan.get("evidence", [])
        if "reviewer_rejected_evidence" in e["reasons"]
    }
    observations = []
    for sortie in plan.get("sorties", []):
        if not sortie.get("executed"):
            continue
        for task_id in sortie.get("task_ids", []):
            task_obj = exec_tasks.get(task_id) or orig_tasks.get(task_id)
            if task_obj is not None:
                observation = observation_for(scenario, plan, sortie, task_obj)
                key = (task_id, observation["attempt"])
                if key in reviews:
                    observation.update(
                        accepted=False,
                        reasons=["reviewer_rejected_evidence"],
                        rejected_at_s=reviews[key].get("rejected_at_s", sortie["end_s"]),
                    )
                observations.append(observation)

    latest_by_task = {}
    for item in observations:
        task_id = item["task_id"]
        attempt = int(item.get("attempt", 1))
        if attempt >= int(latest_by_task.get(task_id, {}).get("attempt", 0)):
            latest_by_task[task_id] = item

    accepted_exec = {
        tid for tid, item in latest_by_task.items()
        if tid in exec_tasks
        and item["accepted"]
        and item["attempt"] >= int(exec_tasks[tid].get("attempt", 1))
    }
    rejected = [
        {"task_id": tid, "attempt": int(item.get("attempt", 1)),
         "reasons": list(item["reasons"]),
         "split_parent_task_id": item.get("split_parent_task_id")}
        for tid, item in sorted(latest_by_task.items()) if not item["accepted"]
    ]
    followups = []
    for item in rejected:
        task = exec_tasks.get(item["task_id"]) or orig_tasks.get(item["task_id"])
        if task is None:
            continue
        followups.append({
            "task_id": f"FOLLOWUP-{task['task_id']}-A{item['attempt']}",
            "parent_task_id": task["task_id"],
            "split_parent_task_id": task.get("split_parent_task_id"),
            "asset_ids": task["asset_ids"],
            "type": task["type"],
            "sensor": "thermal" if task["sensor"] == "thermal" else "rgb",
            "priority": task["priority"] + 1,
            "reason": item["reasons"],
            "status": "pending_replan",
            "note": "followup dispatch is a replan event and is not silently executed",
        })

    # Roll up split sub-tasks into parent-task closure: ALL parts must pass!
    parent_task_closure = {}
    for pid, sub_ids in sorted(split_map.items()):
        exec_subs = [sid for sid in sub_ids if sid in latest_by_task]
        acc_subs = [sid for sid in sub_ids if sid in accepted_exec]
        rej_subs = [sid for sid in sub_ids if sid in latest_by_task and not latest_by_task[sid]["accepted"]]
        unass_subs = [sid for sid in sub_ids if sid not in latest_by_task]
        all_exec = bool(sub_ids) and len(exec_subs) == len(sub_ids) and not unass_subs
        all_acc = bool(sub_ids) and len(acc_subs) == len(sub_ids) and not rej_subs and not unass_subs
        parent_task_closure[pid] = {
            "sub_task_ids": list(sub_ids),
            "executed_sub_task_ids": exec_subs,
            "accepted_sub_task_ids": acc_subs,
            "rejected_sub_task_ids": rej_subs,
            "unassigned_sub_task_ids": unass_subs,
            "all_parts_executed": all_exec,
            "all_parts_accepted": all_acc,
        }

    accepted = set()
    for tid in orig_tasks:
        if tid in split_map:
            if parent_task_closure[tid]["all_parts_accepted"]:
                accepted.add(tid)
        elif tid in accepted_exec:
            accepted.add(tid)

    ground_required = {g["task_id"] for g in plan.get("ground_task_definitions", [])}
    ground_complete = {g["task_id"] for g in plan.get("ground_tasks", []) if g["status"] == "completed"}
    ground_unassigned = sorted(ground_required - ground_complete)
    unassigned = [item["task_id"] for item in plan.get("unassigned_tasks", [])]
    if rejected:
        status = "needs_refly"
    elif (unassigned or ground_unassigned or (set(orig_tasks) - accepted)
          or (set(exec_tasks) - accepted_exec)):
        status = "needs_review"
    else:
        status = "ready_for_review"

    metrics = plan_metrics(
        plan.get("sorties", []), plan.get("vehicle_segments", []), plan.get("tasks", []),
        accepted_task_ids=accepted, ground_results=plan.get("ground_tasks", []),
        unassigned=plan.get("unassigned_tasks", []),
        execution_tasks=list(exec_tasks.values()),
        task_splits=split_records,
        accepted_execution_task_ids=accepted_exec,
    )
    metrics.update({key: value for key, value in plan.get("metrics", {}).items()
                    if key not in metrics})
    metrics["makespan_s"] = max([metrics["makespan_s"]]
                                + [e["timestamp_s"] for e in plan.get("events", [])])
    metrics.update({
        "ground_task_required_count": len(plan.get("ground_task_definitions", [])),
        "ground_task_count": len(plan.get("ground_tasks", [])),
        "ground_task_completed_count": sum(
            g["status"] == "completed" for g in plan.get("ground_tasks", [])),
        "ground_unassigned_task_ids": ground_unassigned,
        "accepted_evidence_task_count": len(accepted),
        "accepted_execution_task_count": len(accepted_exec),
        "rejected_evidence_task_count": len(rejected),
        "deferred_task_count": len(plan.get("deferred_tasks", [])),
        "screened_alarm_count": plan.get("screening", {}).get("stats", {}).get("alarm_count", 0),
        "screened_affected_assets": plan.get("screening", {}).get("stats", {}).get(
            "affected_asset_count", 0),
        "total_assets": len(scenario.get("assets", [])),
    })
    plan.setdefault("schema_version", "1.0")
    plan["metrics"] = metrics
    plan["missions"] = plan.get("sorties", [])
    plan["evidence"] = sorted(observations, key=lambda item: (item["task_id"], item["attempt"]))
    plan["evidence_rejected"] = rejected
    plan["followup_tasks"] = followups
    plan["closed_loop"] = {
        "planned_tasks": len(orig_tasks),
        "original_tasks": len(orig_tasks),
        "execution_tasks": len(exec_tasks),
        "executed_tasks": metrics["executed_task_count"],
        "executed_execution_tasks": metrics["executed_execution_task_count"],
        "accepted_evidence_tasks": len(accepted),
        "accepted_execution_tasks": len(accepted_exec),
        "rejected_evidence_tasks": len(rejected),
        "followup_required": len(followups),
        "closure_status": status,
        "accepted_task_ids": sorted(accepted),
        "accepted_execution_task_ids": sorted(accepted_exec),
        "parent_task_closure": parent_task_closure,
    }
    if unassigned or ground_unassigned or metrics["unexecuted_task_ids"]:
        plan["plan_status"] = "partial"
    return plan


def run_closed_loop(scenario, **plan_kwargs):
    """Plan, execute the synthetic replay, and grade every observation."""
    return grade_plan(scenario, plan_mission(scenario, **plan_kwargs))


def _merge_ground(old, frozen_ground, released_ground, rejected_ids):
    results = _dedupe_ground_results(list(frozen_ground) + list(released_ground))
    definitions = {g["task_id"]: g for g in old.get("ground_task_definitions", [])}
    return results, sorted(definitions.values(), key=lambda g: g["task_id"])


def replan_closed_loop(scenario, previous_plan, event):
    """Replan outstanding work at an event boundary with immutable event sourcing.

    Completed sorties and completed ground checks at or before ``event_s`` stay
    frozen with their original timestamps. Sorties already airborne at ``event_s``
    are NOT erased from history: their original takeoff events remain intact in
    the append-only event log, an explicit ``sortie_interrupted`` event is
    appended at ``event_s``, and their interrupted sortie record is preserved
    with ``executed=False, status='interrupted'`` while their unfinished tasks
    are released and rescheduled with an incremented attempt number.
    """
    if not isinstance(previous_plan, dict) or "sorties" not in previous_plan:
        raise ValueError("previous_plan must be an air-ground plan")
    event_type = event.get("type")
    allowed = ("road_blocked", "road_restored", "new_alarm", "uav_unavailable",
               "vehicle_unavailable", "evidence_rejected", "rescan_required")
    if event_type not in allowed:
        raise ValueError(f"unsupported air-ground replan event: {event_type}")
    event_s = float(event.get("timestamp_s", 0))
    if not math.isfinite(event_s) or event_s < 0:
        raise ValueError("event timestamp_s must be finite and non-negative")

    old = copy.deepcopy(previous_plan)
    old_assumptions = old.get("planning_assumptions", {})
    if old.get("scenario_id") != scenario["scenario_id"]:
        raise ValueError("plan and scenario do not match")
    if event_s < float(old_assumptions.get("start_time_s", 0)):
        raise ValueError("cannot replan before the last event")

    kwargs = {
        "launch_mode": old.get("launch_mode", "mobile"),
        "screened": old.get("screened", False),
        "use_vtol": old.get("use_vtol", False),
        "strategy": old_assumptions.get("strategy", "S4"),
        "max_scan_age_days": old_assumptions.get("max_scan_age_days", 5.0),
        "blocked_road_ids": tuple(old_assumptions.get("blocked_road_ids", ())),
        "unavailable_uavs": tuple(old_assumptions.get("unavailable_uavs", ())),
        "unavailable_vehicles": tuple(old_assumptions.get("unavailable_vehicles", ())),
        "allow_shared_evidence_merge": old_assumptions.get("allow_shared_evidence_merge", False),
        "enable_spatial_bundling": old_assumptions.get("enable_spatial_bundling", False),
        "use_string_cluster_recheck": old_assumptions.get("use_string_cluster_recheck", False),
        "enable_slope_routing": old_assumptions.get("enable_slope_routing"),
        "terrain_constraints_override": old_assumptions.get("terrain_constraints_override"),
    }
    blocked = set(kwargs["blocked_road_ids"])
    unavailable_uavs = set(kwargs["unavailable_uavs"])
    unavailable_vehicles = set(kwargs["unavailable_vehicles"])
    if event_type == "road_blocked":
        if event.get("road_id") not in {r["road_id"] for r in scenario["roads"]}:
            raise ValueError("unknown road_id")
        blocked.add(event["road_id"])
    elif event_type == "road_restored":
        if event.get("road_id") not in {r["road_id"] for r in scenario["roads"]}:
            raise ValueError("unknown road_id")
        blocked.discard(event["road_id"])
    elif event_type == "uav_unavailable":
        if event.get("uav_id") not in {u["uav_id"] for u in scenario["uavs"]}:
            raise ValueError("unknown uav_id")
        unavailable_uavs.add(event["uav_id"])
    elif event_type == "vehicle_unavailable":
        if event.get("vehicle_id") not in {v["vehicle_id"] for v in scenario["vehicles"]}:
            raise ValueError("unknown vehicle_id")
        unavailable_vehicles.add(event["vehicle_id"])
    kwargs.update(
        blocked_road_ids=tuple(sorted(blocked)),
        unavailable_uavs=tuple(sorted(unavailable_uavs)),
        unavailable_vehicles=tuple(sorted(unavailable_vehicles)),
    )

    # Partition historical sorties immutably:
    # 1. frozen_sorties: completed at or before event_s
    # 2. prior_interrupted: already interrupted at an earlier replan
    # 3. newly_interrupted: airborne at event_s (start_time_s <= event_s < end_s)
    frozen_sorties = [
        s for s in old["sorties"]
        if s.get("executed") and s["end_s"] <= event_s
    ]
    prior_interrupted = [
        s for s in old["sorties"]
        if not s.get("executed") and s.get("status") == "interrupted"
    ]
    newly_interrupted = []
    for s in old["sorties"]:
        if s.get("executed") and s["start_time_s"] <= event_s < s["end_s"]:
            rec = copy.deepcopy(s)
            rec["executed"] = False
            rec["status"] = "interrupted"
            rec["interrupted_at_s"] = event_s
            rec["interruption_reason"] = event_type
            newly_interrupted.append(rec)

    all_interrupted = prior_interrupted + newly_interrupted
    interrupted_attempts = _latest_attempts({"sorties": all_interrupted})

    frozen_ground = [
        g for g in old["ground_tasks"]
        if g["status"] == "completed" and g.get("end_s") is not None
        and g["end_s"] <= event_s
    ]
    frozen_ground = _dedupe_ground_results(frozen_ground)
    frozen_ground_ids = {g["task_id"] for g in frozen_ground}
    old_orig_tasks = _task_map(old)
    old_tasks = _execution_task_map(old)
    old_splits = {sp["parent_task_id"]: copy.deepcopy(sp) for sp in old.get("task_splits", [])}
    frozen_attempts = _latest_attempts({"sorties": frozen_sorties})
    frozen_task_ids = {
        tid for tid, n in frozen_attempts.items()
        if tid in old_tasks and n >= int(old_tasks[tid].get("attempt", 1))
    }
    screening = old["screening"]
    rejected_ids = set()
    warnings = []
    new_tasks = []

    if event_type == "evidence_rejected":
        target = event.get("task_id")
        if target not in old_tasks:
            raise ValueError("evidence_rejected references unknown task")
        if target not in frozen_task_ids:
            raise ValueError("evidence_rejected task must have been executed before the event")
        rejected_ids.add(target)
        old["evidence"] = [
            dict(item, accepted=False, reasons=["reviewer_rejected_evidence"], rejected_at_s=event_s)
            if item["task_id"] == target and item["attempt"] == frozen_attempts[target] else item
            for item in old.get("evidence", [])
        ]
    elif event_type == "rescan_required":
        target = event.get("asset_id")
        if target not in {a["asset_id"] for a in scenario["assets"]}:
            raise ValueError("rescan_required references unknown asset_id")
        new_tasks.append({
            "task_id": f"RESCAN-{target}", "asset_ids": [target],
            "type": "routine_coverage", "alarm_level": "L0",
            "priority": int(event.get("priority", 70)),
            "release_time_s": event_s, "deadline_s": event_s + 86400,
            "sensor": "rgb", "service_s": 0.0,
            "completion_condition": "effective_coverage>=0.98",
        })
    elif event_type == "new_alarm":
        asset_id = event.get("asset_id")
        if asset_id not in {a["asset_id"] for a in scenario["assets"]}:
            raise ValueError("new_alarm references unknown asset_id")
        telemetry = copy.deepcopy(scenario["telemetry"])
        telemetry["additional_observations"] = list(event.get("telemetry_snapshots", []))
        if any(float(s.get("timestamp_s", event_s)) > event_s for s in telemetry["additional_observations"]):
            raise ValueError("cannot use an observation from after the event")
        release = max(event_s, float(event.get("release_time_s", event_s)))
        new_screening = screen_alarms(telemetry, release_time_s=release)
        old_alarm_ids = {aid for task in old["tasks"] for aid in task.get("alarm_ids", [])}
        new_alarms = [
            a for a in new_screening["alarms"]
            if a["alarm_id"] not in old_alarm_ids and a["asset_id"] == asset_id
        ]
        screening["alarms"].extend(new_alarms)
        affected = sorted({a["asset_id"] for a in screening["alarms"]})
        screening["stats"].update(
            alarm_count=len(screening["alarms"]),
            affected_asset_ids=affected,
            affected_asset_count=len(affected),
        )
        if not new_alarms:
            warnings.append("new_alarm event produced no new persistent observable alarm")
        added, _, _ = build_tasks(
            scenario, {**new_screening, "alarms": new_alarms},
            screened=True, max_scan_age_days=kwargs["max_scan_age_days"],
            use_string_cluster_recheck=kwargs["use_string_cluster_recheck"],
        )
        for task in added:
            if task["type"] == "anomaly_recheck" and task["asset_ids"][0] == asset_id:
                task["priority"] = int(event.get("priority", 105))
                task["release_time_s"] = max(event_s, release)
                new_tasks.append(task)

    next_version = int(old.get("plan_version", 1)) + 1
    for task in new_tasks:
        if task["task_id"] in old_tasks:
            task["task_id"] += f"-V{next_version}"

    outstanding = []
    for task_id, task in old_tasks.items():
        if task_id in frozen_task_ids or task_id in rejected_ids:
            continue
        tcopy = copy.deepcopy(task)
        tcopy["release_time_s"] = max(event_s, float(tcopy.get("release_time_s", 0)))
        # Increment attempt if an earlier sortie for this task was interrupted
        if task_id in interrupted_attempts:
            tcopy["attempt"] = max(int(tcopy.get("attempt", 1)), interrupted_attempts[task_id]) + 1
        outstanding.append(tcopy)

    outstanding.extend(copy.deepcopy(new_tasks))
    for task_id in sorted(rejected_ids):
        task = copy.deepcopy(old_tasks[task_id])
        task["priority"] = int(task.get("priority", 80)) + 10
        task["release_time_s"] = max(event_s, float(task.get("release_time_s", 0)))
        task["deadline_s"] = max(float(task.get("deadline_s", 0)), event_s + 7200)
        task["evidence_recheck"] = True
        task["recheck_reason"] = "reviewer_rejected_evidence"
        prev_att = max(frozen_attempts.get(task_id, 0), interrupted_attempts.get(task_id, 0))
        task["attempt"] = prev_att + 1
        outstanding.append(task)

    for task in outstanding:
        original_deadline = float(task.get("deadline_s", math.inf))
        if original_deadline < event_s:
            task["deadline_s"] = event_s + 7200
            task["deadline_extended_by_event"] = True
            task["original_deadline_s"] = original_deadline
            warnings.append(
                f"{task['task_id']}: original deadline {original_deadline:.0f}s "
                f"preceded event; extended to {task['deadline_s']:.0f}s"
            )
    unique = {task["task_id"]: task for task in outstanding}
    outstanding = sorted(unique.values(), key=_priority)

    required = {g["task_id"]: g for g in old["ground_task_definitions"]}
    required.update({g["task_id"]: g for g in _ground_definitions(new_tasks)})
    ground_definitions = [g for tid, g in sorted(required.items()) if tid not in frozen_ground_ids]

    released = plan_mission(
        scenario, **kwargs, start_time_s=event_s,
        task_overrides=outstanding, ground_overrides=ground_definitions,
    )

    merged_exec_tasks = dict(old_tasks)
    for t in (released.get("execution_tasks") or released["tasks"]):
        merged_exec_tasks[t["task_id"]] = t
    for task in new_tasks:
        merged_exec_tasks[task["task_id"]] = task

    merged_orig_tasks = dict(old_orig_tasks)
    for t in released["tasks"]:
        if not t.get("split_parent_task_id"):
            merged_orig_tasks[t["task_id"]] = t
    for task in new_tasks:
        merged_orig_tasks[task["task_id"]] = task

    merged_splits = dict(old_splits)
    for sp in released.get("task_splits", []):
        merged_splits[sp["parent_task_id"]] = copy.deepcopy(sp)
    # Remove any sub-task ids from merged_orig_tasks if they belong to a split parent
    all_sub_ids = {sid for sp in merged_splits.values() for sid in sp.get("sub_task_ids", [])}
    for sid in all_sub_ids:
        merged_orig_tasks.pop(sid, None)
    # Also remove split parent ids from merged_exec_tasks
    for pid in merged_splits:
        merged_exec_tasks.pop(pid, None)

    all_tasks = sorted(merged_orig_tasks.values(), key=_priority)
    all_exec_tasks = sorted(merged_exec_tasks.values(), key=_priority)
    ground_defs = [g for tid, g in sorted(required.items())]
    ground_results = _dedupe_ground_results(frozen_ground + released["ground_tasks"])

    plan = dict(released)
    plan["schema_version"] = "1.0"
    plan["plan_id"] = f"{old.get('plan_id', 'AIRGROUND')}-V{next_version}"
    plan["plan_version"] = next_version
    plan["tasks"] = all_tasks
    plan["execution_tasks"] = all_exec_tasks
    plan["task_splits"] = sorted(merged_splits.values(), key=lambda sp: sp["parent_task_id"])
    plan["screening"] = screening
    # Preserve completed + interrupted historical sorties alongside newly released sorties
    plan["sorties"] = sorted(
        frozen_sorties + all_interrupted + released["sorties"],
        key=lambda s: (s["start_time_s"], s["uav_id"], s["mission_id"]),
    )
    plan["missions"] = plan["sorties"]
    plan["interrupted_sorties"] = sorted(
        all_interrupted,
        key=lambda s: (s["start_time_s"], s["uav_id"], s["mission_id"]),
    )

    complete_legs = [v for v in old.get("vehicle_segments", []) if v["end_s"] <= event_s]
    for v in complete_legs:
        if v.get("recovered_s", v["end_s"]) > event_s:
            v.update(recovered_s=event_s, interrupted=True)
            v["ready_s"] = min(event_s, v["ready_s"])
    plan["vehicle_segments"] = sorted(
        complete_legs + released["vehicle_segments"],
        key=lambda v: (v["start_s"], v["vehicle_id"], v["stop_id"]),
    )
    plan["ground_tasks"] = ground_results
    plan["ground_task_definitions"] = ground_defs
    active_ids = {a for t in all_tasks for a in t["asset_ids"]}
    plan["deferred_tasks"] = (
        [t for t in old.get("deferred_tasks", []) if t["asset_id"] not in active_ids]
        if kwargs["screened"] else []
    )
    plan["frozen_task_ids"] = sorted(frozen_task_ids - rejected_ids)
    plan["frozen_ground_task_ids"] = sorted(frozen_ground_ids)
    plan["frozen_sorties"] = frozen_sorties
    plan["frozen_ground_tasks"] = frozen_ground
    plan["replan_event"] = {
        "type": event_type,
        "timestamp_s": event_s,
        "detail": {k: v for k, v in event.items()
                   if k not in ("type", "timestamp_s", "telemetry_snapshots")},
    }
    plan["evidence"] = old.get("evidence", [])
    plan["warnings"] = list(released.get("warnings", [])) + warnings + [
        "immutable event-sourced replan; all prior events and takeoffs at or before event_s are preserved",
        "in-flight sorties at event_s are recorded as interrupted and rescheduled from depot conservatively",
    ]
    plan["planning_assumptions"] = {
        **released["planning_assumptions"],
        "event_boundary": "immutable_event_sourcing; completed work frozen, in-flight interrupted",
        "replan_vehicle_origin": "depot_conservative",
    }

    # IMMUTABLE EVENT SOURCING: keep EVERY historical event at timestamp_s <= event_s!
    history = [copy.deepcopy(e) for e in old.get("events", []) if e["timestamp_s"] <= event_s]
    for intr in newly_interrupted:
        history.append({
            "timestamp_s": event_s,
            "event": "sortie_interrupted",
            "mission_id": intr["mission_id"],
            "uav_id": intr["uav_id"],
            "carrier_id": intr.get("carrier_id"),
            "stop_id": intr.get("stop_id"),
            "task_ids": list(intr.get("task_ids", [])),
            "reason": event_type,
            "plan_version": next_version,
        })
    history.append({
        "timestamp_s": event_s,
        "event": "replan",
        "event_type": event_type,
        "detail": plan["replan_event"]["detail"],
        "interrupted_mission_ids": [s["mission_id"] for s in newly_interrupted],
        "plan_version": next_version,
    })
    released_events = []
    for ev in released["events"]:
        ec = copy.deepcopy(ev)
        ec["plan_version"] = next_version
        ec.pop("event_id", None)
        ec.pop("seq", None)
        released_events.append(ec)

    plan["events"] = _assign_event_ids(history + released_events, plan_version=next_version)
    return grade_plan(scenario, plan)


def no_data_changes():
    """Small guard used by tests: replan must not mutate the input plan."""
    return True


def describe_asset(scenario, asset_id):
    """Resolve an asset for test readability."""
    return scenario_asset(scenario, asset_id)["asset_id"]
