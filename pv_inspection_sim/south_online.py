"""Persistent, simulation-only backend service for the Kubuqi South workbench.

The service uses public remote-sensing geometry as an explicitly unverified
coverage target and synthetic vehicle/camera assumptions. It never controls
hardware and does not treat a planned path as an observed image footprint.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
import json
import math
import time
import uuid
from dataclasses import dataclass, field

from .core import generate_scenario
from .environment.coverage import CameraModel
from .online_sim import OnlineSimulation, multiwaypoint_coverage


DEFAULT_CAMERA = CameraModel(60.0, 45.0, 1920, 2.0, calibrated=False)
SCENE_ID = "KUBUQI-SOUTH-008"


def area_polygon(asset: dict) -> list[list[float]]:
    """Return the explicit task polygon, else extracted outer polygon."""
    polygon = asset.get("target_polygon_xy_m") or asset.get("polygon_xy_m")
    if not isinstance(polygon, list) or len(polygon) < 3:
        raise ValueError("asset has no usable target polygon")
    if polygon[0] == polygon[-1]:
        polygon = polygon[:-1]
    if len(polygon) < 3:
        raise ValueError("asset target polygon is degenerate")
    return [[float(point[0]), float(point[1])] for point in polygon]


def polygon_area(polygon) -> float:
    return abs(sum(polygon[i][0] * polygon[(i + 1) % len(polygon)][1] -
                   polygon[(i + 1) % len(polygon)][0] * polygon[i][1]
                   for i in range(len(polygon))) / 2.0)


def build_simulation_scene(layers: dict) -> tuple[dict, dict[str, dict]]:
    geometry = layers.get("Geometry", {})
    grid_meta = layers.get("Terrain", {}).get("grid", {})
    assets_in = [a for a in layers.get("Asset", []) if a.get("object") == "array"]
    if not assets_in:
        raise ValueError("South reference geometry has no array assets")
    # Bound the planner grid around extracted arrays to keep synchronous web
    # requests predictable. Coordinates are translated to a local simulation
    # frame and the offset is returned for diagnostics.
    all_points = [p for asset in assets_in for p in area_polygon(asset)]
    min_x, max_x = min(p[0] for p in all_points), max(p[0] for p in all_points)
    min_y, max_y = min(p[1] for p in all_points), max(p[1] for p in all_points)
    margin = 80.0
    width = max(160.0, max_x - min_x + 2 * margin)
    height = max(160.0, max_y - min_y + 2 * margin)
    offset_x, offset_y = min_x - margin, min_y - margin
    resolution = 30.0
    selected = assets_in[:12]
    scenario = generate_scenario({
        "scenario_id": SCENE_ID,
        "seed": 12012,
        "terrain_type": "flat",
        "width_m": width,
        "height_m": height,
        "resolution_m": resolution,
        "array_rows": 1,
        "array_cols": 1,
        "asset_width_m": min(20.0, width / 4),
        "asset_height_m": min(20.0, height / 4),
        "uav_count": 0,
        "base_count": 1,
        "obstacles": False,
        "fault_count": 0,
        "inspection_altitude_m": 30.0,
        "camera_fov_deg": 60.0,
    })
    scenario["assets"] = []
    scenario["tasks"] = []
    for index, asset in enumerate(selected):
        polygon = [[x - offset_x, y - offset_y] for x, y in area_polygon(asset)]
        aid = str(asset.get("id", f"SOUTH-{index + 1:02d}"))
        scenario["assets"].append({"asset_id": aid, "polygon_xy_m": polygon,
                                    "asset_ids": [], "provenance": asset.get("source_kind", "remote_sensing")})
        scenario["tasks"].append({"task_id": f"COVER-{aid}", "asset_ids": [aid],
                                  "type": "routine_coverage", "priority": 100 - index,
                                  "release_time_s": 0, "deadline_s": 86400,
                                  "sensor": "rgb", "service_s": 0,
                                  "completion_condition": "coverage_observation_recorded"})
    # Put the simulated base near the west edge of the extracted region.
    scenario["bases"][0]["position_m"] = [max(4.0, 10.0), 4.0, 0.0]
    scenario["uavs"] = [{"uav_id": f"SOUTH-UAV-{i + 1:02d}", "base_id": "B01",
                         "available": True, "sensors": ["rgb", "thermal"],
                         "cruise_speed_mps": 10.0, "max_climb_mps": 4.0,
                         "max_descent_mps": 4.0, "battery_wh": 900.0,
                         "reserve_wh": 180.0, "cruise_power_w": 240.0,
                         "hover_power_w": 260.0, "max_wind_mps": 12.0}
                        for i in range(2)]
    scenario["obstacles"] = []
    scenario["no_fly_zones"] = []
    scenario["roads"] = [{"road_id": "SOUTH-ROAD-EW", "type": "hard_surface",
                           "polyline_xy_m": [[0, 4], [width, 4]]}]
    scenario["metadata"] = {"source_boundary_status": geometry.get("boundary", "unverified_boundary"),
                            "source_origin_xy_m": [offset_x, offset_y],
                            "terrain_resolution_m": grid_meta.get("resolution_m", 30),
                            "simulation_only": True,
                            "camera_parameters_are_assumptions": True}
    return scenario, {str(a.get("id")): a for a in selected}


@dataclass
class SouthOnlineService:
    layers: dict
    persist: object
    state: dict | None = None
    lock: object = field(default_factory=lambda: __import__("threading").RLock())

    def __post_init__(self):
        self.scenario, self.assets = build_simulation_scene(self.layers)
        loaded = self.persist.load_south_session()
        if loaded:
            self.state = loaded

    def _save(self):
        self.persist.save_south_session(self.state)

    def create(self, payload=None):
        with self.lock:
            payload = payload or {}
            strategy = payload.get("strategy", "S4")
            if strategy not in ("S2", "S4"):
                raise ValueError("strategy must be S2 or S4")
            sim = OnlineSimulation(copy.deepcopy(self.scenario), strategy)
            sim.scenario["_planning_deadline"] = time.monotonic() + 10
            initial = sim.start("SOUTH-ONLINE-V1")
            self.state = {"schema": 1, "session_id": uuid.uuid4().hex,
                          "revision": 1, "created_at_s": time.time(),
                          "strategy": strategy, "scenario": self.scenario,
                          "plan": initial, "plan_history": [initial],
                          "events": [], "coverage": {}, "observations": {},
                          "camera": {"horizontal_fov_deg": 60.0,
                                     "vertical_fov_deg": 45.0, "pixels_x": 1920,
                                     "gsd_cm_px": 2.0, "max_view_angle_deg": 45.0,
                                     "calibrated": False},
                          "safety_hold_uav_ids": []}
            self._save()
            return self.snapshot()

    def paused(self):
        return bool(self.state["safety_hold_uav_ids"] or
                    (self.state["plan"].get("safe_degradation") or {}).get("active"))

    def snapshot(self):
        with self.lock:
            return self._snapshot()

    def _snapshot(self):
        if not self.state:
            return {"exists": False, "simulation_only": True}
        return {"exists": True, "simulation_only": True, "session_id": self.state["session_id"],
                "revision": self.state["revision"], "strategy": self.state["strategy"],
                "plan": copy.deepcopy(self.state["plan"]),
                "initial_plan": copy.deepcopy(self.state["plan_history"][0]),
                "plan_history": copy.deepcopy(self.state["plan_history"]),
                "events": copy.deepcopy(self.state["events"]),
                "coverage": copy.deepcopy(self.state["coverage"]),
                "observations": copy.deepcopy(self.state["observations"]),
                "safety_hold_uav_ids": list(self.state["safety_hold_uav_ids"]),
                "safe_degradation": copy.deepcopy(self.state["plan"].get("safe_degradation")),
                "controls_paused": self.paused(),
                "assets": [{"asset_id": aid, "polygon_xy_m": area_polygon(asset),
                            "target_area_m2": polygon_area(area_polygon(asset)),
                            "boundary_status": asset.get("verification", "unverified"),
                            "source_kind": asset.get("source_kind", "unknown")}
                           for aid, asset in self.assets.items()],
                "assumptions": {**self.state["scenario"].get("metadata", {}),
                                "camera": self.state["camera"],
                                "batteries_wh": 900, "reserve_wh": 180,
                                "uav_speed_mps": 10, "simulation_only": True}}

    def _require_session(self, payload):
        if not self.state:
            self.create()
        if payload.get("session_id") != self.state["session_id"]:
            raise ValueError("session_id mismatch; reload South simulation")
        if payload.get("revision") != self.state["revision"]:
            raise ValueError("stale_revision; reload current simulation state")

    def event(self, payload):
        with self.lock:
            self._require_session(payload)
            event_type = payload.get("type")
            if event_type == "road_closure":
                raw_zone = payload.get("zone") or {"type": "polygon",
                    "polygon_xy_m": [[10, 10], [40, 10], [40, 40], [10, 40]]}
                zone = copy.deepcopy(raw_zone)
                if zone.get("type") == "polygon":
                    zone["polygon_xy_m"] = [[float(x), float(y)] for x, y in zone.get("polygon_xy_m", [])]
                elif zone.get("type") == "circle":
                    zone["center_xy_m"] = [float(v) for v in zone.get("center_xy_m", [])]
                    zone["radius_m"] = float(zone.get("radius_m", 0))
                else:
                    raise ValueError("road closure zone must be polygon or circle")
                event = {"type": "road_closure", "zone": zone,
                         "timestamp_s": float(payload.get("timestamp_s", self.state["plan"].get("metrics", {}).get("makespan_s", 0) + 1)),
                         "completed_task_ids": list(payload.get("completed_task_ids", []))}
            elif event_type == "energy_shortage":
                uav_id = payload.get("uav_id") or self.state["scenario"]["uavs"][0]["uav_id"]
                if uav_id not in {u["uav_id"] for u in self.state["scenario"]["uavs"]}:
                    raise ValueError("unknown south simulation UAV")
                event = {"type": "energy_shortage", "uav_id": uav_id,
                         "remaining_energy_wh": float(payload.get("remaining_energy_wh", 80)),
                         "timestamp_s": float(payload.get("timestamp_s", self.state["plan"].get("metrics", {}).get("makespan_s", 0) + 1)),
                         "completed_task_ids": list(payload.get("completed_task_ids", []))}
            elif event_type == "wind_shift":
                event = {"type": "wind_shift", "wind_speed_mps": float(payload.get("wind_speed_mps", 18)),
                         "timestamp_s": float(payload.get("timestamp_s", self.state["plan"].get("metrics", {}).get("makespan_s", 0) + 1)),
                         "completed_task_ids": list(payload.get("completed_task_ids", []))}
            else:
                raise ValueError("supported events: road_closure, energy_shortage, wind_shift")
            scenario = copy.deepcopy(self.state["scenario"])
            scenario["_planning_deadline"] = time.monotonic() + 5
            sim = OnlineSimulation(scenario, self.state["strategy"])
            previous_plan = copy.deepcopy(self.state["plan"])
            sim.plan = previous_plan
            sim.completed_task_ids = previous_plan.get("completed_task_ids", [])
            sim.frozen_missions = copy.deepcopy(previous_plan.get("frozen_history", []))
            if self.state["events"]:
                sim.clock.advance_to(self.state["events"][-1]["input"]["timestamp_s"])
            try:
                result = sim.apply_event(event)
            except TimeoutError as exc:
                raise ValueError("重规划超时，保留原计划，请暂停并复核") from exc
            scenario.pop("_planning_deadline")
            if event_type == "road_closure":
                scenario["no_fly_zones"].append(event["zone"])
            elif event_type == "wind_shift":
                scenario["weather"]["wind_speed_mps"] = event["wind_speed_mps"]
            else:
                for uav in scenario["uavs"]:
                    if uav["uav_id"] == event["uav_id"]:
                        uav["battery_wh"] = event["remaining_energy_wh"]
            self.state["scenario"] = scenario
            hold = set(self.state.get("safety_hold_uav_ids", []))
            if event_type == "energy_shortage" and float(event["remaining_energy_wh"]) < 256:
                hold.add(event["uav_id"])
            self.state["safety_hold_uav_ids"] = sorted(hold)
            entry = {"input": event, "reason": self._event_reason(event),
                     "previous_plan_version": previous_plan.get("plan_version"),
                     "plan_version": result.get("plan_version"),
                     "previous_plan_id": previous_plan.get("plan_id"),
                     "plan_id": result.get("plan_id"),
                     "frozen_task_ids": result.get("event_diff", {}).get("frozen_task_ids", []),
                     "safe_degradation": result.get("safe_degradation")}
            self.state["events"].append(entry)
            self.state["plan"] = result
            self.state["plan_history"].append(result)
            self.state["revision"] += 1
            self._save()
            return {"controls_paused": self.paused(), "event": entry, "previous_plan": previous_plan, "plan": copy.deepcopy(result),
                    "revision": self.state["revision"], "simulation_only": True}

    @staticmethod
    def _event_reason(event):
        return {"road_closure": "道路封闭，重新规划未完成任务并冻结已完成任务",
                "energy_shortage": "无人机余能不足，更新余能约束并触发安全降级检查",
                "wind_shift": "风况变化，按更新后的风速重新规划"}.get(event["type"], event["type"])

    def coverage(self, payload):
        with self.lock:
            self._require_session(payload)
            asset_id = str(payload.get("asset_id", ""))
            source = self.assets.get(asset_id)
            if source is None:
                raise ValueError("unknown south array asset")
            polygon = area_polygon(source)
            camera = CameraModel(**self.state["camera"])
            observations = copy.deepcopy(self.state["observations"].get(asset_id, []))
            incoming = payload.get("observations", [])
            if not isinstance(incoming, list):
                raise ValueError("observations must be a list")
            for point in incoming:
                if not isinstance(point, dict) or not all(key in point for key in ("x_m","y_m","z_m")):
                    raise ValueError("invalid observation")
                if point.get("source") == "planned" and not payload.get("include_planned_waypoints"):
                    continue
                if point not in observations:
                    observations.append(copy.deepcopy(point))
            result = multiwaypoint_coverage(polygon, observations, camera,
                                            grid=int(payload.get("grid", 40)),
                                            occluded_fraction=float(payload.get("occluded_fraction", 0.0)))
            target_area = polygon_area(polygon)
            reshoot_tasks = result.get("re_shoot_tasks", [])
            if any(isinstance(item, str) for item in reshoot_tasks):
                cx = sum(point[0] for point in polygon) / len(polygon)
                cy = sum(point[1] for point in polygon) / len(polygon)
                result["re_shoot_tasks"] = [{"task_id": "RESHOOT-EMPTY", "x_m": round(cx, 2),
                                               "y_m": round(cy, 2), "priority": 100,
                                               "missed_grid_samples": result.get("grid_samples", 0),
                                               "reason": "no_observation_footprint"}]
            result.update({"asset_id": asset_id, "target_area_m2": target_area,
                           "effective_observation_area_m2": target_area * result["effective_observation_coverage"],
                           "uncovered_area_m2": target_area * result["missed_or_low_quality_zones"],
                           "boundary_status": source.get("verification", "unverified"),
                           "source_kind": source.get("source_kind", "unknown"),
                           "observation_count": len(observations),
                           "planned_waypoints_counted_as_observations": bool(payload.get("include_planned_waypoints")),
                           "simulation_only": True})
            updated = {**self.state, "revision": self.state["revision"] + 1,
                       "coverage": {**self.state["coverage"], asset_id: result},
                       "observations": {**self.state["observations"], asset_id: observations}}
            self.persist.save_south_session(updated)
            self.state = updated
            return {"coverage": result, "revision": self.state["revision"]}

    def reshoot(self, payload):
        with self.lock:
            self._require_session(payload)
            asset_id = str(payload.get("asset_id", ""))
            coverage = self.state["coverage"].get(asset_id)
            if not coverage:
                raise ValueError("calculate coverage before scheduling reshoot")
            task_id = payload.get("task_id")
            candidates = coverage.get("re_shoot_tasks", [])
            task = next((item for item in candidates if item.get("task_id") == task_id), None)
            if task is None:
                raise ValueError("reshoot task is not in the current uncovered-region list")
            # A re-shoot adds a newly simulated camera footprint at the selected
            # uncovered-region centroid; it does not apply an arbitrary recovery %.
            observations = list(self.state["observations"].get(asset_id, []))
            altitude = float(payload.get("altitude_m", 20.0))
            observations.append({"x_m": float(task["x_m"]), "y_m": float(task["y_m"]),
                                 "z_m": altitude, "yaw_deg": 0.0,
                                 "pitch_from_nadir_deg": 0.0, "roll_deg": 0.0,
                                 "observation_id": f"{task_id}-{len(observations) + 1}",
                                 "source": "simulated_reshoot_footprint", "simulation_only": True})
            result = self.coverage({"session_id": self.state["session_id"],
                                    "revision": self.state["revision"], "asset_id": asset_id,
                                    "observations": [observations[-1]],
                                    "grid": payload.get("grid", 40),
                                    "occluded_fraction": payload.get("occluded_fraction", 0.0)})
            return {"reshoot": copy.deepcopy(observations[-1]),
                    "coverage": result["coverage"], "revision": result["revision"],
                    "simulation_only": True}


class PersistentSouthSimulationAPI:
    """SQLite-backed session facade used by backend Handler."""

    def __init__(self, db, layers_path):
        self.db = db
        self.layers = json.loads(__import__("pathlib").Path(layers_path).read_text(encoding="utf-8"))
        self._service = None
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.pending = None

    def start_job(self, payload):
        # Run a private simulation. Only the polling request can commit a valid revision.
        service = self._get_service()
        service._require_session(payload)
        if self.pending and not self.pending[2].done():
            raise ValueError("已有重规划任务正在运行")
        token = uuid.uuid4().hex
        clone = copy.copy(service)
        clone.state = copy.deepcopy(service.state)
        clone.lock = __import__("threading").RLock()
        clone._save = lambda: None
        self.pending = (token, clone, self.worker.submit(clone.event, payload), payload)
        return {"job": token, "pending": True}

    def poll_job(self, payload, cancel=False):
        if not self.pending or self.pending[0] != payload.get("job"):
            raise ValueError("重规划任务已失效，请刷新")
        token, clone, future, original = self.pending
        if payload["session_id"] != original["session_id"]:
            raise ValueError("session_id mismatch")
        if cancel:
            future.cancel()
            self.pending = None
            return {"cancelled": True}
        if not future.done():
            return {"job": token, "pending": True}
        self.pending = None
        result = future.result()
        service = self._get_service()
        with service.lock:
            service._require_session(original)
            self.db.save_south_session(clone.state)
            service.state = clone.state
        return result

    def _get_service(self):
        if self._service is None:
            self._service = SouthOnlineService(self.layers, self.db)
        return self._service

    def get(self):
        return self._get_service().snapshot()

    def create(self, payload):
        return self._get_service().create(payload)

    def event(self, payload):
        return self._get_service().event(payload)

    def coverage(self, payload):
        return self._get_service().coverage(payload)

    def reshoot(self, payload):
        return self._get_service().reshoot(payload)
