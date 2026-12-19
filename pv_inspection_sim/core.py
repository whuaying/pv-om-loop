"""Pure-standard-library environment generation and multi-UAV planning.

Coordinates are local ENU metres. Terrain z is a local vertical datum; waypoint
z is terrain elevation plus the configured target-relative inspection altitude.
This is a task-level simulator, not a flight controller or safety certification.
"""
from __future__ import annotations

import heapq
import json
import math
import random
import copy
from typing import Any


SCHEMA_VERSION = "1.0"


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _point_segment_distance(point, a, b):
    dx,dy=b[0]-a[0],b[1]-a[1]
    denom=dx*dx+dy*dy
    if denom==0: return _distance(point,a)
    f=max(0.0,min(1.0,((point[0]-a[0])*dx+(point[1]-a[1])*dy)/denom))
    return _distance(point,(a[0]+f*dx,a[1]+f*dy))


def _segment_distance(a,b,c,d):
    if _segments_intersect(a,b,c,d): return 0.0
    return min(_point_segment_distance(a,c,d),_point_segment_distance(b,c,d),
               _point_segment_distance(c,a,b),_point_segment_distance(d,a,b))


def _inside(point: tuple[float, float], polygon: list[list[float]]) -> bool:
    x, y = point
    result = False
    for i, p in enumerate(polygon):
        q = polygon[(i + 1) % len(polygon)]
        if abs(_orientation(p,q,(x,y))) <= 1e-9 and min(p[0],q[0])-1e-9 <= x <= max(p[0],q[0])+1e-9 and min(p[1],q[1])-1e-9 <= y <= max(p[1],q[1])+1e-9:
            return True
        if (p[1] > y) != (q[1] > y) and x < (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]) + p[0]:
            result = not result
    return result


def _area(polygon: list[list[float]]) -> float:
    return abs(sum(p[0] * polygon[(i + 1) % len(polygon)][1] - polygon[(i + 1) % len(polygon)][0] * p[1]
                   for i, p in enumerate(polygon))) / 2


def _orientation(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def _segments_intersect(a, b, c, d):
    eps=1e-9
    o1,o2,o3,o4=(_orientation(a,b,c),_orientation(a,b,d),_orientation(c,d,a),_orientation(c,d,b))
    if ((o1>eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and ((o3>eps and o4 < -eps) or (o3 < -eps and o4 > eps)):
        return True
    def on_segment(p,q,r):
        return min(p[0],r[0])-eps <= q[0] <= max(p[0],r[0])+eps and min(p[1],r[1])-eps <= q[1] <= max(p[1],r[1])+eps
    return ((abs(o1)<=eps and on_segment(a,c,b)) or (abs(o2)<=eps and on_segment(a,d,b)) or
            (abs(o3)<=eps and on_segment(c,a,d)) or (abs(o4)<=eps and on_segment(c,b,d)))


def _valid_polygon(poly):
    if len(poly)<3 or any(len(p)!=2 or not all(math.isfinite(float(v)) for v in p) for p in poly): return False
    points=poly[:-1] if poly[0]==poly[-1] else poly
    cleaned=[]
    for point in points:
        if not cleaned or point!=cleaned[-1]: cleaned.append(point)
    points=cleaned
    if len(points)<3 or _area(points)<=1e-9: return False
    n=len(points)
    for i in range(n):
        a,b=points[i],points[(i+1)%n]
        for j in range(i+1,n):
            if j==i or j==(i+1)%n or i==(j+1)%n: continue
            if _segments_intersect(a,b,points[j],points[(j+1)%n]): return False
    return True


def _validate_scenario(s: dict[str, Any]) -> None:
    if s.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported scenario schema_version")
    if not isinstance(s.get("scenario_id"),str) or not s["scenario_id"]:
        raise ValueError("scenario_id must be a non-empty string")
    coordinate=s.get("coordinate_system",{})
    if coordinate.get("type") != "local_ENU_m":
        raise ValueError("coordinates must use local_ENU_m")
    origin=coordinate.get("origin")
    if origin is None:
        if coordinate.get("vertical_datum")!="local_reference":
            raise ValueError("unregistered local ENU coordinates must declare vertical_datum=local_reference")
    else:
        required=("origin_lon_deg","origin_lat_deg","origin_height_m","vertical_datum")
        if any(k not in origin for k in required) or not all(math.isfinite(float(origin[k])) for k in required[:3]):
            raise ValueError("georeferenced ENU origin requires finite longitude, latitude, height, and vertical datum")
        if not -180<=float(origin["origin_lon_deg"])<=180 or not -90<=float(origin["origin_lat_deg"])<=90 or not isinstance(origin["vertical_datum"],str) or not origin["vertical_datum"]:
            raise ValueError("invalid georeferenced ENU origin")
    terrain = s.get("terrain", {})
    rows, cols = terrain.get("elevation_m", []), terrain.get("cols")
    if not rows or len(rows)<2 or not isinstance(cols, int) or cols < 2 or any(len(r) != cols for r in rows):
        raise ValueError("terrain elevation_m must be a rectangular grid")
    if any(not math.isfinite(float(v)) for row in rows for v in row): raise ValueError("terrain elevations must be finite")
    if not math.isfinite(float(terrain.get("resolution_m", 0))) or terrain.get("resolution_m", 0) <= 0:
        raise ValueError("terrain resolution_m must be positive")
    if terrain.get("rows",len(rows))!=len(rows): raise ValueError("terrain rows metadata does not match elevation_m")
    terrain_origin=terrain.get("origin_xy_m",[0,0])
    if len(terrain_origin)!=2 or not all(math.isfinite(float(v)) for v in terrain_origin) or terrain_origin!=[0,0]:
        raise ValueError("P0 terrain grid origin_xy_m must be [0, 0] local ENU metres")
    for asset in s.get("assets", []):
        poly = asset.get("polygon_xy_m", [])
        if not _valid_polygon(poly):
            raise ValueError(f"invalid asset polygon: {asset.get('asset_id')}")
    ids = [a["asset_id"] for a in s.get("assets", [])]
    if len(ids) != len(set(ids)):
        raise ValueError("asset IDs must be unique")
    if not s.get("bases"):
        raise ValueError("at least one base is required")
    for collection_name in ("obstacles", "no_fly_zones"):
        for item in s.get(collection_name, []):
            kind=item.get("type")
            if kind=="circle":
                center=item.get("center_xy_m",[]); radius=float(item.get("radius_m",-1))
                if len(center)!=2 or not all(math.isfinite(float(v)) for v in center) or not math.isfinite(radius) or radius<0:
                    raise ValueError(f"invalid circle in {collection_name}")
            elif kind=="polygon":
                if not _valid_polygon(item.get("polygon_xy_m",[])):
                    raise ValueError(f"invalid polygon in {collection_name}")
            else:
                raise ValueError(f"unsupported constraint type in {collection_name}: {kind}")
    base_ids=[b.get("base_id") for b in s["bases"]]
    if None in base_ids or len(base_ids)!=len(set(base_ids)):
        raise ValueError("base IDs must be present and unique")
    for b in s["bases"]:
        p=b.get("position_m",[])
        if len(p)!=3 or not all(math.isfinite(float(v)) for v in p):
            raise ValueError(f"base {b.get('base_id')} position_m must be finite [x,y,z]")
        if int(b.get("capacity",1))<1 or int(b.get("capacity",1))!=float(b.get("capacity",1)) or not math.isfinite(float(b.get("turnaround_s",0))) or float(b.get("turnaround_s",0))<0 or not math.isfinite(float(b.get("slot_occupancy_s",60))) or float(b.get("slot_occupancy_s",60))<0:
            raise ValueError(f"base {b.get('base_id')} has invalid capacity/turnaround")
    uav_ids=[u.get("uav_id") for u in s.get("uavs",[])]
    if None in uav_ids or len(uav_ids)!=len(set(uav_ids)):
        raise ValueError("UAV IDs must be present and unique")
    for u in s.get("uavs",[]):
        for key in ("battery_wh","reserve_wh","cruise_speed_mps","max_climb_mps","max_descent_mps","cruise_power_w","hover_power_w","max_wind_mps"):
            if not math.isfinite(float(u.get(key,0))) or float(u.get(key,0))<0 or (key in ("cruise_speed_mps","max_climb_mps","max_descent_mps") and float(u.get(key,0))==0):
                raise ValueError(f"UAV {u.get('uav_id')} has invalid {key}")
        if u.get("base_id") not in base_ids: raise ValueError(f"UAV {u.get('uav_id')} references unknown base")
    weather=s.get("weather",{})
    if not math.isfinite(float(weather.get("wind_speed_mps",0))) or float(weather.get("wind_speed_mps",0))<0:
        raise ValueError("weather wind_speed_mps must be finite and non-negative")
    task_ids=[t.get("task_id") for t in s.get("tasks",[])]
    if None in task_ids or len(task_ids)!=len(set(task_ids)):
        raise ValueError("task IDs must be present and unique")
    for task in s.get("tasks",[]):
        for key in ("release_time_s","service_s"):
            value=float(task.get(key,0))
            if not math.isfinite(value) or value<0: raise ValueError(f"task {task['task_id']} has invalid {key}")
        if "deadline_s" in task and (not math.isfinite(float(task["deadline_s"])) or float(task["deadline_s"])<0):
            raise ValueError(f"task {task['task_id']} has invalid deadline_s")


def generate_scenario(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Generate a reproducible synthetic PV site and explicitly labelled truth."""
    c = {"seed": 42, "terrain_type": "dunes", "width_m": 240, "height_m": 180,
         "resolution_m": 10, "array_rows": 2, "array_cols": 3, "capacity_mw": 10,
         "uav_count": 3, "asset_width_m": 48, "asset_height_m": 30,
         "inspection_altitude_m": 25, "camera_fov_deg": 70, "image_width_px": 4000,
         "side_overlap": 0.25, "fault_count": 2}
    c.update(config or {})
    seed = int(c["seed"])
    rng = random.Random(seed)
    width, height, res = float(c["width_m"]), float(c["height_m"]), float(c["resolution_m"])
    if min(width, height, res) <= 0 or c["terrain_type"] not in ("flat", "dunes", "hills", "subsidence"):
        raise ValueError("invalid terrain dimensions or terrain_type")
    priority_min,priority_max=int(c.get("priority_min",1)),int(c.get("priority_max",100))
    if priority_min>priority_max: raise ValueError("priority_min must not exceed priority_max")
    cols, rows = int(math.ceil(width / res)) + 1, int(math.ceil(height / res)) + 1
    phase_x, phase_y = rng.uniform(0, 6.28), rng.uniform(0, 6.28)
    elevations = []
    for j in range(rows):
        line = []
        for i in range(cols):
            x, y = i * res, j * res
            noise = rng.uniform(-0.22, 0.22)
            if c["terrain_type"] == "flat": z = noise
            elif c["terrain_type"] == "dunes": z = 4.0 * math.sin(x / 48 + phase_x) * math.cos(y / 58 + phase_y) + noise
            elif c["terrain_type"] == "hills": z = 8.0 * math.sin(x / 90 + phase_x) * math.sin(y / 75 + phase_y) + noise
            else:
                d = math.hypot(x - width * .55, y - height * .48)
                z = 3.0 * math.sin(x / 55 + phase_x) - max(0, 9 - d * .18) + noise
            line.append(round(z, 3))
        elevations.append(line)

    ar, ac = max(1, int(c["array_rows"])), max(1, int(c["array_cols"]))
    aw, ah = float(c["asset_width_m"]), float(c["asset_height_m"])
    margin_x, margin_y = 12.0, 12.0
    gap_x = max(8.0, (width - 2 * margin_x - ac * aw) / max(1, ac - 1))
    gap_y = max(8.0, (height - 2 * margin_y - ar * ah) / max(1, ar - 1))
    assets, tasks = [], []
    for r in range(ar):
        for col in range(ac):
            x, y = margin_x + col * (aw + gap_x), margin_y + r * (ah + gap_y)
            # Small seeded edge perturbations make non-rectangular parcels without
            # making invalid/self-intersecting rings.
            cut = min(2.0, aw * .06, ah * .06) if (r + col) % 2 else 0.0
            if cut:
                ring = [[x, y], [x + aw, y], [x + aw, y + ah - cut],
                        [x + aw - cut, y + ah], [x, y + ah], [x, y]]
            else:
                ring = [[x, y], [x + aw, y], [x + aw, y + ah], [x, y + ah], [x, y]]
            aid = f"SIM-A{r * ac + col + 1:02d}"
            assets.append({"asset_id": aid, "polygon_xy_m": ring,
                           "capacity_kw": round(float(c["capacity_mw"]) * 1000 / (ar * ac), 3),
                           "asset_ids": []})
            tasks.append({"task_id": f"TASK-{aid}", "asset_ids": [aid], "type": "routine_coverage",
                          "priority": rng.randint(priority_min,priority_max), "release_time_s": 0, "deadline_s": 86400,
                          "sensor": "rgb", "service_s": 0, "completion_condition": "effective_coverage>=0.98"})
    faults = []
    for asset in rng.sample(assets, min(max(0, int(c["fault_count"])), len(assets))):
        faults.append({"fault_id": f"FAULT-{asset['asset_id']}", "asset_id": asset["asset_id"],
                       "severity": rng.choice(["warning", "major"]), "truth_only": True})
    base_count = max(1, int(c.get("base_count", 1)))
    def sample_elevation(x,y):
        fx,fy=x/res,y/res; x0,y0=int(fx),int(fy); x1,y1=min(x0+1,cols-1),min(y0+1,rows-1); dx,dy=fx-x0,fy-y0
        return ((1-dx)*(1-dy)*elevations[y0][x0]+dx*(1-dy)*elevations[y0][x1]+
                (1-dx)*dy*elevations[y1][x0]+dx*dy*elevations[y1][x1])
    bases = [{"base_id": f"B{i + 1:02d}", "position_m": [round(width * (i + 1) / (base_count + 1), 2), 4, round(sample_elevation(width * (i + 1) / (base_count + 1),4),3)],
              "available": not (i == 0 and c.get("base_unavailable", False)),
              "capacity": int(c.get("base_capacity", 1)), "turnaround_s": 720}
             for i in range(base_count)]
    uavs = [{"uav_id": f"UAV-{i + 1:02d}", "base_id": bases[i % base_count]["base_id"], "available": True,
             "sensors": ["rgb"], "cruise_speed_mps": 10.0, "max_climb_mps": 4.0, "max_descent_mps": 4.0,
             "battery_wh": float(c.get("battery_wh", 900)), "reserve_wh": float(c.get("reserve_wh", 180)),
             "cruise_power_w": 240.0, "hover_power_w": 260.0, "max_wind_mps": 12.0}
            for i in range(max(0, int(c["uav_count"]))) ]
    obstacles = []
    if c.get("obstacles", True) and width > 80 and height > 80:
        # A small surface obstacle in the gap; not a no-fly area over the PV rows.
        obstacles.append({"obstacle_id": "OBS-01", "type": "circle", "center_xy_m": [width * .5, height * .5],
                          "radius_m": 4.0, "height_m": 12.0})
    scenario = {"schema_version": SCHEMA_VERSION, "scenario_id": str(c.get("scenario_id", f"PV_SIM_{seed:03d}")),
                "data_source": "synthetic", "seed": seed,
                "coordinate_system": {"type": "local_ENU_m", "origin": None, "vertical_datum": "local_reference"},
                "terrain": {"resolution_m": res, "rows": rows, "cols": cols, "origin_xy_m": [0, 0],
                            "elevation_m": elevations, "terrain_type": c["terrain_type"]},
                "assets": assets, "obstacles": obstacles, "no_fly_zones": c.get("no_fly_zones", []),
                "roads": [{"road_id": "ROAD-01", "type": "hard_surface", "polyline_xy_m": [[0, 4], [width, 4]]}],
                "soft_ground": [], "bases": bases, "uavs": uavs, "tasks": tasks,
                "fault_ground_truth": {"data_source": "synthetic_truth_for_evaluation_only", "faults": faults},
                "weather": {"wind_speed_mps": float(c.get("wind_speed_mps", 3)),
                            "wind_direction_deg": float(c.get("wind_direction_deg", 90)), "direction_convention": "towards"},
                "assumptions": {"capacity_mw": float(c["capacity_mw"]), "capacity_area_relation": "configured geometry; no real MW-area conversion",
                                "inspection_altitude_m": float(c["inspection_altitude_m"]), "camera_fov_deg": float(c["camera_fov_deg"]),
                                "image_width_px": int(c["image_width_px"]), "side_overlap": float(c["side_overlap"]),
                                "obstacle_clearance_m": float(c.get("obstacle_clearance_m", 8)),
                                "minimum_ground_clearance_m": float(c.get("minimum_ground_clearance_m", 12))}}
    _validate_scenario(scenario)
    return scenario


class Planner:
    def __init__(self, scenario: dict[str, Any], strategy: str = "S2", assignment_hint: dict[str,str] | None = None):
        _validate_scenario(scenario)
        if strategy not in ("S0", "S1", "S2", "S4"):
            raise ValueError("strategies supported: S0, S1, S2, S4")
        self._paths = {}
        self._deadline = scenario.get("_planning_deadline")
        self.s = scenario
        self.strategy = strategy
        self.assignment_hint=assignment_hint
        t = scenario["terrain"]
        self.res, self.grid = float(t["resolution_m"]), t["elevation_m"]
        self.rows, self.cols = len(self.grid), len(self.grid[0])
        self.w, self.h = (self.cols - 1) * self.res, (self.rows - 1) * self.res
        a = scenario["assumptions"]
        self.alt = float(a["inspection_altitude_m"])
        self.time_decimals = 6 if a.get("high_precision_waypoints") else 3
        self.clearance = float(a["minimum_ground_clearance_m"])
        self.obs_clear = float(a["obstacle_clearance_m"])
        self.spacing = 2 * self.alt * math.tan(math.radians(float(a["camera_fov_deg"])) / 2) * (1 - float(a["side_overlap"]))
        fov=float(a["camera_fov_deg"])
        if self.spacing <= 0 or not 0 < fov < 180 or not 0 <= float(a["side_overlap"]) < 1:
            raise ValueError("invalid camera FOV/overlap")

    def elevation(self, x: float, y: float) -> float:
        fx, fy = max(0, min(self.cols - 1, x / self.res)), max(0, min(self.rows - 1, y / self.res))
        x0, y0 = int(fx), int(fy)
        x1, y1 = min(x0 + 1, self.cols - 1), min(y0 + 1, self.rows - 1)
        dx, dy = fx - x0, fy - y0
        return ((1-dx)*(1-dy)*self.grid[y0][x0] + dx*(1-dy)*self.grid[y0][x1] +
                (1-dx)*dy*self.grid[y1][x0] + dx*dy*self.grid[y1][x1])

    def blocked(self, x: float, y: float) -> bool:
        for z in self.s.get("no_fly_zones", []):
            if z.get("type") == "polygon" and _inside((x, y), z["polygon_xy_m"]): return True
            if z.get("type") == "circle" and _distance((x, y), tuple(z["center_xy_m"])) <= float(z["radius_m"]): return True
        for o in self.s.get("obstacles", []):
            if o.get("type") == "circle" and _distance((x, y), tuple(o["center_xy_m"])) <= float(o["radius_m"]) + self.obs_clear:
                return True
            if o.get("type") == "polygon":
                ring=o["polygon_xy_m"]
                if _inside((x,y),ring) or min(_point_segment_distance((x,y),ring[i],ring[(i+1)%len(ring)]) for i in range(len(ring)))<=self.obs_clear:
                    return True
        return False

    def _segment_blocked(self, a: tuple[float,float], b: tuple[float,float]) -> bool:
        for zone in self.s.get("no_fly_zones",[]):
            if zone.get("type")=="circle" and _point_segment_distance(tuple(zone["center_xy_m"]),a,b)<=float(zone["radius_m"]):
                return True
            if zone.get("type")=="polygon":
                ring=zone["polygon_xy_m"]
                if _inside(a,ring) or _inside(b,ring) or any(_segments_intersect(a,b,ring[i],ring[(i+1)%len(ring)]) for i in range(len(ring))):
                    return True
        for obstacle in self.s.get("obstacles",[]):
            if obstacle.get("type")=="circle" and _point_segment_distance(tuple(obstacle["center_xy_m"]),a,b)<=float(obstacle["radius_m"])+self.obs_clear:
                return True
            if obstacle.get("type")=="polygon":
                ring=obstacle["polygon_xy_m"]
                if (_inside(a,ring) or _inside(b,ring) or
                    any(_segment_distance(a,b,ring[i],ring[(i+1)%len(ring)])<=self.obs_clear for i in range(len(ring)))):
                    return True
        return False

    def _line_clear(self, a: tuple[float,float], b: tuple[float,float]) -> bool:
        # Rectangular domain is convex. Segment tests include edges and interiors.
        return (all(0 <= x <= self.w and 0 <= y <= self.h for x,y in (a,b))
                and not self._segment_blocked(a,b))

    def astar(self, start, goal):
        if self._deadline and __import__("time").monotonic() > self._deadline:
            raise TimeoutError("planning budget exhausted")
        key = (tuple(start), tuple(goal))
        if key not in self._paths:
            self._paths[key] = self._route(start, goal)
        path = self._paths[key]
        return list(path) if path else None

    def _route(self, start, goal):
        if self._line_clear(start, goal): return [start, goal]
        # Try visible grid neighbours at the two ends before a full search.
        if self._deadline:
            for origin in (start, goal):
                for dx,dy in ((1,0),(0,1),(-1,0),(0,-1)):
                    pivot = origin[0]+dx*self.res*2, origin[1]+dy*self.res*2
                    if self._line_clear(start,pivot) and self._line_clear(pivot,goal):
                        return [start,pivot,goal]
        def cell(p): return (max(0,min(self.cols-1,round(p[0]/self.res))), max(0,min(self.rows-1,round(p[1]/self.res))))
        src, dst = cell(start), cell(goal)
        if self.blocked(*start) or self.blocked(*goal): return None
        directions = [(dx,dy,math.hypot(dx,dy)) for dx,dy in [(-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)]]
        queue, came, cost = [(0.0, src)], {}, {src: 0.0}
        closed = set()
        while queue:
            if self._deadline and __import__("time").monotonic() > self._deadline:
                raise TimeoutError("planning budget exhausted")
            _, cur = heapq.heappop(queue)
            if cur in closed: continue
            closed.add(cur)
            if cur == dst: break
            for dx,dy,step in directions:
                nxt = cur[0]+dx,cur[1]+dy
                if not (0 <= nxt[0] < self.cols and 0 <= nxt[1] < self.rows): continue
                p = (nxt[0]*self.res,nxt[1]*self.res)
                if self.blocked(*p): continue
                # Reject diagonal corner cutting. The full edge check also
                # catches obstacles between cell centres.
                curp=(cur[0]*self.res,cur[1]*self.res)
                if not self._line_clear(curp,p): continue
                # S1/S2 account for terrain slope as a non-negative soft cost.
                dz = abs(self.elevation(*p)-self.elevation(cur[0]*self.res,cur[1]*self.res))
                new = cost[cur] + step*self.res + (dz*2 if self.strategy != "S0" else 0)
                if new < cost.get(nxt, math.inf):
                    cost[nxt],came[nxt]=new,cur
                    heapq.heappush(queue,(new+_distance(p,(dst[0]*self.res,dst[1]*self.res)),nxt))
        if dst not in cost: return None
        cells, cur = [dst], dst
        while cur != src: cur=came[cur]; cells.append(cur)
        cells.reverse()
        pts=[start]+[(x*self.res,y*self.res) for x,y in cells[1:-1]]+[goal]
        # Greedy string-pulling keeps A* paths short without crossing obstacles.
        smooth=[pts[0]]; i=0
        while i < len(pts)-1:
            j=len(pts)-1
            while j>i+1 and not self._line_clear(pts[i],pts[j]): j-=1
            if not self._line_clear(pts[i], pts[j]): return None
            smooth.append(pts[j]); i=j
        return smooth

    def _scanline_segments(self, poly: list[list[float]], y: float) -> list[tuple[float,float]]:
        xs=[]
        for i,p in enumerate(poly):
            q=poly[(i+1)%len(poly)]
            if (p[1] <= y < q[1]) or (q[1] <= y < p[1]): xs.append(p[0]+(y-p[1])*(q[0]-p[0])/(q[1]-p[1]))
        xs.sort()
        spans=[(xs[i],xs[i+1]) for i in range(0,len(xs)-1,2) if xs[i+1]-xs[i] > .1]
        # Subtract obstacle/no-fly intervals from each scanline.
        for o in self.s.get("obstacles", []) + self.s.get("no_fly_zones", []):
            intervals=[]
            if o.get("type") == "circle":
                cx,cy=o["center_xy_m"]; r=float(o.get("radius_m",0)) + (self.obs_clear if o in self.s.get("obstacles",[]) else 0)
                dy=y-cy
                if abs(dy)<r:
                    dx=math.sqrt(r*r-dy*dy); intervals=[(cx-dx,cx+dx)]
            elif o.get("type") == "polygon":
                ring=o["polygon_xy_m"]
                intersections=[]
                for i,p in enumerate(ring):
                    q=ring[(i+1)%len(ring)]
                    if (p[1] <= y < q[1]) or (q[1] <= y < p[1]):
                        intersections.append(p[0]+(y-p[1])*(q[0]-p[0])/(q[1]-p[1]))
                intersections.sort()
                intervals=[(intersections[i],intersections[i+1]) for i in range(0,len(intersections)-1,2)]
                if o in self.s.get("obstacles",[]):
                    r=self.obs_clear
                    intervals=[(lo-r,hi+r) for lo,hi in intervals]
                    # Include the rounded buffer around vertices and horizontal
                    # edges at scanlines just outside the polygon's y extent.
                    for vx,vy in ring:
                        dy=y-vy
                        if abs(dy)<r:
                            dx=math.sqrt(r*r-dy*dy)
                            intervals.append((vx-dx,vx+dx))
                    for i,p in enumerate(ring):
                        q=ring[(i+1)%len(ring)]
                        if abs(p[1]-q[1])<1e-9 and abs(y-p[1])<r:
                            intervals.append((min(p[0],q[0])-r,max(p[0],q[0])+r))
            for lo,hi in intervals:
                out=[]
                for a,b in spans:
                    if hi<=a or lo>=b: out.append((a,b))
                    else:
                        if lo>a: out.append((a,lo))
                        if hi<b: out.append((hi,b))
                spans=out
        return spans

    def coverage_path(self, asset: dict[str,Any], start: tuple[float,float]) -> tuple[list[tuple[float,float]]|None,float,float,float,float]:
        poly=asset["polygon_xy_m"]
        ymin,ymax=min(p[1] for p in poly),max(p[1] for p in poly)
        # Place the first and last strips close to the parcel edges. The camera
        # swath extends half a spacing on each side, so this avoids systematic
        # uncovered edge bands while allowing the final swath to overhang.
        # Only the mobile-nest adapter requests an equal, centred swath grid.
        # Other entry points keep the original edge-aligned baseline.
        centered = self.s["assumptions"].get("strip_alignment") == "centered"
        ys=[]; y=ymin+(self.spacing/2 if centered else min(.01,(ymax-ymin)/1000))
        while y<ymax:
            ys.append(y); y+=self.spacing
        if not ys: ys=[(ymin+ymax)/2]
        strips=[]
        for i,yy in enumerate(ys):
            spans=self._scanline_segments(poly,yy)
            strips.extend([((a,yy),(b,yy)) for a,b in spans])
        if not strips: return None,0.0,_area(poly),0.0,0.0
        if self.strategy=="S4":
            # Multi-start nearest-neighbour plus bounded 2-opt. Keep the
            # boustrophedon scanline order as a candidate so the heuristic can
            # never discard that simple, predictable baseline on cost alone.
            def tour_cost(sequence):
                pos=start; total=0.0; dirs=[]
                for idx in sequence:
                    opts=((_distance(pos,strips[idx][0]),0,strips[idx][0]),
                          (_distance(pos,strips[idx][1]),1,strips[idx][1]))
                    _,rev,entry=min(opts,key=lambda x:(x[0],x[1])); total+=_distance(pos,entry)+_distance(*strips[idx]);
                    pos=strips[idx][1-rev];dirs.append(rev)
                return total,dirs
            def nearest_order(initial_cursor):
                remaining=set(range(len(strips))); sequence=[]; cursor=initial_cursor
                while remaining:
                    _,idx,rev,endpoint=min(
                        ((_distance(cursor,endpoint),idx,rev,endpoint)
                         for idx in remaining for rev,endpoint in enumerate(strips[idx])),
                        key=lambda item:(item[0],item[1],item[2]))
                    sequence.append(idx); remaining.remove(idx); cursor=strips[idx][1-rev]
                return sequence

            snake=list(range(len(strips)))
            seeds=[snake, list(reversed(snake)), nearest_order(start)]
            # Starting the greedy tour at each of the four outermost strip
            # endpoints reduces dependence on a single arbitrary start choice.
            endpoint_seeds=sorted(
                ((endpoint,idx) for idx,strip in enumerate(strips) for endpoint in strip),
                key=lambda item:(item[0][1],item[0][0],item[1]))
            for endpoint,_ in (endpoint_seeds[0],endpoint_seeds[-1],
                               min(endpoint_seeds,key=lambda item:item[0][0]),
                               max(endpoint_seeds,key=lambda item:item[0][0])):
                candidate=nearest_order(endpoint)
                if candidate not in seeds: seeds.append(candidate)

            candidates=[]
            for seed_order in seeds:
                order=list(seed_order)
                if len(order)<=28:
                    improved=True;passes=0
                    while improved and passes<3:
                        improved=False;passes+=1;best,_=tour_cost(order)
                        for i in range(len(order)-1):
                            for j in range(i+1,len(order)):
                                candidate=order[:i]+list(reversed(order[i:j+1]))+order[j+1:]
                                cost,_=tour_cost(candidate)
                                if cost+1e-9<best: order,best,improved=candidate,cost,True
                else:
                    # Bounded-window 2-opt keeps kilometre-scale plans tractable.
                    s0=[st[0] for st in strips]; s1=[st[1] for st in strips]
                    def transit_cost(sequence):
                        px,py=start; total=0.0
                        for idx in sequence:
                            a0=s0[idx];a1=s1[idx]
                            d0=math.hypot(px-a0[0],py-a0[1]);d1=math.hypot(px-a1[0],py-a1[1])
                            if d0<=d1: total+=d0;px,py=a1
                            else: total+=d1;px,py=a0
                        return total
                    improved=True;passes=0;window=16;best_t=transit_cost(order)
                    while improved and passes<2:
                        improved=False;passes+=1
                        for i in range(len(order)-1):
                            for j in range(i+1,min(len(order),i+window)):
                                candidate=order[:i]+order[i:j+1][::-1]+order[j+1:]
                                cost=transit_cost(candidate)
                                if cost+1e-9<best_t: order,best_t,improved=candidate,cost,True
                cost,orientations=tour_cost(order)
                candidates.append((cost,tuple(order),orientations))
            _,order,orientations=min(candidates,key=lambda item:(item[0],item[1]))
            strips=[(strips[idx][0],strips[idx][1]) if rev==0 else (strips[idx][1],strips[idx][0])
                    for idx,rev in zip(order,orientations)]
        else:
            strips=[(a,b) if i%2==0 else (b,a) for i,(a,b) in enumerate(strips)]
        route=[start]; current=start; distance=0.0
        inspection_distance=0.0
        for entry,exitp in strips:
            conn=self.astar(current,entry)
            if conn is None: return None,0.0,_area(poly),0.0,0.0
            route.extend(conn[1:]); distance+=sum(_distance(conn[i],conn[i+1]) for i in range(len(conn)-1))
            if not self._line_clear(entry,exitp): return None,0.0,_area(poly),0.0,0.0
            route.append(exitp); strip_distance=_distance(entry,exitp);distance+=strip_distance;inspection_distance+=strip_distance;current=exitp
        return route,min(_area(poly),sum(_distance(a,b)*self.spacing for a,b in strips)),_area(poly),inspection_distance,distance-inspection_distance

    def _waypoints(self, xy: list[tuple[float,float]], t0: float, uav: dict[str,Any],
                   takeoff_z: float, landing_z: float) -> tuple[list[dict[str,float]]|None,float,float,float]:
        # Sample every segment at half-cell intervals so terrain-following and
        # clearance checks do not rely only on sparse endpoint elevations.
        sampled=[]
        for i,p in enumerate(xy):
            if i == 0:
                sampled.append(p); continue
            prev=xy[i-1]; d=_distance(prev,p); n=max(1,math.ceil(d/max(.5,self.res/2)))
            sampled.extend((prev[0]+(p[0]-prev[0])*j/n,prev[1]+(p[1]-prev[1])*j/n) for j in range(1,n+1))
        points=[]
        for p in sampled:
            if points and _distance(p,(points[-1]["x_m"],points[-1]["y_m"])) < .05: continue
            if self.blocked(*p): return None,0,0,0
            z=self.elevation(*p)+self.alt
            if z-self.elevation(*p) < self.clearance or self.blocked(*p): return None,0,0,0
            points.append({"x_m":round(p[0],3),"y_m":round(p[1],3),"z_m":round(z,3)})
        if not points: return None,0,0,0
        # Explicit ground-level takeoff and landing points. The base elevation
        # is in the same local vertical datum as the terrain raster.
        points.insert(0,{"x_m":points[0]["x_m"],"y_m":points[0]["y_m"],"z_m":round(takeoff_z,3)})
        points.append({"x_m":points[-1]["x_m"],"y_m":points[-1]["y_m"],"z_m":round(landing_z,3)})
        elapsed, climb, dist=0.0,0.0,0.0
        if points: points[0]["timestamp_s"]=round(t0,self.time_decimals)
        for i in range(1,len(points)):
            a,b=points[i-1],points[i]
            d=math.sqrt((b["x_m"]-a["x_m"])**2+(b["y_m"]-a["y_m"])**2+(b["z_m"]-a["z_m"])**2)
            dt=max(d/float(uav["cruise_speed_mps"]), max(0,b["z_m"]-a["z_m"])/float(uav["max_climb_mps"]),max(0,a["z_m"]-b["z_m"])/float(uav["max_descent_mps"]))
            if dt>0 and abs(b["z_m"]-a["z_m"])/dt > (float(uav["max_climb_mps"]) if b["z_m"]>=a["z_m"] else float(uav["max_descent_mps"]))+1e-6:
                return None,0,0,0
            elapsed+=dt; dist+=d; climb+=max(0,b["z_m"]-a["z_m"])
            b["timestamp_s"]=round(t0+elapsed,self.time_decimals)
        return points,elapsed,dist,climb

    def plan(self, plan_id: str = "PLAN-001") -> dict[str,Any]:
        bases={b["base_id"]:b for b in self.s["bases"]}
        assets={a["asset_id"]:a for a in self.s["assets"]}
        available=[u for u in self.s.get("uavs",[]) if u.get("available") and u.get("base_id") in bases and bases[u["base_id"]].get("available")]
        schedule={u["uav_id"]:0.0 for u in available}
        # A pad/base can serve only its configured number of aircraft at once.
        # P0 models this as deterministic shared-slot serialization.
        base_slots={b["base_id"]:[0.0 for _ in range(int(b.get("capacity",1)))]
                    for b in self.s["bases"] if b.get("available")}
        missions=[]; unassigned=[]
        area_total=sum(_area(a["polygon_xy_m"]) for a in assets.values())
        covered=0.0; covered_asset_ids=set(); total_distance=total_energy=0.0; makespan=0.0; violations=0
        candidate_count=0; feasible_candidate_count=0; route_fallback_count=0
        task_list=list(self.s.get("tasks",[]))
        if self.strategy == "S2": task_list.sort(key=lambda t:(-int(t.get("priority",0)),t.get("deadline_s",math.inf),t["task_id"]))
        for task in task_list:
            candidates=[]
            if not task.get("asset_ids") or any(aid not in assets for aid in task["asset_ids"]):
                unassigned.append({"task_id":task.get("task_id",""),"reason":"unknown_asset"}); continue
            for u in available:
                candidate_count+=1
                if (self.assignment_hint is not None and task["task_id"] in self.assignment_hint and
                    self.assignment_hint[task["task_id"]]!=u["uav_id"]): continue
                if task.get("sensor","rgb") not in u.get("sensors",[]): continue
                if float(self.s["weather"].get("wind_speed_mps",0))>float(u["max_wind_mps"]): continue
                base=bases[u["base_id"]]; pos=tuple(base["position_m"][:2]); all_xy=[]; cov=0.0; target=0.0; failed=False
                inspection_distance=0.0; internal_transit_distance=0.0
                task_used_fallback=False
                for aid in task["asset_ids"]:
                    route,a_cov,a_total,a_inspect,a_transit=self.coverage_path(assets[aid],pos)
                    if route is None and self.strategy=="S4":
                        # Keep baseline feasibility when the heuristic ordering
                        # creates an infeasible connector sequence.
                        route,a_cov,a_total,a_inspect,a_transit=Planner(self.s,"S2").coverage_path(assets[aid],pos)
                        if route is not None:
                            route_fallback_count+=1;task_used_fallback=True
                    if route is None: failed=True; break
                    all_xy.extend(route[1:] if all_xy else route); pos=route[-1]; cov+=a_cov; target+=a_total
                    inspection_distance+=a_inspect;internal_transit_distance+=a_transit
                if failed: continue
                back=self.astar(pos,tuple(base["position_m"][:2]))
                if back is None: continue
                planned_return_distance=sum(_distance(back[i],back[i+1]) for i in range(len(back)-1))
                all_xy.extend(back[1:])
                start=max(schedule[u["uav_id"]],min(base_slots.get(base["base_id"],[math.inf])),float(task.get("release_time_s",0)))
                if self._deadline:
                    # Conservative horizontal lower bound before dense terrain sampling.
                    metres = sum(max(0, _distance(a,b)-0.1) for a,b in zip(all_xy,all_xy[1:]))
                    minimum_wh = metres / float(u["cruise_speed_mps"]) * float(u["cruise_power_w"]) / 3600
                    if minimum_wh + float(u["reserve_wh"]) > float(u["battery_wh"]):
                        continue
                wp,flight_s,dist,climb=self._waypoints(all_xy,start,u,float(base["position_m"][2]),float(base["position_m"][2]))
                if wp is None: continue
                service=float(task.get("service_s",0)); duration=flight_s+service
                cruise_wh=float(u["cruise_power_w"])*flight_s/3600
                hover_wh=float(u["hover_power_w"])*service/3600
                climb_wh=climb*float(u.get("climb_wh_per_m",1.5)); launch_wh=float(u.get("takeoff_land_wh",15))
                energy=cruise_wh+hover_wh+climb_wh+launch_wh
                if energy+float(u["reserve_wh"])>float(u["battery_wh"]): continue
                finish=start+duration+float(base.get("turnaround_s",0))
                if finish>float(task.get("deadline_s",math.inf)): continue
                candidates.append((finish,energy,start,u,wp,duration,dist,cov,target,base,flight_s,service,
                                   inspection_distance,internal_transit_distance,planned_return_distance,task_used_fallback))
                feasible_candidate_count+=1
                candidate_count+=1
            if not candidates:
                reason="no_available_uav" if not available else "sensor_incompatible_or_weather" if not any(task.get("sensor","rgb") in u.get("sensors",[]) for u in available) else "energy_insufficient_or_no_safe_path_or_deadline"
                unassigned.append({"task_id":task["task_id"],"reason":reason}); continue
            if self.strategy=="S4":
                max_finish=max(x[0] for x in candidates) or 1.0
                max_dist=max(x[6] for x in candidates) or 1.0
                max_energy=max(x[1] for x in candidates) or 1.0
                selected=min(candidates,key=lambda x:(
                    (max(0.0,max(makespan,x[0])-makespan)/max_finish + x[6]/max_dist + x[1]/max_energy)/3,
                    x[0],x[1],x[3]["uav_id"]))
            else:
                selected=min(candidates,key=lambda x:(x[0],x[1],x[3]["uav_id"]))
            _,energy,start,u,wp,duration,dist,cov,target,base,flight_s,service,inspection_distance,internal_transit_distance,outbound_distance,task_used_fallback=selected
            # Shift candidate timestamps to actual start (candidate was planned at current start).
            mission_id=f"MISSION-{len(missions)+1:03d}"
            for p in wp: p["timestamp_s"]=round(p["timestamp_s"],self.time_decimals)
            coverage=min(1.0,cov/max(1e-9,target))
            return_distance=min(dist,max(0.0,selected[14]))
            transit_distance=max(0.0,dist-inspection_distance-return_distance)
            inspection_time=inspection_distance/float(u["cruise_speed_mps"])
            waiting_time=max(0.0,start-float(task.get("release_time_s",0)))
            climb_time=sum(max(0.0,b["z_m"]-a["z_m"])/float(u["max_climb_mps"]) for a,b in zip(wp,wp[1:]))
            missions.append({"mission_id":mission_id,"uav_id":u["uav_id"],"base_id":base["base_id"],
                             "task_ids":[task["task_id"]],"asset_ids":task["asset_ids"],"waypoints":wp,
                             "start_time_s":round(start,3),"estimated_duration_s":round(duration,3),"service_s":round(service,3),
                             "estimated_energy_wh":round(energy,3),"estimated_distance_m":round(dist,3),
                             "inspection_distance_m":round(inspection_distance,3),
                             "transit_distance_m":round(transit_distance,3),
                             "return_distance_m":round(return_distance,3),
                             "inspection_time_s":round(inspection_time,3),"waiting_time_s":round(waiting_time,3),
                              "climb_time_s":round(climb_time,3),"sorties":1,
                              "route_strategy_used":"S2_fallback" if task_used_fallback else self.strategy,
                             "planned_coverage":round(coverage,5),"status":"planned"})
            # The shared base serializes launch/landing operations; aircraft can
            # fly concurrently. Each UAV still waits for its own turnaround.
            schedule[u["uav_id"]]=start+duration+float(base.get("turnaround_s",0))
            # Reserve shared pad capacity through the modeled launch/landing
            # operation. Capacity >1 is represented by deterministic slots.
            slot_s=max(1.0,float(base.get("slot_occupancy_s",60)))
            slots=base_slots[base["base_id"]]
            slot_index=min(range(len(slots)),key=lambda i:(slots[i],i))
            slots[slot_index]=start+flight_s+service+slot_s
            for aid in task["asset_ids"]:
                if aid not in covered_asset_ids:
                    covered+=_area(assets[aid]["polygon_xy_m"])*coverage
                    covered_asset_ids.add(aid)
            total_distance+=dist; total_energy+=energy; makespan=max(makespan,start+duration)
        effective=min(1.0,covered/max(1e-9,area_total))
        status="partial" if unassigned else "feasible"
        result={"schema_version":SCHEMA_VERSION,"scenario_id":self.s["scenario_id"],"plan_id":plan_id,"plan_version":1,
                "data_source":"simulation","strategy":self.strategy,"coordinate_system":"local_ENU_m","plan_status":status,
                "fleet":{"uav_count":len(available),"base_count":len([b for b in self.s["bases"] if b.get("available")])},
                "missions":missions,"unassigned_tasks":unassigned,
                 "metrics":{"effective_coverage":round(effective,5),"makespan_s":round(makespan,3),
                            "total_distance_m":round(total_distance,3),"estimated_energy_wh":round(total_energy,3),
                            "safety_violations":violations,"task_count":len(task_list),"assigned_task_count":len(missions),
                             "unassigned_task_count":len(unassigned),"coverage_area_m2":round(covered,3),"target_area_m2":round(area_total,3),
                             "candidate_count":candidate_count,"feasible_candidate_count":feasible_candidate_count,
                             "route_fallback_count":route_fallback_count,
                             "fallback_mission_count":sum(m["route_strategy_used"]=="S2_fallback" for m in missions)},
                "warnings":["任务级仿真，不是实机飞行许可或安全认证","有效覆盖为扫描带面积代理；不代表真实成像/缺陷检出率"]}
        result["metrics"]["safety_violations"]=simulate(self.s,result)["metrics"]["simulation_hard_constraint_violations"]
        result["uav_metrics"]=_per_uav_metrics(self.s,result)
        if result["metrics"]["safety_violations"]:
            result["plan_status"]="infeasible"
            result["warnings"].append("独立执行器在计划轨迹中检测到硬约束违规")
        return result


def _per_uav_metrics(scenario,plan):
    uavs={u["uav_id"]:u for u in scenario.get("uavs",[])}
    output=[]
    for uid,uav in sorted(uavs.items()):
        missions=[m for m in plan.get("missions",[]) if m.get("uav_id")==uid]
        ids=[tid for m in missions for tid in m.get("task_ids",[])]
        energy=sum(float(m.get("estimated_energy_wh",0)) for m in missions)
        output.append({"uav_id":uid,"task_count":len(ids),
            "inspection_distance_m":round(sum(float(m.get("inspection_distance_m",0)) for m in missions),3),
            "transit_distance_m":round(sum(float(m.get("transit_distance_m",0)) for m in missions),3),
            "return_distance_m":round(sum(float(m.get("return_distance_m",0)) for m in missions),3),
            "total_distance_m":round(sum(float(m.get("estimated_distance_m",0)) for m in missions),3),
            "inspection_time_s":round(sum(float(m.get("inspection_time_s",0)) for m in missions),3),
            "waiting_time_s":round(sum(float(m.get("waiting_time_s",0)) for m in missions),3),
            "climb_time_s":round(sum(float(m.get("climb_time_s",0)) for m in missions),3),
            "makespan_s":round(max((float(m["start_time_s"])+float(m["estimated_duration_s"]) for m in missions),default=0.0),3),
            "energy_wh":round(energy,3),"sorties":len(missions),
            "battery_utilization":round(energy/max(1e-9,float(uav["battery_wh"])*max(1,len(missions))),5),
            "completed_tasks":ids})
    return output


def simulate(scenario: dict[str,Any], plan: dict[str,Any]) -> dict[str,Any]:
    """Replay planned sorties as deterministic waypoint-time task-level events."""
    _validate_scenario(scenario)
    checker=Planner(scenario)
    uavs={u["uav_id"]:u for u in scenario.get("uavs",[])}
    bases={b["base_id"]:b for b in scenario.get("bases",[])}
    events=[]; completed=0; timestamp_violations=0; safety_violations=0; energy=0.0; last=0.0
    seen_tasks=set()
    scenario_task_ids={t["task_id"] for t in scenario.get("tasks",[])}
    for m in plan.get("missions",[]):
        pts=m.get("waypoints",[])
        if not pts:
            safety_violations+=1
            continue
        uav=uavs.get(m.get("uav_id")); base=bases.get(m.get("base_id"))
        if not uav or not base or not uav.get("available") or not base.get("available"):
            safety_violations+=1
            continue
        mission_violations=0
        malformed=False
        prev=-math.inf
        for idx,p in enumerate(pts):
            if not all(math.isfinite(float(p[k])) for k in ("x_m","y_m","z_m","timestamp_s")):
                safety_violations+=1; mission_violations+=1
                malformed=True
                break
            if p["timestamp_s"]<=prev: timestamp_violations+=1; mission_violations+=1
            prev=p["timestamp_s"]
            if not (0<=p["x_m"]<=checker.w and 0<=p["y_m"]<=checker.h):
                safety_violations+=1; mission_violations+=1
            ground=checker.elevation(p["x_m"],p["y_m"])
            is_ground_endpoint=idx==0 or idx==len(pts)-1
            if (not is_ground_endpoint and p["z_m"]-ground+1e-6<checker.clearance) or checker.blocked(p["x_m"],p["y_m"]):
                safety_violations+=1; mission_violations+=1
        if malformed:
            continue
        base_position=base["position_m"]
        for endpoint in (pts[0],pts[-1]):
            if (_distance((endpoint["x_m"],endpoint["y_m"]),(base_position[0],base_position[1]))>1e-3 or
                abs(endpoint["z_m"]-base_position[2])>1e-3):
                safety_violations+=1; mission_violations+=1
        # Check every segment, not just its endpoints. The first/last vertical
        # takeoff and landing segments are allowed to approach the ground.
        for idx,(a,b) in enumerate(zip(pts,pts[1:])):
            d=math.sqrt((b["x_m"]-a["x_m"])**2+(b["y_m"]-a["y_m"])**2+(b["z_m"]-a["z_m"])**2)
            dt=float(b["timestamp_s"])-float(a["timestamp_s"])
            if dt<=0 or _distance((a["x_m"],a["y_m"]),(b["x_m"],b["y_m"]))>float(uav["cruise_speed_mps"])*dt+1e-2 or max(0.0,b["z_m"]-a["z_m"])>float(uav["max_climb_mps"])*dt+1e-2 or max(0.0,a["z_m"]-b["z_m"])>float(uav["max_descent_mps"])*dt+1e-2:
                safety_violations+=1; mission_violations+=1
            if checker._segment_blocked((a["x_m"],a["y_m"]),(b["x_m"],b["y_m"])):
                safety_violations+=1; mission_violations+=1
            n=max(1,math.ceil(d/max(.5,checker.res/2)))
            for j in range(1,n):
                f=j/n; x=a["x_m"]+f*(b["x_m"]-a["x_m"]); y=a["y_m"]+f*(b["y_m"]-a["y_m"]); z=a["z_m"]+f*(b["z_m"]-a["z_m"])
                if idx>0 and idx<len(pts)-2 and z-checker.elevation(x,y)+1e-6<checker.clearance:
                    safety_violations+=1; mission_violations+=1; break
        # Recompute duration, distance, climb and energy from the executed
        # waypoint trace. Plan estimates are metadata and cannot hide a breach.
        distance=0.0; climb=0.0; flight_s=0.0
        for a,b in zip(pts,pts[1:]):
            d=math.sqrt((b["x_m"]-a["x_m"])**2+(b["y_m"]-a["y_m"])**2+(b["z_m"]-a["z_m"])**2)
            distance+=d; climb+=max(0.0,b["z_m"]-a["z_m"])
            flight_s+=max(0.0,b["timestamp_s"]-a["timestamp_s"])
        service=float(m.get("service_s",0.0))
        # An explicitly modelled stationary inspection replaces the separate
        # service interval. Charge hover power once, never subtract transit.
        in_trace = 0.0
        if m.get("service_in_trace"):
            for a,b in zip(pts[1:-2],pts[2:-1]):
                if b.get("action")=="inspect_hold" and all(a[k]==b[k] for k in ("x_m","y_m","z_m")):
                    in_trace+=b["timestamp_s"]-a["timestamp_s"]
            if abs(in_trace-service)>.002:
                safety_violations+=1; mission_violations+=1
            flight_s-=in_trace
        actual_energy=(float(uav["cruise_power_w"])*flight_s/3600.0+
                       float(uav["hover_power_w"])*service/3600.0+
                       climb*float(uav.get("climb_wh_per_m",1.5))+
                       float(uav.get("takeoff_land_wh",15.0)))
        if actual_energy+float(uav["reserve_wh"])>float(uav["battery_wh"])+1e-6:
            safety_violations+=1; mission_violations+=1
        for tid in m.get("task_ids",[]):
            if tid in seen_tasks or tid not in scenario_task_ids: safety_violations+=1; mission_violations+=1
            seen_tasks.add(tid)
        start=pts[0]["timestamp_s"]; end=pts[-1]["timestamp_s"]
        events.append({"timestamp_s":round(start,3),"event":"takeoff","uav_id":m["uav_id"],"mission_id":m["mission_id"]})
        completed_time=end+service-in_trace
        if mission_violations == 0:
            completed+=1
            events.append({"timestamp_s":round(end,3),"event":"inspection_complete","uav_id":m["uav_id"],"mission_id":m["mission_id"]})
            events.append({"timestamp_s":round(completed_time,3),"event":"mission_complete","uav_id":m["uav_id"],"mission_id":m["mission_id"],"asset_ids":m["asset_ids"]})
        else:
            events.append({"timestamp_s":round(completed_time,3),"event":"mission_failed","uav_id":m["uav_id"],"mission_id":m["mission_id"],"violation_count":mission_violations})
        energy+=actual_energy; last=max(last,completed_time)
    events.sort(key=lambda e:(e["timestamp_s"],e["uav_id"],e["event"]))
    return {"schema_version":SCHEMA_VERSION,"scenario_id":scenario["scenario_id"],"plan_id":plan.get("plan_id"),
            "data_source":"simulation","events":events,"metrics":{"completed_missions":completed,
            "makespan_s":round(last,3),"estimated_energy_wh":round(energy,3),"timestamp_violations":timestamp_violations,
            "executed_task_count":len(seen_tasks),"unexecuted_task_ids":sorted(scenario_task_ids-seen_tasks),
            "simulation_hard_constraint_violations":safety_violations}}


def optimize_fleet(scenario: dict[str,Any], counts: list[int] | None = None, strategy: str = "S2") -> dict[str,Any]:
    """Evaluate fleet-size candidates using the exact same planner/model."""
    counts=sorted(set(counts or [1,2,4,6,8]))
    rows=[]
    for count in counts:
        if count<0: raise ValueError("fleet counts cannot be negative")
        candidate=copy.deepcopy(scenario)
        candidate["uavs"]=[dict(u, uav_id=f"UAV-{i+1:02d}") for i,u in enumerate((scenario.get("uavs",[])[:count]))]
        if count>len(scenario.get("uavs",[])) and scenario.get("uavs"):
            template=scenario["uavs"][0]
            candidate["uavs"].extend(dict(template,uav_id=f"UAV-{i+1:02d}") for i in range(len(candidate["uavs"]),count))
        plan=Planner(candidate,strategy).plan(f"FLEET-{count}")
        m=plan["metrics"]
        rows.append({"uav_count":count,"plan_status":plan["plan_status"],"effective_coverage":m["effective_coverage"],
                     "makespan_s":m["makespan_s"],"total_distance_m":m["total_distance_m"],
                     "estimated_energy_wh":m["estimated_energy_wh"],"unassigned_task_count":m["unassigned_task_count"]})
    feasible=[r for r in rows if r["plan_status"]=="feasible"]
    return {"schema_version":SCHEMA_VERSION,"scenario_id":scenario["scenario_id"],"data_source":"simulation",
            "strategy":strategy,"candidates":rows,"lowest_count_feasible":min(feasible,key=lambda r:r["uav_count"]) if feasible else None,
             "warning":"fleet-size screening only; no approved equipment purchase, cost model, or field performance claim"}


def _objective(plan, normalizers):
    m=plan["metrics"]
    return (m["makespan_s"]/normalizers[0]+m["total_distance_m"]/normalizers[1]+
            m["estimated_energy_wh"]/normalizers[2])/3


def optimize_joint(scenario: dict[str,Any], *, strategy="S4", max_iterations=2):
    """Bounded relocate/swap search over S4 route-aware feasible assignments.

    Each asset task remains atomic and is one sortie; every proposed assignment
    is fully replanned and replayed before acceptance. This is deliberately
    bounded, not an exact MILP solver.
    """
    if strategy!="S4": raise ValueError("joint optimizer requires strategy S4")
    base=Planner(scenario,"S4").plan("S4-INITIAL")
    norm=(max(1.0,base["metrics"]["makespan_s"]),max(1.0,base["metrics"]["total_distance_m"]),
          max(1.0,base["metrics"]["estimated_energy_wh"]))
    current=base;current_obj=_objective(current,norm)
    unassigned_ids={x["task_id"] for x in current.get("unassigned_tasks",[])}
    history=[{"iteration":0,"operation":"initial","objective":round(current_obj,8),
              "makespan_s":current["metrics"]["makespan_s"],"total_distance_m":current["metrics"]["total_distance_m"],
              "estimated_energy_wh":current["metrics"]["estimated_energy_wh"],"accepted":True}]
    uav_ids=[u["uav_id"] for u in scenario.get("uavs",[]) if u.get("available")]
    tasks=[t["task_id"] for t in scenario.get("tasks",[])]
    if len(tasks)>40:
        # Keep the heuristic search predictable at large scale. Full assignment
        # search is deferred; S4 route-aware greedy initialization still runs.
        current["optimization"]={"objective":"mean(normalized makespan,total distance,estimated energy)",
            "normalizers":{"makespan_s":norm[0],"total_distance_m":norm[1],"estimated_energy_wh":norm[2]},
            "initial_objective":round(current_obj,8),"final_objective":round(current_obj,8),"iterations":[],
            "method":"bounded relocation/swap skipped because task count exceeds 40; S4 route ordering retained",
            "search_skipped_reason":"assignment search task cap 40"}
        return current
    for iteration in range(1,max(0,int(max_iterations))+1):
        assignment={tid:m["uav_id"] for m in current["missions"] for tid in m["task_ids"]}
        proposals=[]
        for tid in tasks:
            source=assignment.get(tid)
            if source is None: continue
            for target in uav_ids:
                if target!=source: proposals.append(("relocate",tid,target,None))
        assigned=[tid for tid in tasks if tid in assignment]
        for i,a in enumerate(assigned):
            for b in assigned[i+1:]:
                if assignment[a]!=assignment[b]: proposals.append(("swap",a,assignment[b],b))
        if len(proposals)>240:
            proposals=proposals[:240]
        best=None
        for operation,a,target,b in proposals:
            hint=dict(assignment)
            for tid in unassigned_ids: hint.pop(tid,None)
            if operation=="relocate": hint[a]=target
            else: hint[a],hint[b]=hint[b],hint[a]
            candidate=Planner(scenario,"S4",assignment_hint=hint).plan(f"S4-I{iteration}-{operation}-{a}")
            replay=simulate(scenario,candidate)
            # Do not accept a candidate that changes the represented task set,
            # duplicates assignments, violates execution constraints, or adds
            # unassigned tasks relative to the current incumbent.
            ids=[tid for m in candidate["missions"] for tid in m["task_ids"]]
            if (len(ids)!=len(set(ids)) or replay["metrics"]["simulation_hard_constraint_violations"] or
                candidate["plan_status"]!=current["plan_status"] or
                candidate["metrics"]["unassigned_task_count"]>current["metrics"]["unassigned_task_count"] or
                {x["task_id"] for x in candidate["unassigned_tasks"]}!=unassigned_ids):
                history.append({"iteration":iteration,"operation":operation,"task_a":a,"task_b":b,
                                "accepted":False,"reason":"hard_constraint_or_completion_regression"})
                continue
            value=_objective(candidate,norm)
            if value+1e-9<current_obj and (best is None or value<best[0]): best=(value,candidate,operation,a,b)
        if best is None: break
        value,candidate,operation,a,b=best
        current,current_obj=candidate,value
        history.append({"iteration":iteration,"operation":operation,"task_a":a,"task_b":b,
                        "objective":round(value,8),"makespan_s":current["metrics"]["makespan_s"],
                        "total_distance_m":current["metrics"]["total_distance_m"],
                        "estimated_energy_wh":current["metrics"]["estimated_energy_wh"],"accepted":True})
    current["plan_id"]="S4-JOINT";current["optimization"]={"objective":"mean(normalized makespan,total distance,estimated energy)",
        "normalizers":{"makespan_s":norm[0],"total_distance_m":norm[1],"estimated_energy_wh":norm[2]},
        "initial_objective":round(history[0]["objective"],8),"final_objective":round(current_obj,8),
        "iterations":history,"method":"bounded relocation/swap over greedy feasible assignments; S4 nearest-neighbour + 2-opt strip routing"}
    return current


def replan(scenario: dict[str,Any], previous_plan: dict[str,Any], event: dict[str,Any],
           strategy: str | None = None) -> dict[str,Any]:
    """Replan unfinished tasks after a discrete event at a mission boundary.

    Completed task IDs must be supplied in ``event.completed_task_ids``. This
    P1 first cut assumes all active aircraft have returned to their bases at the
    event boundary; it does not reconstruct in-flight positions or trajectories.
    """
    _validate_scenario(scenario)
    updated=copy.deepcopy(scenario)
    event_type=event.get("type")
    event_time=float(event.get("timestamp_s",0))
    if not math.isfinite(event_time) or event_time<0:
        raise ValueError("event timestamp_s must be finite and non-negative")
    completed_ids=set(event.get("completed_task_ids",[]))
    known={t["task_id"] for t in updated["tasks"]}
    if not completed_ids<=known:
        raise ValueError("completed_task_ids contains unknown task")
    previously_assigned={tid for mission in previous_plan.get("missions",[]) for tid in mission.get("task_ids",[])}
    if not completed_ids<=previously_assigned:
        raise ValueError("completed_task_ids must reference tasks assigned in previous_plan")

    if event_type=="new_alarm":
        asset_id=event.get("asset_id")
        if asset_id not in {a["asset_id"] for a in updated["assets"]}:
            raise ValueError("new_alarm references unknown asset_id")
        task_id=str(event.get("task_id",f"RECHECK-{asset_id}-{int(event_time)}"))
        if task_id in known:
            raise ValueError("new_alarm task_id already exists")
        updated["tasks"].append({"task_id":task_id,"asset_ids":[asset_id],"type":"anomaly_recheck",
                                 "priority":int(event.get("priority",100)),"release_time_s":event_time,
                                 "deadline_s":float(event.get("deadline_s",event_time+86400)),
                                 "sensor":str(event.get("sensor","rgb")),"service_s":float(event.get("service_s",0)),
                                 "completion_condition":"alarm_recheck"})
    elif event_type=="uav_unavailable":
        uav_id=event.get("uav_id")
        uav=next((u for u in updated["uavs"] if u["uav_id"]==uav_id),None)
        if uav is None: raise ValueError("uav_unavailable references unknown uav_id")
        uav["available"]=False
    elif event_type=="low_battery":
        uav_id=event.get("uav_id")
        uav=next((u for u in updated["uavs"] if u["uav_id"]==uav_id),None)
        remaining=float(event.get("remaining_energy_wh",-1))
        if uav is None or not math.isfinite(remaining) or remaining<0:
            raise ValueError("low_battery requires a known uav_id and non-negative remaining_energy_wh")
        uav["battery_wh"]=remaining
    elif event_type=="weather_changed":
        speed=float(event.get("wind_speed_mps",-1))
        if not math.isfinite(speed) or speed<0: raise ValueError("wind_speed_mps must be finite and non-negative")
        updated["weather"]["wind_speed_mps"]=speed
    elif event_type=="base_unavailable":
        base_id=event.get("base_id")
        base=next((b for b in updated["bases"] if b["base_id"]==base_id),None)
        if base is None: raise ValueError("base_unavailable references unknown base_id")
        base["available"]=False
    elif event_type=="no_fly_zone_updated":
        zone=event.get("zone")
        if not isinstance(zone,dict) or zone.get("type") not in ("circle","polygon"):
            raise ValueError("no_fly_zone_updated requires a circle or polygon zone")
        updated["no_fly_zones"].append(copy.deepcopy(zone))
    else:
        raise ValueError(f"unsupported replan event type: {event_type}")

    remaining=[copy.deepcopy(t) for t in updated["tasks"] if t["task_id"] not in completed_ids]
    for task in remaining:
        task["release_time_s"]=max(event_time,float(task.get("release_time_s",0)))
    updated["tasks"]=remaining
    next_version=int(previous_plan.get("plan_version",1))+1
    plan=Planner(updated,strategy or previous_plan.get("strategy","S2")).plan(
        f"{previous_plan.get('plan_id','PLAN')}-V{next_version}")
    # Planner's native plan schema starts at v1. Preserve monotonic versioning
    # and explicitly report the frozen completed work separately.
    plan["plan_version"]=next_version
    plan["replan_event"]={"type":event_type,"timestamp_s":event_time}
    plan["completed_task_ids"]=sorted(completed_ids)
    plan["completed_missions"]=[copy.deepcopy(m) for m in previous_plan.get("missions",[])
                                if completed_ids.intersection(m.get("task_ids",[]))]
    plan["remaining_task_ids"]=[t["task_id"] for t in remaining]
    plan["assumptions"]=(["重规划事件位于架次/任务边界；活动无人机视为已返回原基地"]+
                          list(plan.get("assumptions",[])))
    return plan


def benchmark(config: dict[str,Any] | None = None) -> dict[str,Any]:
    """Run a compact repeatable terrain/strategy comparison from explicit config."""
    c={"seeds":[11,22,33],"terrain_types":["flat","dunes","hills","subsidence"],
       "strategies":["S0","S1","S2"],"scenario_config":{"width_m":240,"height_m":180,"resolution_m":10,
       "array_rows":2,"array_cols":3,"capacity_mw":10,"uav_count":3}}
    if config: c.update(config)
    rows=[]
    for terrain_type in c["terrain_types"]:
        for seed in c["seeds"]:
            scenario=generate_scenario(dict(c["scenario_config"],terrain_type=terrain_type,seed=seed))
            for strategy in c["strategies"]:
                plan=Planner(scenario,strategy).plan(f"{terrain_type}-{seed}-{strategy}")
                row={"terrain_type":terrain_type,"seed":seed,"strategy":strategy,**plan["metrics"],
                     "plan_status":plan["plan_status"]}
                rows.append(row)
    return {"schema_version":SCHEMA_VERSION,"data_source":"synthetic_simulation","rows":rows,
            "config":{"seeds":c["seeds"],"terrain_types":c["terrain_types"],"strategies":c["strategies"],
                      "scenario_config":c["scenario_config"]},
            "warning":"synthetic task-level model results; not measured AI recall, field cost, or real flight evidence"}


def dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
