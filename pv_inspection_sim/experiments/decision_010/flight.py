"""Direction-aware simulation of complete return-to-pad, terrain-following sorties."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from shapely.geometry import LineString
from shapely.ops import unary_union

from pv_inspection_sim.core import Planner
from .site import ag, digest


class Rejected(ValueError):
    """A candidate is infeasible. Data/programming failures must still propagate."""


@dataclass(frozen=True)
class Weather:
    wind_mps: float
    towards_deg: float
    temperature_c: float
    soc: float
    condition: str = "clear"

    def __post_init__(self):
        if not all(map(math.isfinite, (self.wind_mps, self.towards_deg, self.temperature_c, self.soc))):
            raise ValueError("nonfinite weather")
        if self.wind_mps < 0 or not 0 <= self.soc <= 1 or not 0 <= self.towards_deg <= 360:
            raise ValueError("invalid speed, bearing or SOC")

    def gate(self, uav):
        if self.condition != "clear" or self.wind_mps > uav["max_wind_mps"]:
            raise Rejected("weather_gate")

    def usable(self, uav, cfg, mode):
        if mode not in ("calm", "fixed_factor", "directional"):
            raise ValueError("unknown energy model")
        self.gate(uav)
        thermal = max(0.0, 1 - max(0.0, cfg["reference_c"] - self.temperature_c) * cfg["cold_loss_per_c"])
        factor = cfg["fixed_factor"] if mode == "fixed_factor" else 1.0
        return uav["battery_wh"] * self.soc * thermal * factor - uav["reserve_wh"]


def segment_times(delta, uav, weather, mode, min_speed):
    """Horizontal ground-track solution and vertical rate limit, both in seconds."""
    weather.gate(uav)
    dx, dy, dz = np.asarray(delta, dtype=float).T
    d = np.hypot(dx, dy)
    v = uav["cruise_speed_mps"]
    w = weather.wind_mps if mode == "directional" else 0.0
    theta = math.radians(weather.towards_deg)
    if w >= v and np.any(d == 0):
        raise Rejected("station_keeping_infeasible")
    along = w * (dx * math.sin(theta) + dy * math.cos(theta)) / np.where(d > 0, d, 1)
    sq = v**2 - np.maximum(0.0, w**2 - along**2)
    g = np.sqrt(np.maximum(0.0, sq)) + along
    if np.any((d > 0) & ((sq <= 0) | (g < min_speed))):
        raise Rejected("wind_track_infeasible")
    return np.maximum(
        d / np.where(d > 0, g, 1.0), np.maximum(dz / uav["max_climb_mps"], -dz / uav["max_descent_mps"])
    )


@dataclass
class Geometry:
    xyz: np.ndarray
    first: int
    last: int
    coverage: float
    altitude: float
    service_s: float

    def estimate(self, uav, weather, mode, cfg, *, audit_only=False):
        budget = weather.usable(uav, cfg, mode)
        delta = np.diff(self.xyz, axis=0)
        times = segment_times(delta, uav, weather, mode, cfg["min_groundspeed_mps"])
        climb = np.maximum(0, delta[:, 2]) * uav["climb_wh_per_m"]
        seg_wh = times * uav["cruise_power_w"] / 3600 + climb
        energy = float(seg_wh.sum()) + self.service_s * uav["hover_power_w"] / 3600 + uav["takeoff_land_wh"]
        if not audit_only and budget < energy:
            raise Rejected("return_reserve")
        return {
            "air_m": float(np.linalg.norm(delta, axis=1).sum()),
            "air_s": float(times.sum()) + self.service_s,
            "flight_wh": energy,
            "margin_wh": budget - energy,
            "budget_wh": budget,
            "outbound_s": float(times[: self.first].sum()),
            "return_s": float(times[self.last :].sum()),
            "return_leg_wh": float(seg_wh[self.last :].sum()),
            "coverage_proxy": self.coverage,
            "altitude_m": self.altitude,
            "service_s": self.service_s,
        }


def _base(pad):
    return {"base_id": pad["stop_id"], "position_m": pad["position_m"], "available": True, "capacity": 1}


def geometry(site, pad, part, altitude):
    """Reuse original S2 strips, A* connectors and half-cell terrain sampling.

    The quality proxy is the intersection of nominal swaths and hole-subtracted
    targets. Approach/return transits do not count as scan coverage.
    """
    u = site.uav
    if not set(part.get("required_sensors", [part["sensor"]])) <= set(u["sensors"]):
        raise Rejected("sensor_mismatch")
    if not math.isfinite(altitude) or altitude < site.s["assumptions"]["minimum_ground_clearance_m"]:
        raise Rejected("clearance_gate")
    target = unary_union(ag._task_target_shapely_polygons(site.s, part))
    if target.is_empty:
        raise Rejected("empty_target")
    view = ag._planner_view(site.s, _base(pad), u, [part], altitude)
    planner = Planner(view, "S2")
    start = tuple(pad["position_m"][:2])
    route, swaths = [start], []
    for asset in view["assets"]:
        # Adjust the strip pitch down to an integer subdivision of this polygon.
        y = [p[1] for p in asset["polygon_xy_m"]]
        span = max(y) - min(y)
        if span <= 0:
            raise Rejected("empty_strip")
        width = 2 * altitude * math.tan(math.radians(u["camera_fov_deg"]) / 2)
        nominal = width * (1 - u["side_overlap"])
        planner.spacing = span / math.ceil(span / nominal)
        strips = planner.coverage_path(asset, route[-1])[0]
        if not strips:
            raise Rejected("scan_path")
        # The reference scenes contain no air exclusion zones. If a connector
        # detours, extract strips by their scanline position instead of assuming
        # exactly two waypoints per strip.
        yy = min(y) + planner.spacing / 2
        flown = set(zip(map(tuple, strips), map(tuple, strips[1:])))
        while yy < max(y):
            for x1, x2 in planner._scanline_segments(asset["polygon_xy_m"], yy):
                edge = ((x1, yy), (x2, yy))
                if edge in flown or edge[::-1] in flown:
                    swaths.append(LineString(edge).buffer(width / 2, cap_style=3))
            yy += planner.spacing
        route.extend(strips[1:])
    if not swaths or len(route) < 2:
        raise Rejected("empty_scan")
    coverage = target.intersection(unary_union(swaths)).area / target.area
    if coverage + 1e-8 < site.cfg["flight"]["min_coverage"]:
        raise Rejected("coverage_gate")
    back = planner.astar(route[-1], start)
    if not back:
        raise Rejected("no_return")
    z = pad["position_m"][2]
    points = planner._waypoints(route + back[1:], 0.0, u, z, z)[0]
    if not points:
        raise Rejected("terrain_path")
    xyz = np.array([[p["x_m"], p["y_m"], p["z_m"]] for p in points])
    first = int(np.argmin(np.linalg.norm(xyz[1:-1, :2] - route[1], axis=1))) + 1
    last = len(xyz) - 2 - int(np.argmin(np.linalg.norm(xyz[-2:0:-1, :2] - route[-1], axis=1)))
    if first > last or not np.all(np.isfinite(xyz)) or not np.allclose(xyz[0], xyz[-1]):
        raise Rejected("invalid_return")
    return Geometry(xyz, first, last, min(1.0, coverage), altitude, part["service_s"])


class Flights:
    """Cache only geometry and physics. Never cache launch times, deadlines or road closures."""

    def __init__(self, site, cap=None):
        self.site = site
        self.cap = cap
        self.cfg = site.cfg["flight"]
        self.geometry_cache, self.options, self.splits = {}, {}, {}

    def pieces(self, task, n):
        k = (digest(task), n)
        if k not in self.splits:
            parts = [task] if n == 1 else ag._split_task_for_energy(self.site.s, task, parts=n)
            if n > 1:
                union = ag._verify_split_union_coverage(self.site.s, task, parts)
                if len(parts) < 2 or (union["union_coverage_ratio"] or 0) < 0.99999:
                    parts = []
            self.splits[k] = parts
        return self.splits[k]

    def trace(self, pad, part, altitude):
        key = (pad["stop_id"], digest(part), altitude)
        if key not in self.geometry_cache:
            try:
                self.geometry_cache[key] = geometry(self.site, pad, part, altitude)
            except Rejected as ex:
                self.geometry_cache[key] = str(ex)
        value = self.geometry_cache[key]
        if isinstance(value, str):
            raise Rejected(value)
        return value

    def choose(self, pad, task, weather, mode):
        altitude = task.get("altitude_m", self.cfg["altitude_m"])
        key = (pad["stop_id"], digest(task), weather, mode, altitude)
        if key not in self.options:
            try:
                self.options[key] = self._choose(pad, task, weather, mode, altitude)
            except Rejected as ex:
                self.options[key] = str(ex)
        value = self.options[key]
        if isinstance(value, str):
            raise Rejected(value)
        return value

    def _choose(self, pad, task, weather, mode, altitude):
        if weather.usable(self.site.uav, self.cfg, mode) <= self.site.uav["takeoff_land_wh"]:
            raise Rejected("battery_gate")
        attempts = self.cfg["max_parts"] if self.site.cfg["switches"]["split"] else [1]
        failures = []
        for n in attempts:
            if self.cap is not None and n > self.cap:
                break
            parts = self.pieces(task, n)
            if not parts or (self.cap is not None and len(parts) > self.cap):
                continue
            try:
                flights = []
                for i, part in enumerate(parts, 1):
                    geom = self.trace(pad, part, altitude)
                    estimate = geom.estimate(self.site.uav, weather, mode, self.cfg)
                    flights.append(dict(estimate, piece=i, split_grid=n, part_id=part["task_id"]))
                return flights
            except Rejected as ex:
                failures.append(str(ex))
                if str(ex) not in ("return_reserve", "coverage_gate"):
                    raise
        raise Rejected("+".join(sorted(set(failures))) or "no_partition")
