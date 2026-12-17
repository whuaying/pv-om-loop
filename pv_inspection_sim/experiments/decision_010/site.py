"""Read-only adapters for the 007/008 scene and existing terrain planner."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from pv_inspection_sim.airground import airground as ag
from pv_inspection_sim.airground import build_kubuqi_airground
from pv_inspection_sim.airground.model import shortest_terrain_route

ROOT = Path(__file__).resolve().parents[2]
SITES = {"007": "kubuqi_real_station_config.json", "008": "kubuqi_south_config.json"}
CONFIG = Path(__file__).with_name("config.json")


def digest(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def config(path=CONFIG):
    c = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if c["schema"] != "010.1" or c["evidence"] != "simulation_only":
        raise ValueError("010 only accepts simulation inputs")
    if not c["sites"] or not set(c["sites"]) <= SITES.keys():
        raise ValueError("unknown reference site")
    if any(type(v) is not bool for v in [*c["experiments"].values(), *c["switches"].values()]):
        raise ValueError("expected boolean switches")
    if not all(math.isfinite(x) and x >= 0 for x in c["joint"].values()):
        raise ValueError("negative or nonfinite score parameter")
    f, r = c["flight"], c["road"]
    parts = f["max_parts"]
    if (
        not parts
        or parts[0] != 1
        or sorted(set(parts)) != parts
        or any(type(n) is not int or n > 32 for n in parts)
    ):
        raise ValueError("invalid split sequence")
    if not (
        0 < f["min_coverage"] <= 1
        and 0 < f["fixed_factor"] <= 1
        and 0 <= f["cold_loss_per_c"] <= 1
        and 0 < c["observation"]["pixels"]
        and f["min_groundspeed_mps"] > 0
        and r["vehicle_mps"] >= 0.5
        and 0 <= r["peak_deg"] <= 10
        and 0 <= r["park_deg"] <= 4
    ):
        raise ValueError("invalid resource or terrain limits")
    if (
        len(set(c["sites"])) != len(c["sites"])
        or not set(c["experiments"]) <= {str(i) for i in range(17, 23)}
        or any(x["pixels"] <= 0 or x["max_gsd_cm_px"] <= 0 for x in c["business"]["quality"].values())
        or c["business"]["operator_redeployment"] != "per_parent"
        or c["map"]["exclusion_half_m"] <= 0
        or not c["map"]["penalty_s_per_m"]
        or f["ablation_limit"] < 1
        or c["events"]["restore_after_s"] <= 0
    ):
        raise ValueError("invalid experiment or quality parameters")
    digest(c)  # reject NaN and infinity even in optional configuration sections
    return c


class Site:
    def __init__(self, key, cfg):
        self.key, self.cfg = key, cfg
        self.source = ROOT / "configs" / SITES[key]
        self.s = s = build_kubuqi_airground(ROOT / "data", site_config_path=self.source)
        self.uav = next(u for u in s["uavs"] if u.get("carrier_id") and u["available"])
        self.vehicle = next(
            v for v in s["vehicles"] if v["vehicle_id"] == self.uav["carrier_id"] and v["available"]
        )
        self.nodes = s["road_graph"]["nodes"]
        self.home = s["depot"]["node"]
        self.depot = {**s["depot"], "stop_id": s["depot"]["facility_id"]}
        self.pads = {p["stop_id"]: p for p in [self.depot, *s["stops"]]}
        self.limits = {
            **s.get("terrain_constraints", {}),
            "enable_slope_routing": True,
            "max_traversable_slope_deg": cfg["road"]["peak_deg"],
            "max_parking_slope_deg": cfg["road"]["park_deg"],
        }
        screening = dict(s["site_config"]["screening"])
        screening["irradiance_min"] = screening.pop("irradiance_min_w_m2")
        self.screen = ag.screen_alarms(s["telemetry"], **screening)
        self.tasks, self.ground, self.deferred = ag.build_tasks(
            s,
            self.screen,
            screened=True,
            use_string_cluster_recheck=True,
            max_scan_age_days=s["site_config"]["site"]["scan_due_threshold_days"],
        )
        self.target = {t["task_id"]: self.center(t) for t in self.tasks}
        self.roads = {r["road_id"]: r for r in s["roads"]}
        # Preserve edge identity (including parallel roads) through the original hard filters.
        self.edges = {}
        for rid, road in self.roads.items():
            if road.get("blocked"):
                continue
            self.edges[rid] = ag._graph({**s, "roads": [road]}, terrain_constraints=self.limits)

    def center(self, task):
        return task.get("target_center_xy_m") or ag.scenario_asset(self.s, task["asset_ids"][0])["center_xy_m"]

    def parking_ok(self, pad):
        return (
            pad.get("node") in self.nodes
            and not pad.get("blocked")
            and ag._stop_is_parking_compliant(self.s, pad, self.limits["max_parking_slope_deg"])
        )

    def terrain_z(self, x, y):
        return ag._elevation(self.s, x, y)


class Roads:
    """Cost may contain penalties. Travel and elapsed seconds never include them."""

    def __init__(self, site, blocked=(), policy=None):
        self.site, self.policy = site, policy
        self.speed = min(site.vehicle["speed_mps"], site.cfg["road"]["vehicle_mps"])
        self.blocked = set(blocked)
        if self.blocked - site.roads.keys():
            raise ValueError("unknown road in closure")
        self.graph, self.lookup, self.cache = {}, {}, {}
        for rid, outgoing in site.edges.items():
            if rid in self.blocked or policy and not policy.allowed("road", rid):
                continue
            for a, links in outgoing.items():
                for b, length, speed, cls, source in links:
                    if policy and policy.excluded(site.nodes[a], site.nodes[b]):
                        continue
                    meta = dict(source)
                    risk = policy.road_penalty(rid, length) if policy else 0
                    meta["slope_penalty_s"] += risk
                    dt = length * meta["derate_time_factor"] / min(self.speed, max(0.5, speed))
                    entry = (dt + meta["slope_penalty_s"], rid, length, risk)
                    if (a, b) not in self.lookup or entry < self.lookup[a, b]:
                        self.lookup[a, b] = entry
                    self.graph.setdefault(a, []).append((b, length, speed, cls, meta))

    def pad_ok(self, pad):
        return self.site.parking_ok(pad) and (
            not self.policy
            or (self.policy.allowed("pad", pad["stop_id"]) and not self.policy.excluded(pad["position_m"][:2]))
        )

    def route(self, a, b):
        if a not in self.site.nodes or b not in self.site.nodes:
            return None
        if (a, b) not in self.cache:
            r = shortest_terrain_route(self.graph, a, b, default_speed_mps=self.speed)
            if r is not None:
                nodes = r["node_ids"]
                links = [self.lookup[x, y] for x, y in zip(nodes, nodes[1:])]
                risk = sum(t[3] for t in links)
                low = sum(t[2] for t in links if self.policy and self.policy.low(t[1]))
                r = {
                    "node_ids": nodes,
                    "road_ids": [t[1] for t in links],
                    "distance_m": r["distance_m"],
                    "travel_s": r["travel_s"],
                    "peak_deg": r["peak_slope_deg"],
                    "slope_penalty_s": max(0.0, r["slope_penalty_s"] - risk),
                    "risk_penalty_s": risk,
                    "low_confidence_m": low,
                }
            self.cache[a, b] = r
        return self.cache[a, b]
