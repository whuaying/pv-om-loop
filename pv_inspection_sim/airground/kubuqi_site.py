"""Air-ground pilot derived from the Kubuqi Sentinel-2 & Copernicus DEM rasters.

Uses one EPSG:32648 rasterio Affine Transform via ``geo_enu.py`` to produce
north-positive local ENU (East +X, North +Y, Up +Z) candidate cells, 36 string
clusters, bicubic pixel-center-aligned DEM, planar snapped & split road graph
(connected_components == 1), main/spur speed classes, fixed-base node N001 at
[450, 0], and deterministic 4-level telemetry (L0-L3).

Array boundaries remain explicitly tagged ``unverified_boundary``. Roads and
stops are synthetic engineering assumptions for strategy simulation.
"""
from __future__ import annotations

import copy
import math
import random
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from .config_loader import load_site_config
from .geo_enu import (
    PILOT_IDS,
    build_pilot_cells_and_clusters,
    load_kubuqi_rasters,
    resample_dem_grid_enu,
    sample_dem_bicubic_points,
    verify_enu_alignment,
)
from .model import distance
from .scenario import (
    MPPT_SIZE,
    NOMINAL_ISC_A,
    build_scenario,
    project_to_graph,
)


def _segment_intersection(a1, a2, b1, b2, eps: float = 1e-6):
    """Return intersection point [x, y] of segments a1-a2 and b1-b2 if strictly or boundary intersecting."""
    x1, y1 = float(a1[0]), float(a1[1])
    x2, y2 = float(a2[0]), float(a2[1])
    x3, y3 = float(b1[0]), float(b1[1])
    x4, y4 = float(b2[0]), float(b2[1])
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / denom
    if -eps <= t <= 1.0 + eps and -eps <= u <= 1.0 + eps:
        ix = x1 + max(0.0, min(1.0, t)) * (x2 - x1)
        iy = y1 + max(0.0, min(1.0, t)) * (y2 - y1)
        return [round(ix, 3), round(iy, 3)]
    return None


def _point_on_segment_param(p, a, b, tol: float = 0.5):
    """If point p lies within tol of segment a->b, return parameter t in [0, 1], else None."""
    ax, ay = float(a[0]), float(a[1])
    bx, by = float(b[0]), float(b[1])
    px, py = float(p[0]), float(p[1])
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    if seg2 < 1e-9:
        return 0.0 if math.hypot(px - ax, py - ay) <= tol else None
    t = ((px - ax) * dx + (py - ay) * dy) / seg2
    if t < -1e-4 or t > 1.0 + 1e-4:
        return None
    t_clamped = max(0.0, min(1.0, t))
    proj_x, proj_y = ax + t_clamped * dx, ay + t_clamped * dy
    if math.hypot(px - proj_x, py - proj_y) <= tol:
        return t_clamped
    return None


def planar_snap_and_split_roads(roads: List[Dict], snap_tol_m: float = 0.5):
    """Snap and split all planar crossings so crossing roads share junction nodes.

    Preserves initial node numbering order for original vertices (e.g. N000 at
    [0, 0], N001 at [450, 0]) before inserting newly discovered intersection
    nodes, and guarantees every crossing becomes a shared topological junction.
    """
    nodes: Dict[str, List[float]] = {}

    def find_or_add_node(pt: Sequence[float]) -> str:
        px, py = round(float(pt[0]), 3), round(float(pt[1]), 3)
        for nid, coords in nodes.items():
            if math.hypot(coords[0] - px, coords[1] - py) <= snap_tol_m:
                return nid
        nid = f"N{len(nodes):03d}"
        nodes[nid] = [px, py]
        return nid

    # Register original polyline vertices first so baseline node IDs stay stable
    for road in roads:
        for p in road["polyline_xy_m"]:
            find_or_add_node(p)

    # Collect all pairwise segment intersections across roads
    intersections: List[List[float]] = []
    for i in range(len(roads)):
        pts_i = roads[i]["polyline_xy_m"]
        for j in range(i + 1, len(roads)):
            pts_j = roads[j]["polyline_xy_m"]
            for a1, a2 in zip(pts_i, pts_i[1:]):
                for b1, b2 in zip(pts_j, pts_j[1:]):
                    hit = _segment_intersection(a1, a2, b1, b2)
                    if hit is not None:
                        intersections.append(hit)
                        find_or_add_node(hit)

    all_candidate_pts = list(nodes.values()) + intersections

    # Split every road segment at every node/intersection lying on that segment
    graph: Dict[str, List[Tuple[str, float]]] = {}
    road_edges: Dict[str, List[List[str]]] = {}
    for road in roads:
        expanded_pts: List[List[float]] = []
        pts = road["polyline_xy_m"]
        for a, b in zip(pts, pts[1:]):
            splits = [(0.0, [round(float(a[0]), 3), round(float(a[1]), 3)]),
                      (1.0, [round(float(b[0]), 3), round(float(b[1]), 3)])]
            for cand in all_candidate_pts:
                t = _point_on_segment_param(cand, a, b, tol=snap_tol_m)
                if t is not None and 1e-4 < t < 1.0 - 1e-4:
                    splits.append((t, [round(float(cand[0]), 3), round(float(cand[1]), 3)]))
            splits.sort(key=lambda item: item[0])
            for _, sp in splits:
                if not expanded_pts or distance(expanded_pts[-1], sp) > snap_tol_m:
                    expanded_pts.append(sp)
        road["polyline_xy_m"] = expanded_pts
        node_ids = [find_or_add_node(p) for p in expanded_pts]
        # Deduplicate consecutive identical nodes
        dedup_ids: List[str] = []
        for nid in node_ids:
            if not dedup_ids or dedup_ids[-1] != nid:
                dedup_ids.append(nid)
        road["graph_nodes"] = dedup_ids
        edges_for_road: List[List[str]] = []
        for u, v in zip(dedup_ids, dedup_ids[1:]):
            if u == v:
                continue
            length = distance(nodes[u], nodes[v])
            graph.setdefault(u, []).append((v, length))
            graph.setdefault(v, []).append((u, length))
            edges_for_road.append([u, v])
        road_edges[road["road_id"]] = edges_for_road

    return graph, nodes, road_edges


def connected_components(graph: Dict[str, Sequence[Tuple[str, float]]]) -> List[List[str]]:
    """Return sorted connected components of an undirected road adjacency graph."""
    visited = set()
    comps: List[List[str]] = []
    for node in sorted(graph):
        if node in visited:
            continue
        comp = []
        stack = [node]
        visited.add(node)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for edge in graph.get(cur, ()):
                nxt = edge[0]
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
        comps.append(sorted(comp))
    return comps


def _kubuqi_telemetry(assets: Sequence[Dict], seed: int, snapshot_count: int, interval_s: int):
    """Deterministic Kubuqi 4-level observable telemetry (L1/L2/L3 + healthy).

    Produces realistic, auditable string-level anomalies aligned to specific
    sub-clusters without ever exposing ground truth to the screening engine:
      - PV-CAND-R11-C16: L1 open circuit (S04 / CL02), L1 >50% drop (S05 / CL03),
                         L2 bypass-diode voltage drop (S09 / CL05)
      - PV-CAND-R12-C15: L2 25% persistent drop (S04 / CL02), L2 hotspot voltage
                         drop (S09 / CL05) [also L0 periodic due at 6.5 days]
      - PV-CAND-R12-C16: L1 open circuit (S04 / CL02), L2 32% persistent drop (S05 / CL03)
      - PV-CAND-R11-C15: L3 slow dust/edge decay 10% drop (S07 & S08 / CL04)
                         -> enters pending_l3_pool (0 solo flight, ride-share target)
      - PV-CAND-R11-C14, PV-CAND-R12-C14: healthy baseline strings (<=3% noise)
    """
    rng = random.Random(seed + 9001)
    # Fault profile keyed by (asset_id, string_zero_based_index)
    fault_profile = {
        ("PV-CAND-R11-C16", 3): ("open_circuit", "L1", 0.0, 0.0),       # S04 in CL02 -> 100% drop
        ("PV-CAND-R11-C16", 4): ("severe_drop", "L1", 0.38, 0.0),       # S05 in CL03 -> 62% drop
        ("PV-CAND-R11-C16", 8): ("hotspot_risk", "L2", 1.0, 0.16),      # S09 in CL05 -> 16% V drop
        ("PV-CAND-R12-C15", 3): ("moderate_drop", "L2", 0.74, 0.0),     # S04 in CL02 -> 26% drop
        ("PV-CAND-R12-C15", 5): ("hotspot_risk", "L2", 0.78, 0.16),     # S06 in CL03 -> 22% drop + hotspot
        ("PV-CAND-R12-C15", 8): ("hotspot_risk", "L2", 1.0, 0.15),      # S09 in CL05 -> 15% V drop
        ("PV-CAND-R12-C16", 3): ("open_circuit", "L1", 0.0, 0.0),       # S04 in CL02 -> 100% drop
        ("PV-CAND-R12-C16", 4): ("moderate_drop", "L2", 0.68, 0.0),     # S05 in CL03 -> 32% drop
        ("PV-CAND-R11-C15", 6): ("slow_decay_dust", "L3", 0.90, 0.0),   # S07 in CL04 -> 10% drop
        ("PV-CAND-R11-C15", 7): ("slow_decay_dust", "L3", 0.91, 0.0),   # S08 in CL04 -> 9% drop
    }
    truth = []
    series = []
    for k in range(int(snapshot_count)):
        observed = {}
        snap_ts = (k - int(snapshot_count) + 1) * int(interval_s)
        for asset in assets:
            aid = asset["asset_id"]
            irradiance = 835.0 + rng.uniform(-18.0, 18.0)
            reference = NOMINAL_ISC_A * irradiance / 1000.0
            mppt_v = 980.0 + rng.uniform(-10.0, 10.0)
            strings = {}
            s2c = asset.get("string_to_cluster", {})
            for index, sid in enumerate(asset["strings"]):
                current = reference * (1.0 + rng.uniform(-0.025, 0.025))
                voltage = mppt_v + rng.uniform(-6.0, 6.0)
                spec = fault_profile.get((aid, index))
                if spec is not None:
                    ftype, level, cur_mult, v_drop = spec
                    if cur_mult == 0.0:
                        current = 0.0
                    elif cur_mult < 1.0:
                        current = reference * cur_mult * (1.0 + rng.uniform(-0.008, 0.008))
                    if v_drop > 0.0:
                        voltage = mppt_v * (1.0 - v_drop)
                    if k == 0:
                        truth.append({
                            "fault_id": f"FAULT-{sid}",
                            "asset_id": aid,
                            "cluster_id": s2c.get(sid),
                            "string_id": sid,
                            "type": ftype,
                            "expected_level": level,
                            "truth_only": True,
                        })
                strings[sid] = {
                    "current_a": round(current, 3),
                    "voltage_v": round(voltage, 3),
                    "reference_current_a": round(reference, 3),
                    "irradiance_w_m2": round(irradiance, 3),
                    "mppt_id": f"{aid}-MPPT{index // MPPT_SIZE + 1:02d}",
                    "cluster_id": s2c.get(sid),
                    "timestamp_s": snap_ts,
                }
            observed[aid] = {"mppt_voltage_v": round(mppt_v, 3), "strings": strings}
        series.append({
            "timestamp_s": snap_ts,
            "agc_curtailment": False,
            "avc_curtailment": False,
            "wind_speed_mps": 4.2,
            "sandstorm": False,
            "observed": observed,
        })
    return {
        "data_source": "synthetic_observable_telemetry",
        "series": series,
        "truth_only": {"data_source": "synthetic_truth_for_evaluation_only", "faults": truth},
    }


def build_kubuqi_airground(data_dir, *, config=None, site_config_path=None):
    """Build Kubuqi air-ground scenario (6-array baseline, real-station, or kubuqi-south profile)."""
    site_cfg = load_site_config(site_config_path)
    if site_cfg.get("profile_mode") == "real_station":
        from .real_station import build_real_station_airground
        return build_real_station_airground(data_dir, site_cfg, config=config)
    if site_cfg.get("profile_mode") == "kubuqi_south":
        from .kubuqi_south import build_kubuqi_south_airground
        return build_kubuqi_south_airground(data_dir, site_cfg, config=config)
    site_sec = site_cfg["site"]
    road_sec = site_cfg["roads"]
    fleet_sec = site_cfg["fleet"]
    disp_sec = site_cfg["dispatch"]

    rasters = load_kubuqi_rasters(data_dir, bounds_utm=site_sec["utm_bounds_m"])
    frame = rasters["frame"]
    dem_full = rasters["dem_full"]
    pv_mask = rasters["pv_mask"]
    sat_rgb = rasters["sat_rgb"]

    width, height = frame.width_m, frame.height_m
    planner_res = float(site_sec["planner_dem_resolution_m"])
    _, _, terrain_30 = resample_dem_grid_enu(dem_full, frame, planner_res)
    terrain_list = [[round(float(v), 4) for v in row] for row in terrain_30]
    rows, cols = terrain_30.shape

    def z_at(x: float, y: float) -> float:
        return round(float(sample_dem_bicubic_points(
            dem_full, frame.dem_transform, frame.origin_utm_e, frame.origin_utm_n,
            [x], [y]
        )[0]), 4)

    cfg = {
        "seed": int(site_sec["seed"]),
        "width_m": width,
        "height_m": height,
        "resolution_m": int(planner_res),
        "array_rows": 2,
        "array_cols": 3,
        "capacity_mw": float(site_sec["capacity_mw"]),
        "vehicle_count": int(fleet_sec["vehicle_count"]),
        "multirotor_per_vehicle": int(fleet_sec["multirotor_per_vehicle"]),
        "vtol_count": int(fleet_sec["vtol_count"]),
        "fixed_multirotor_count": int(fleet_sec["fixed_multirotor_count"]),
        "snapshot_count": 3,
        "snapshot_interval_s": 900,
    }
    cfg.update(config or {})
    cfg["width_m"], cfg["height_m"], cfg["resolution_m"] = width, height, int(planner_res)
    scene = build_scenario(cfg)

    cells = build_pilot_cells_and_clusters(frame, pv_mask)
    scan_age_assumptions = list(site_sec.get("last_scan_age_days_by_cell", [2.1, 3.2, 2.8, 1.2, 6.5, 2.4]))
    assets = []
    for idx, cell in enumerate(cells):
        asset = copy.deepcopy(cell)
        asset["last_scan_age_days"] = float(cfg.get("last_scan_age_days", scan_age_assumptions[idx]))
        asset["capacity_kw"] = round(float(cfg["capacity_mw"]) * 1000.0 / len(cells), 3)
        asset["source_candidate_status"] = "unverified_satellite_candidate"
        asset["boundary_status"] = site_cfg.get("boundary_status", "unverified_boundary")
        assets.append(asset)

    alignment_report = verify_enu_alignment(
        frame, assets, sat_rgb, dem_full, terrain_list, planner_res
    )
    if not alignment_report["gate_lt_0_001m_passed"]:
        raise ValueError(f"ENU alignment gate failed: {alignment_report}")

    scene["assets"] = assets
    scene["site_config"] = site_cfg
    scene["terrain"] = {
        "resolution_m": planner_res,
        "rows": rows,
        "cols": cols,
        "origin_xy_m": [0.0, 0.0],
        "elevation_m": terrain_list,
        "terrain_type": "copernicus_dem_glo30_bicubic_enu",
        "source": "Copernicus DEM GLO-30 DSM (bicubic pixel-center aligned)",
        "crs": frame.crs,
        "vertical_datum": frame.vertical_datum,
        "coordinate_system": "local ENU, metres; East +X, North +Y, Up +Z",
        "row_order": "south_to_north",
        "utm_bounds_m": [round(v, 3) for v in frame.utm_bounds],
        "highres_mesh_resolution_m": float(site_sec["highres_mesh_resolution_m"]),
    }
    scene["coordinate_system"] = frame.coordinate_system_dict()
    scene["coordinate_system"]["alignment_verification"] = alignment_report
    scene["scenario_id"] = "KUBUQI-EXP11-AIRGROUND-6CANDIDATES"
    scene["station_id"] = "KUBUQI-ESTIMATED-BOUNDARY"
    scene["environment_id"] = "KUBUQI-EXP11-AIRGROUND-6CANDIDATES"
    scene["data_source"] = "Sentinel-2 10m + Copernicus 30m DEM (unified ENU) + assumed roads"
    scene["boundary_status"] = site_cfg.get("boundary_status", "unverified_boundary")
    scene["tasks"] = []
    main_spd = float(road_sec["main_speed_mps"])
    spur_spd = float(road_sec["spur_speed_mps"])
    scene["assumptions"].update(
        capacity_mw=float(cfg["capacity_mw"]),
        boundary_status=site_cfg.get("boundary_status", "unverified_boundary"),
        source_boundary_status="satellite-derived estimate, not surveyed or official",
        candidate_units="six 300 m Sentinel-2 candidate cells (36 string sub-clusters), unverified_boundary",
        road_network_status=f"synthetic planar-snapped grid (main {main_spd} m/s, spur {spur_spd} m/s); field access unverified",
        inspection_altitude_m=float(disp_sec["inspection_altitude_m"]),
        minimum_ground_clearance_m=float(disp_sec["minimum_ground_clearance_m"]),
        strip_alignment="centered",
        high_precision_waypoints=True,
        allow_parallel_mobile_launch=int(fleet_sec["max_concurrent_uavs"]) > 1,
        allow_shared_evidence_merge=bool(disp_sec["allow_shared_evidence_merge"]),
        enable_spatial_bundling=bool(disp_sec["enable_spatial_bundling"]),
        use_string_cluster_recheck=bool(disp_sec["use_string_cluster_recheck"]),
        site_profile_id=site_cfg.get("site_profile_id"),
    )

    # Planar-snapped road network in unified ENU (East +X, North +Y)
    road_y = [0.0, float(height * 0.5), float(height)]
    roads: List[Dict] = []
    for i, y in enumerate(road_y):
        roads.append({
            "road_id": f"SIM-H{i + 1}",
            "type": "assumed_access_road",
            "road_class": "main",
            "speed_mps": main_spd,
            "polyline_xy_m": [[0.0, y], [float(width * 0.5), y], [float(width), y]],
            "blocked": False,
            "data_source": "synthetic demonstration assumption; field access unverified",
        })
    road_x = [0.0, float(width / 3.0), float(2.0 * width / 3.0), float(width)]
    for i, x in enumerate(road_x):
        is_main = i in (0, 3)
        roads.append({
            "road_id": f"SIM-V{i + 1}",
            "type": "assumed_access_road" if is_main else "assumed_spur_road",
            "road_class": "main" if is_main else "spur",
            "speed_mps": main_spd if is_main else spur_spd,
            "polyline_xy_m": [[x, y] for y in road_y],
            "blocked": False,
            "data_source": "synthetic demonstration assumption; field access unverified",
        })

    graph, nodes, edges = planar_snap_and_split_roads(roads)
    comps = connected_components(graph)
    if len(comps) != 1:
        raise ValueError(f"Kubuqi road graph must have 1 connected component, got {len(comps)}")

    stops = []
    for asset in assets:
        cx, cy = asset["center_xy_m"]
        road_stop_y = 0.0 if cy < height * 0.5 else float(height * 0.5)
        node, pos = project_to_graph(graph, nodes, [cx, road_stop_y], edges)
        z = z_at(pos[0], pos[1])
        stops.append({
            "stop_id": f"SIM-STOP-{asset['asset_id']}",
            "asset_id": asset["asset_id"],
            "node": node,
            "position_m": [pos[0], pos[1], z],
            "surface": "compacted_gravel_assumed",
            "accessible": True,
            "cable_point_xy_m": asset["center_xy_m"],
            "combiner_point_xy_m": asset["combiner_xy_m"],
            "walk_speed_mps": 1.2,
            "data_source": "synthetic stop on planar-snapped road",
        })

    fixed_xy = road_sec.get("fixed_base_xy_m", [float(width * 0.5), 0.0])
    depot_xy = road_sec.get("depot_xy_m", [45.0, 0.0])
    fixed_node, fixed_pos = project_to_graph(graph, nodes, fixed_xy, edges)
    depot_node, depot_pos = project_to_graph(graph, nodes, depot_xy, edges)

    scene["roads"] = roads
    scene["road_graph"] = {"nodes": nodes, "connected_components": len(comps)}
    scene["road_edges"] = edges
    scene["stops"] = stops
    scene["depot"] = {
        "node": depot_node,
        "position_m": [depot_pos[0], depot_pos[1], z_at(depot_pos[0], depot_pos[1])],
        "data_source": "synthetic staging point on SIM-H1",
    }
    scene["fixed_base"].update({
        "base_id": "FIXED-01",
        "node": fixed_node,
        "position_m": [fixed_pos[0], fixed_pos[1], z_at(fixed_pos[0], fixed_pos[1])],
        "capacity": 2,
        "slot_occupancy_s": 60.0,
        "turnaround_s": float(fleet_sec["battery_turnaround_s"]),
    })
    scene["bases"] = [scene["fixed_base"]]

    for vehicle in scene["vehicles"]:
        vehicle.update({
            "speed_mps": float(fleet_sec["vehicle_speed_mps"]),
            "deploy_s": float(fleet_sec["deploy_s"]),
            "recover_s": float(fleet_sec["recover_s"]),
            "max_concurrent_uavs": int(fleet_sec["max_concurrent_uavs"]),
            "launch_stagger_s": float(fleet_sec["launch_stagger_s"]),
            "battery_turnaround_s": float(fleet_sec["battery_turnaround_s"]),
            "charger_channels": int(fleet_sec["charger_channels"]),
            "data_source": "synthetic reusable maintenance pickup with dual-UAV mobile nest",
        })
    for uav in scene["uavs"]:
        uav["sensors"] = ["rgb", "thermal"]
        uav["data_source"] = "synthetic light dual-spectrum multirotor"

    scene["telemetry"] = _kubuqi_telemetry(
        assets, int(cfg["seed"]), int(cfg["snapshot_count"]), int(cfg["snapshot_interval_s"])
    )
    scene["fault_ground_truth"] = {
        "data_source": "synthetic_truth_for_evaluation_only",
        "faults": scene["telemetry"]["truth_only"]["faults"],
    }
    scene["terrain_provenance"] = {
        "coordinate_source": "Single EPSG:32648 rasterio Affine Transform (geo_enu.py); legacy EXP11 array_polygons.geojson retired",
        "site_config_source": site_cfg.get("_loaded_from"),
        "site_profile_id": site_cfg.get("site_profile_id"),
        "source_crs": frame.crs,
        "source_geotiff": "processed/kubuqi_satellite.tif",
        "source_mask": "processed/EXP11/candidate_mask.tif",
        "source_dem": "raw/dem.tif",
        "candidate_asset_ids": list(PILOT_IDS),
        "candidate_bounds_utm_m": [round(v, 3) for v in frame.utm_bounds],
        "candidate_bounds_xy_m": [0.0, 0.0, width, height],
        "boundary_status": site_cfg.get("boundary_status", "unverified_boundary"),
        "roads_status": f"planar-snapped synthetic grid (connected_components=1, main={main_spd}m/s, spur={spur_spd}m/s)",
        "stops_status": "projected onto planar-snapped road graph",
        "fixed_base_binding": {"node": fixed_node, "xy_m": [fixed_pos[0], fixed_pos[1]]},
        "image_resolution_m": 10,
        "dem_resolution_m": int(planner_res),
        "highres_mesh_resolution_m": float(site_sec["highres_mesh_resolution_m"]),
        "dem_resampling": "bicubic_pixel_center_aligned",
        "vertical_datum": frame.vertical_datum,
        "alignment_verification": alignment_report,
        "capacity_mw_assumption": float(cfg["capacity_mw"]),
        "capacity_is_measured": False,
        "last_scan_age_days_assumption": scan_age_assumptions,
        "scan_due_threshold_days": float(site_sec.get("scan_due_threshold_days", 5.0)),
    }
    return scene
