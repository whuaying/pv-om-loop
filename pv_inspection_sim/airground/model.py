"""Shared geometry, evidence gate, time-weighted routing and metric helpers.

All outputs are task-level simulation evidence. Planned, executed and accepted
states are kept separate so a flown route is not treated as usable evidence.
"""
from __future__ import annotations

import heapq
import math


def distance(a, b):
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def polyline_length(points):
    return sum(distance(a, b) for a, b in zip(points, points[1:]))


def shortest_route(graph, start, goal):
    """Dijkstra over an explicit road graph mapping node -> [(node, metres[, speed])]."""
    queue = [(0.0, start, [start])]
    seen = {}
    while queue:
        cost, node, path = heapq.heappop(queue)
        if node == goal:
            return cost, path
        if node in seen and seen[node] <= cost:
            continue
        seen[node] = cost
        for edge in graph.get(node, []):
            nxt, length = edge[0], float(edge[1])
            if nxt in seen:
                continue
            heapq.heappush(queue, (cost + length, nxt, path + [nxt]))
    return None


def shortest_time_route(graph, start, goal, default_speed_mps=6.0):
    """Travel-time (or slope-weighted cost) Dijkstra over an explicit road graph.

    Each edge in ``graph[node]`` is one of:
      - ``(nxt, length_m)``
      - ``(nxt, length_m, edge_speed_mps, road_class)``
      - ``(nxt, length_m, edge_speed_mps, road_class, routing_cost_s, slope_deg)``

    Minimizes ``routing_cost_s`` (defaults to ``length_m / speed``) while tracking
    exact physical ``travel_s`` and ``distance_m``.
    Returns ``(travel_s, distance_m, path, road_classes)`` or ``None``.
    """
    res = shortest_terrain_route(graph, start, goal, default_speed_mps=default_speed_mps)
    if res is None:
        return None
    return res["travel_s"], res["distance_m"], res["node_ids"], res["road_classes"]


def _weighted_p95(samples):
    """Compute length-weighted 95th percentile from list of (grade_deg, length_m)."""
    if not samples:
        return 0.0
    ordered = sorted(samples, key=lambda x: x[0])
    total = sum(w for _, w in ordered)
    if total <= 1e-9:
        return float(ordered[-1][0])
    cutoff = 0.95 * total
    acc = 0.0
    for val, w in ordered:
        acc += w
        if acc >= cutoff - 1e-9:
            return float(val)
    return float(ordered[-1][0])


def shortest_terrain_route(graph, start, goal, default_speed_mps=6.0):
    """Slope-aware Dijkstra keeping physical travel_s strictly separate from slope_penalty_s.

    Supports legacy tuples ``(nxt, length)``, ``(nxt, length, speed, cls)``,
    ``(nxt, length, speed, cls, rcost, slope)`` AND structured terrain-meta tuples
    ``(nxt, length, speed, cls, meta_dict)``.
    """
    cap_speed = max(0.5, float(default_speed_mps))
    queue = [(0.0, 0.0, 0.0, 0.0, start, [start], [], [], 0.0, 0.0, 0.0, 0.0, 0.0)]
    seen = {}
    while queue:
        (rcost, travel_s, penalty_s, dist_m, node, path, classes,
         samples, mean_num, peak_sl, gt3_m, gt5_m, ex3_dm) = heapq.heappop(queue)
        if node == goal:
            mean_sl = (mean_num / dist_m) if dist_m > 1e-6 else 0.0
            p95_sl = _weighted_p95(samples) if samples else peak_sl
            return {
                "routing_cost_s": round(rcost, 6),
                "slope_penalty_s": round(max(0.0, penalty_s), 6),
                "travel_s": round(travel_s, 6),
                "distance_m": dist_m,
                "node_ids": path,
                "road_classes": classes,
                "mean_slope_deg": round(mean_sl, 3),
                "p95_slope_deg": round(p95_sl, 3),
                "peak_slope_deg": round(peak_sl, 3),
                "max_slope_deg": round(peak_sl, 3),
                "steep_gt3_m": round(gt3_m, 2),
                "steep_gt5_m": round(gt5_m, 2),
                "excess_gt3_deg_m": round(ex3_dm, 2),
            }
        if node in seen and seen[node] <= rcost + 1e-9:
            continue
        seen[node] = rcost
        for edge in graph.get(node, []):
            nxt = edge[0]
            length = float(edge[1])
            edge_speed = float(edge[2]) if len(edge) >= 3 and edge[2] else cap_speed
            rclass = edge[3] if len(edge) >= 4 else "standard"
            speed = min(cap_speed, max(0.5, edge_speed))
            if len(edge) >= 5 and isinstance(edge[4], dict):
                meta = edge[4]
                derate_f = float(meta.get("derate_time_factor", 1.0))
                dt = (length * derate_f) / speed
                e_pen = float(meta.get("slope_penalty_s", 0.0))
                edge_rcost = dt + e_pen
                e_mean = float(meta.get("mean_slope_deg", 0.0))
                e_peak = float(meta.get("peak_slope_deg", e_mean))
                e_gt3 = float(meta.get("steep_gt3_m", 0.0))
                e_gt5 = float(meta.get("steep_gt5_m", 0.0))
                e_ex3 = float(meta.get("excess_gt3_deg_m", 0.0))
                e_samples = meta.get("grade_samples") or ((e_mean, length),)
            else:
                dt = length / speed
                edge_rcost = float(edge[4]) if len(edge) >= 5 and edge[4] is not None else dt
                e_pen = max(0.0, edge_rcost - dt)
                e_mean = float(edge[5]) if len(edge) >= 6 and edge[5] is not None else 0.0
                e_peak = e_mean
                e_gt3 = length if e_mean > 3.0 else 0.0
                e_gt5 = length if e_mean > 5.0 else 0.0
                e_ex3 = max(0.0, e_mean - 3.0) * length
                e_samples = ((e_mean, length),)
            nxt_rcost = rcost + edge_rcost
            if nxt in seen and seen[nxt] <= nxt_rcost + 1e-9:
                continue
            heapq.heappush(
                queue,
                (
                    nxt_rcost,
                    travel_s + dt,
                    penalty_s + e_pen,
                    dist_m + length,
                    nxt,
                    path + [nxt],
                    classes + [rclass],
                    samples + list(e_samples),
                    mean_num + e_mean * length,
                    max(peak_sl, e_peak),
                    gt3_m + e_gt3,
                    gt5_m + e_gt5,
                    ex3_dm + e_ex3,
                ),
            )
    return None


def evidence_quality(observation):
    """Proxy evidence gate, not an AI detector.

    A pass means the simulated capture is usable evidence. It does not mean a
    defect was detected or confirmed.
    """
    reasons = []
    if not observation.get("in_target", False):
        reasons.append("out_of_target")
    if float(observation.get("gsd_cm_px", 1e9)) > float(observation.get("gsd_limit_cm_px", 1.5)):
        reasons.append("gsd_insufficient")
    if float(observation.get("blur_score", 0.0)) > float(observation.get("blur_limit", 0.35)):
        reasons.append("blurred")
    if not observation.get("telemetry_linked", False):
        reasons.append("telemetry_not_linked")
    if observation.get("sensor_required") and observation.get("sensor") != observation["sensor_required"]:
        reasons.append("sensor_mismatch")
    if observation.get("occlusion", False):
        reasons.append("occlusion")
    return {"accepted": not reasons, "reasons": reasons}


def plan_metrics(sorties, vehicle_segments, tasks, *, accepted_task_ids=(),
                 ground_results=(), unassigned=(), execution_tasks=None,
                 task_splits=(), accepted_execution_task_ids=None):
    accepted = set(accepted_task_ids)
    executed_sorties = [s for s in sorties if s.get("executed", True)]
    exec_tasks = list(execution_tasks) if execution_tasks is not None else list(tasks)
    split_map = {
        sp["parent_task_id"]: list(sp.get("sub_task_ids", []))
        for sp in (task_splits or [])
        if sp.get("parent_task_id") and sp.get("sub_task_ids")
    }
    exec_assigned = {tid for sortie in executed_sorties for tid in sortie.get("task_ids", [])}
    exec_completed = set(exec_assigned)
    orig_ids = {t["task_id"] for t in tasks}
    assigned = set()
    completed = set()
    for tid in orig_ids:
        if tid in split_map:
            sub_ids = split_map[tid]
            if sub_ids and all(sid in exec_assigned for sid in sub_ids):
                assigned.add(tid)
            if sub_ids and all(sid in exec_completed for sid in sub_ids):
                completed.add(tid)
        else:
            if tid in exec_assigned:
                assigned.add(tid)
            if tid in exec_completed:
                completed.add(tid)
    accepted_exec = (
        set(accepted_execution_task_ids)
        if accepted_execution_task_ids is not None
        else set(accepted)
    )
    ground_end = [float(g["end_s"]) for g in ground_results if g.get("end_s") is not None]

    # Unified flight time accounting: includes ALL hover service_s
    total_flight_s = 0.0
    total_hover_s = 0.0
    total_turnaround_wait_s = 0.0
    total_battery_swaps = 0
    for s in executed_sorties:
        airborne_s = s.get("flight_time_s")
        if airborne_s is None:
            airborne_s = max(0.0, float(s.get("end_s", 0.0)) - float(s.get("start_time_s", 0.0)))
        total_flight_s += float(airborne_s)
        total_hover_s += float(s.get("service_s", 0.0))
        total_turnaround_wait_s += float(s.get("turnaround_wait_s", 0.0))
        if s.get("battery_swap_applied"):
            total_battery_swaps += 1

    # Unified vehicle time accounting: separate drive, deploy+recover, and wait
    drive_time_s = 0.0
    deploy_recover_time_s = 0.0
    wait_time_s = 0.0
    for v in vehicle_segments:
        travel = float(v.get("travel_s", 0.0))
        drive_time_s += travel
        end_s = float(v.get("end_s", 0.0))
        ready_s = float(v.get("ready_s", end_s))
        recovered_s = float(v.get("recovered_s", ready_s))
        deploy_s = max(0.0, float(v.get("deploy_s", ready_s - end_s)))
        recover_s = max(0.0, float(v.get("recover_s", 0.0)))
        # If recover_s wasn't explicitly stored on legacy segments, infer from stationary span when mobile
        if "recover_s" not in v and v.get("phase") == "mobile_nest" and recovered_s > ready_s:
            recover_s = min(90.0, recovered_s - ready_s)
        dr_s = min(max(0.0, recovered_s - end_s), deploy_s + recover_s)
        w_s = max(0.0, (recovered_s - end_s) - dr_s)
        deploy_recover_time_s += dr_s
        wait_time_s += w_s

    multi_task_sorties = sum(1 for s in executed_sorties if len(s.get("task_ids", [])) > 1)

    return {
        "flight_sorties": len(executed_sorties),
        "interrupted_sorties": sum(1 for s in sorties if not s.get("executed", True)),
        "multi_task_sorties": multi_task_sorties,
        "flight_distance_m": round(sum(s.get("flight_distance_m", 0.0) for s in executed_sorties), 3),
        "inspection_distance_m": round(sum(s.get("inspection_distance_m", 0.0) for s in executed_sorties), 3),
        "flight_time_s": round(total_flight_s, 3),
        "hover_service_s": round(total_hover_s, 3),
        "airborne_transit_inspect_s": round(max(0.0, total_flight_s - total_hover_s), 3),
        "battery_turnaround_wait_s": round(total_turnaround_wait_s, 3),
        "battery_swaps": total_battery_swaps,
        "energy_wh": round(sum(s.get("estimated_energy_wh", 0.0) for s in executed_sorties), 3),
        "vehicle_distance_m": round(sum(v.get("distance_m", 0.0) for v in vehicle_segments), 3),
        "vehicle_time_s": round(drive_time_s, 3),
        "drive_time_s": round(drive_time_s, 3),
        "deploy_recover_time_s": round(deploy_recover_time_s, 3),
        "wait_time_s": round(wait_time_s, 3),
        "vehicle_total_time_s": round(drive_time_s + deploy_recover_time_s + wait_time_s, 3),
        "vehicle_stops": len({v["stop_id"] for v in vehicle_segments}),
        "planned_task_count": len(tasks),
        "original_task_count": len(tasks),
        "execution_task_count": len(exec_tasks),
        "split_parent_task_count": len(split_map),
        "split_subtask_count": sum(len(v) for v in split_map.values()),
        "assigned_task_count": len(assigned),
        "executed_task_count": len(completed),
        "executed_execution_task_count": len(exec_completed),
        "accepted_task_count": len(accepted),
        "accepted_execution_task_count": len(accepted_exec),
        "unassigned_task_ids": sorted(orig_ids - assigned),
        "unexecuted_task_ids": sorted(orig_ids - completed),
        "unassigned_reasons": {item["task_id"]: item["reason"] for item in unassigned},
        "evidence_rejected_task_ids": sorted(completed - accepted),
        "coverage_proxy": round(len(completed) / max(1, len(tasks)), 5),
        "evidence_acceptance_rate": round(len(accepted) / max(1, len(completed)), 5),
        "makespan_s": round(max([s.get("end_s", 0.0) for s in executed_sorties]
                                 + [v.get("recovered_s", v.get("end_s", 0.0)) for v in vehicle_segments]
                                 + ground_end + [0.0]), 3),
    }
