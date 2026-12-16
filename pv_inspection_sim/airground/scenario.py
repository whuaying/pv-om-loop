"""Deterministic synthetic air-ground site: roads, mobile nest, aircraft, telemetry.

Everything here is synthetic. Roads, stops, aircraft parameters, telemetry and
faults are simulation inputs. Fault truth is stored separately and is read only
by the evaluation code, never by the scheduler or the screening rule.
"""
from __future__ import annotations

import copy
import math
import random

from pv_inspection_sim.core import generate_scenario

from .model import distance


DEFAULTS = {
    "seed": 42,
    "terrain_type": "dunes",
    "width_m": 1600,
    "height_m": 1200,
    "resolution_m": 25,
    "array_rows": 3,
    "array_cols": 4,
    "capacity_mw": 100,
    "vehicle_count": 2,
    "multirotor_per_vehicle": 2,
    "vtol_count": 1,
    "fixed_multirotor_count": 4,
    "fixed_base_x_m": 800.0,
    "snapshot_count": 3,
    "snapshot_interval_s": 900,
    "image_width_px": 4000,
}

# Simulated aircraft parameters. These are model assumptions, not vendor data.
MULTIROTOR = {
    "platform": "multirotor",
    "sensors": ["rgb", "thermal"],
    "cruise_speed_mps": 10.0,
    "max_climb_mps": 4.0,
    "max_descent_mps": 4.0,
    "battery_wh": 900.0,
    "reserve_wh": 180.0,
    "cruise_power_w": 240.0,
    "hover_power_w": 260.0,
    "climb_wh_per_m": 1.5,
    "takeoff_land_wh": 15.0,
    "max_wind_mps": 12.0,
    "inspection_altitude_m": 25.0,
    "camera_fov_deg": 70.0,
    "side_overlap": 0.25,
}
VTOL = {
    **MULTIROTOR,
    "platform": "vtol",
    "cruise_speed_mps": 22.0,
    "battery_wh": 1800.0,
    "reserve_wh": 360.0,
    "cruise_power_w": 320.0,
    "hover_power_w": 420.0,
    "inspection_altitude_m": 60.0,
}

ARRAY_W_M = 150.0
ARRAY_H_M = 100.0
STRING_COUNT = 12
MPPT_SIZE = 4
NOMINAL_ISC_A = 9.0  # per-string design reference at 1000 W/m2, simulated
TRUTH_FAULTS = {3: "open_circuit", 4: "connector_loss", 8: "hotspot_risk"}


def _nearest_node(points, p):
    for key, value in points.items():
        if math.hypot(value[0] - p[0], value[1] - p[1]) < 0.5:
            return key
    return None


def _road_graph(roads):
    """Metric graph from polylines. Junctions are shared by coordinates."""
    graph, points = {}, {}

    def node(p):
        key = f"N{len(points):03d}"
        points[key] = [round(float(p[0]), 3), round(float(p[1]), 3)]
        return key

    for road in roads:
        ids = []
        for p in road["polyline_xy_m"]:
            ids.append(_nearest_node(points, p) or node(p))
        road["graph_nodes"] = ids
        for a, b in zip(ids, ids[1:]):
            if a == b:
                continue
            length = distance(points[a], points[b])
            graph.setdefault(a, []).append((b, length))
            graph.setdefault(b, []).append((a, length))
    return graph, points


def project_to_graph(graph, points, point, road_edges=None):
    """Project a point onto the nearest road edge and split that edge there."""
    best = None
    for a, edges in graph.items():
        for b, _ in edges:
            if a >= b:
                continue
            pa, pb = points[a], points[b]
            dx, dy = pb[0] - pa[0], pb[1] - pa[1]
            seg2 = dx * dx + dy * dy
            t = 0.0 if seg2 <= 1e-9 else max(0.0, min(1.0, ((point[0] - pa[0]) * dx + (point[1] - pa[1]) * dy) / seg2))
            proj = [pa[0] + t * dx, pa[1] + t * dy]
            d = math.hypot(proj[0] - point[0], proj[1] - point[1])
            if best is None or d < best[0]:
                best = (d, a, b, proj)
    if best is None:
        raise ValueError("road graph is empty")
    _, a, b, proj = best
    existing = _nearest_node(points, proj)
    if existing is not None:
        return existing, points[existing]
    new_id = f"N{len(points):03d}"
    points[new_id] = [round(proj[0], 3), round(proj[1], 3)]
    d1 = distance(points[a], proj)
    d2 = distance(points[b], proj)
    road_id = None
    if road_edges is not None:
        road_id = next((rid for rid, pairs in road_edges.items()
                        if any(a in pair and b in pair for pair in pairs)), None)
    graph[a] = [(n, l) for n, l in graph[a] if n != b] + [(new_id, d1)]
    graph[b] = [(n, l) for n, l in graph[b] if n != a] + [(new_id, d2)]
    graph[new_id] = [(a, d1), (b, d2)]
    if road_edges is not None and road_id is not None:
        road_edges[road_id] = [pair for pair in road_edges[road_id]
                               if not (a in pair and b in pair)]
        road_edges[road_id].extend([[a, new_id], [new_id, b]])
    return new_id, points[new_id]


def _telemetry(assets, seed, snapshot_count, interval_s):
    """Observable telemetry series plus hidden truth kept apart from it.

    The reference current is a design value from irradiance, not the healthy
    value of each string, so a faulty string cannot leak its own reference.
    """
    rng = random.Random(seed + 9001)
    fault_assets = [a["asset_id"] for a in assets]
    chosen = sorted(rng.sample(fault_assets, min(3, len(fault_assets))))
    truth = []
    series = []
    for k in range(int(snapshot_count)):
        observed = {}
        for asset in assets:
            aid = asset["asset_id"]
            irradiance = 830.0 + rng.uniform(-25, 25)
            reference = NOMINAL_ISC_A * irradiance / 1000.0
            mppt_v = 980.0 + rng.uniform(-12, 12)
            strings = {}
            for index, sid in enumerate(asset["strings"]):
                current = reference * (1.0 + rng.uniform(-0.04, 0.04))
                voltage = mppt_v + rng.uniform(-8, 8)
                fault = TRUTH_FAULTS.get(index) if aid in chosen else None
                if fault == "open_circuit":
                    current = 0.0
                elif fault == "connector_loss":
                    current *= 0.38
                elif fault == "hotspot_risk":
                    voltage -= 0.15 * mppt_v
                strings[sid] = {
                    "current_a": round(current, 3),
                    "voltage_v": round(voltage, 3),
                    "reference_current_a": round(reference, 3),
                    "irradiance_w_m2": round(irradiance, 3),
                    "mppt_id": f"{aid}-MPPT{index // MPPT_SIZE + 1:02d}",
                    "timestamp_s": (k - snapshot_count + 1) * interval_s,
                }
                if k == 0 and fault:
                    truth.append({"fault_id": f"FAULT-{sid}", "asset_id": aid, "string_id": sid,
                                  "type": fault, "truth_only": True})
            observed[aid] = {"mppt_voltage_v": round(mppt_v, 3), "strings": strings}
        series.append({"timestamp_s": (k - snapshot_count + 1) * interval_s, "observed": observed})
    return {
        "data_source": "synthetic_observable_telemetry",
        "series": series,
        "truth_only": {"data_source": "synthetic_truth_for_evaluation_only", "faults": truth},
    }


def build_scenario(config=None):
    """Build the synthetic air-ground site used by every experiment."""
    c = dict(DEFAULTS)
    c.update(config or {})
    seed = int(c["seed"])
    base = generate_scenario({
        "seed": seed,
        "terrain_type": c["terrain_type"],
        "width_m": c["width_m"],
        "height_m": c["height_m"],
        "resolution_m": c["resolution_m"],
        "array_rows": 1,
        "array_cols": 1,
        "asset_width_m": 10,
        "asset_height_m": 10,
        "capacity_mw": c["capacity_mw"],
        "uav_count": 0,
        "base_count": 1,
        "fault_count": 0,
        "obstacles": False,
        "inspection_altitude_m": MULTIROTOR["inspection_altitude_m"],
        "minimum_ground_clearance_m": 12,
        "scenario_id": f"AIRGROUND-{seed:03d}",
    })
    width, height = float(c["width_m"]), float(c["height_m"])
    rows, cols = int(c["array_rows"]), int(c["array_cols"])
    margin_x = 180.0
    gap_x = (width - 2 * margin_x - cols * ARRAY_W_M) / max(1, cols - 1)
    row_ys = [180.0 + 360.0 * r for r in range(rows)]
    assets = []
    for r in range(rows):
        for col in range(cols):
            x = margin_x + col * (ARRAY_W_M + gap_x)
            y = row_ys[r]
            aid = f"A{r * cols + col + 1:02d}"
            ring = [[x, y], [x + ARRAY_W_M, y], [x + ARRAY_W_M, y + ARRAY_H_M], [x, y + ARRAY_H_M], [x, y]]
            assets.append({
                "asset_id": aid,
                "polygon_xy_m": ring,
                "center_xy_m": [x + ARRAY_W_M / 2, y + ARRAY_H_M / 2],
                "capacity_kw": round(float(c["capacity_mw"]) * 1000 / (rows * cols), 3),
                "strings": [f"{aid}-S{s:02d}" for s in range(1, STRING_COUNT + 1)],
                "combiner_xy_m": [x + ARRAY_W_M - 8, y + 8],
                # Simulated days since the last full scan. Used by the periodic rule.
                "last_scan_age_days": round(random.Random(seed * 1000 + len(assets)).uniform(0, 10), 2),
            })
    base["assets"] = assets
    base["data_source"] = "synthetic_air_ground"
    road_ys = sorted({60.0, height - 120.0} | {y - 120.0 for y in row_ys})
    roads = []
    for i, y in enumerate(road_ys):
        roads.append({"road_id": f"RD-H{i + 1}", "type": "hard_surface",
                      "polyline_xy_m": [[40.0, y], [width - 40.0, y]], "blocked": False})
    for i, x in enumerate((80.0, width - 80.0)):
        roads.append({"road_id": f"RD-V{i + 1}", "type": "hard_surface",
                      "polyline_xy_m": [[x, road_ys[0]], [x, road_ys[-1]]], "blocked": False})
    # Split every axis-aligned crossing into a shared vertex so the road graph
    # is actually connected. Without this, horizontal and vertical roads are
    # disconnected polylines even though they visually cross.
    horizontal_ys = [r["polyline_xy_m"][0][1] for r in roads if r["road_id"].startswith("RD-H")]
    vertical_xs = [r["polyline_xy_m"][0][0] for r in roads if r["road_id"].startswith("RD-V")]
    for road in roads:
        if road["road_id"].startswith("RD-H"):
            y = road["polyline_xy_m"][0][1]
            xs = sorted({40.0, width - 40.0} | {x for x in vertical_xs})
            road["polyline_xy_m"] = [[x, y] for x in xs]
        else:
            x = road["polyline_xy_m"][0][0]
            ys = sorted({road["polyline_xy_m"][0][1], road["polyline_xy_m"][-1][1]} | set(horizontal_ys))
            road["polyline_xy_m"] = [[x, y] for y in ys]
    graph, points = _road_graph(roads)
    stops = []
    road_edges = {r["road_id"]: [list(pair) for pair in zip(r["graph_nodes"], r["graph_nodes"][1:])]
                  for r in roads}
    for asset in assets:
        cx, cy = asset["center_xy_m"]
        # The road south of each array row serves as its parking edge.
        road_y = min(road_ys, key=lambda y: abs(y - (cy - ARRAY_H_M / 2)))
        node, position = project_to_graph(graph, points, [cx, road_y], road_edges)
        stops.append({
            "stop_id": f"STOP-{asset['asset_id']}",
            "asset_id": asset["asset_id"],
            "node": node,
            "position_m": [position[0], position[1], 0.0],
            "surface": "hard_surface",
            "accessible": True,
            "cable_point_xy_m": [cx, asset["polygon_xy_m"][0][1] - 3.0],
            "combiner_point_xy_m": asset["combiner_xy_m"],
            "walk_speed_mps": 1.2,
        })
    depot_node, depot_xy = project_to_graph(graph, points, [40.0, 60.0], road_edges)
    fixed_node, fixed_xy = project_to_graph(graph, points, [c["fixed_base_x_m"], 60.0], road_edges)
    base["roads"] = roads
    base["road_graph"] = {"nodes": points}
    base["road_edges"] = road_edges
    base["stops"] = stops
    base["depot"] = {"node": depot_node, "position_m": [depot_xy[0], depot_xy[1], 0.0]}
    base["fixed_base"] = {"base_id": "FIXED-01", "node": fixed_node,
                          "position_m": [fixed_xy[0], fixed_xy[1], 0.0],
                          "capacity": 2, "slot_occupancy_s": 60.0, "data_source": "synthetic"}
    base["vehicles"] = []
    aircraft = []
    for index in range(int(c["vehicle_count"])):
        vid = f"V{index + 1:02d}"
        base["vehicles"].append({
            "vehicle_id": vid,
            "platform": "mobile_nest",
            "speed_mps": 6.0,
            "deploy_s": 90.0,
            "recover_s": 90.0,
            "nest_capacity": int(c["multirotor_per_vehicle"]) + (1 if index == 0 else 0),
            "available": True,
        })
        for slot in range(int(c["multirotor_per_vehicle"])):
            aircraft.append({"uav_id": f"{vid}-U{slot + 1:02d}", "carrier_id": vid,
                             **copy.deepcopy(MULTIROTOR), "available": True})
    for index in range(int(c["vtol_count"]) if base["vehicles"] else 0):
        aircraft.append({"uav_id": f"VTOL-{index + 1:02d}", "carrier_id": base["vehicles"][0]["vehicle_id"],
                         **copy.deepcopy(VTOL), "available": True})
    # The fixed-base layout carries the same default multirotor count.
    for index in range(int(c["fixed_multirotor_count"])):
        aircraft.append({"uav_id": f"FIX-U{index + 1:02d}", "carrier_id": "FIXED-01",
                         **copy.deepcopy(MULTIROTOR), "available": True, "fixed_launch": True})
    base["uavs"] = aircraft
    # The one-asset terrain generator's placeholder task/base are not part
    # of this scenario. Flight tasks depend on the selected strategy.
    from .airground import _elevation
    for site in [base["depot"], base["fixed_base"], *stops]:
        site["position_m"][2] = _elevation(base, *site["position_m"][:2])
    base["tasks"] = []
    base["bases"] = [base["fixed_base"]]
    base["telemetry"] = _telemetry(assets, seed, c["snapshot_count"], c["snapshot_interval_s"])
    base["fault_ground_truth"] = {"data_source": "synthetic_truth_for_evaluation_only",
                                  "faults": base["telemetry"]["truth_only"]["faults"]}
    base["config"] = {k: c[k] for k in DEFAULTS}
    base["assumptions"] = {
        **base["assumptions"],
        "image_width_px": int(c["image_width_px"]),
        "clock_origin": "last pre-dispatch observation at t=0",
        "battery_model": "per-sortie budget with reserve, no battery inventory or charge queue",
        "ground_model": "two parallel simulated checks per stop, independent out-and-back times",
        "gsd_note": "GSD = 100 * 2h*tan(FOV/2) / image_width_px, in cm/px; formula from the TMUCI notes",
        "vtol_role": "wide-area coarse scan; cannot confirm component-level defects at 60 m",
        "not_modelled": ["sensor radiometry", "image quality beyond GSD", "wind drift",
                         "airspace conflicts between aircraft", "charging and battery swap queues"],
    }
    return base
