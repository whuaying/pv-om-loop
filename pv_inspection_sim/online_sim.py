"""P0.2 online simulation adapter.

This is a deterministic, local adapter around the existing planner. It keeps the
007 replay path untouched and exposes an explicit clock, event log, frozen history,
and safe degradation result for online mode.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .core import Planner, replan
from .environment.coverage import CameraModel, CameraPose, evaluate_coverage


def _point_in_polygon(point, polygon):
    x, y = point; inside = False
    for i, a in enumerate(polygon):
        b = polygon[(i + 1) % len(polygon)]
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside


@dataclass
class SimulationClock:
    timestamp_s: float = 0.0
    def advance_to(self, timestamp_s: float):
        if timestamp_s < self.timestamp_s:
            raise ValueError("simulation clock cannot move backwards")
        self.timestamp_s = float(timestamp_s)
        return self.timestamp_s


@dataclass
class OnlineSimulation:
    scenario: dict
    strategy: str = "S2"
    clock: SimulationClock = field(default_factory=SimulationClock)
    plan: dict | None = None
    frozen_missions: list = field(default_factory=list)
    events: list = field(default_factory=list)

    def start(self, plan_id="ONLINE-PLAN-V1"):
        self.plan = Planner(copy.deepcopy(self.scenario), self.strategy).plan(plan_id)
        self.plan["mode"] = "online_sim"
        return copy.deepcopy(self.plan)

    def apply_event(self, event: dict):
        if self.plan is None:
            self.start()
        event = copy.deepcopy(event)
        event["timestamp_s"] = float(event.get("timestamp_s", self.clock.timestamp_s))
        self.clock.advance_to(event["timestamp_s"])
        completed = list(event.get("completed_task_ids", []))
        self.frozen_missions.extend(copy.deepcopy(m) for m in self.plan.get("missions", [])
                                     if set(m.get("task_ids", [])) & set(completed))
        original_type = event.get("type")
        normalized = self._normalize_event(event)
        next_plan = replan(self.scenario, self.plan, normalized, self.strategy)
        next_plan["mode"] = "online_sim"
        next_plan["frozen_history"] = copy.deepcopy(self.frozen_missions)
        next_plan["event_diff"] = {
            "plan_version": next_plan["plan_version"],
            "path": "replanned_suffix_only",
            "energy_margin_wh": next_plan.get("metrics", {}).get("min_return_margin_wh"),
            "task_status": {t: "completed" for t in completed},
            "change_reason": original_type,
        }
        if next_plan.get("plan_status") == "infeasible":
            next_plan["safe_degradation"] = {"active": True, "action": "hold_and_request_human_review",
                                                "fake_trajectory_rendered": False}
        self.plan = next_plan
        self.events.append({"event": event, "plan_version": next_plan["plan_version"]})
        return copy.deepcopy(next_plan)

    @staticmethod
    def _normalize_event(event):
        if event.get("type") == "road_closure":
            if not isinstance(event.get("zone"), dict):
                raise ValueError("road_closure requires a polygon or circle zone")
            event["type"] = "no_fly_zone_updated"
        elif event.get("type") == "energy_shortage":
            event["type"] = "low_battery"
        elif event.get("type") == "urgent_task":
            event["type"] = "new_alarm"
        return event


def multiwaypoint_coverage(panel_polygon, waypoints, camera: CameraModel, *, grid=40):
    """Evaluate union coverage on a deterministic panel grid.

    The grid gives a reproducible overlap estimate without claiming pixel-level
    photogrammetry. Waypoints are ENU x/y/z where z is panel-relative height.
    """
    if not waypoints:
        return {"geometric_coverage": 0.0, "effective_observation_coverage": 0.0,
                "overlap_rate": 0.0, "missed_or_low_quality_zones": 1.0, "re_shoot_tasks": ["RESHOOT-EMPTY"]}
    xs=[p[0] for p in panel_polygon]; ys=[p[1] for p in panel_polygon]
    minx,maxx,miny,maxy=min(xs),max(xs),min(ys),max(ys)
    points=[]
    for iy in range(grid):
        for ix in range(grid):
            x=minx+(ix+.5)*(maxx-minx)/grid; y=miny+(iy+.5)*(maxy-miny)/grid
            if _point_in_polygon((x,y),panel_polygon): points.append((x,y))
    hits=[]; quality=[]
    for x,y in points:
        count=0; best=0.0
        for wp in waypoints:
            if isinstance(wp, dict):
                pose=CameraPose(wp["x_m"],wp["y_m"],wp["z_m"],wp.get("yaw_deg",0),wp.get("pitch_from_nadir_deg",0),wp.get("roll_deg",0))
            else:
                pose=CameraPose(wp[0],wp[1],wp[2])
            result=evaluate_coverage(panel_polygon,camera,pose)
            if _point_in_polygon((x,y),result["frustum_ground_polygon"]): count+=1; best=max(best,result["quality_factor"])
        hits.append(count); quality.append(best)
    total=len(points); covered=sum(h>0 for h in hits); effective=sum(q>=.98 for q in quality)
    overlap=sum(max(0,h-1) for h in hits)/max(1,sum(h for h in hits))
    missed=1-covered/max(1,total)
    out={"geometric_coverage":covered/max(1,total),"effective_observation_coverage":effective/max(1,total),
         "overlap_rate":overlap,"missed_or_low_quality_zones":missed,
         "waypoint_count":len(waypoints),"grid_samples":total,
         "simulation_assumption":not camera.calibrated}
    out["re_shoot_tasks"] = ["RESHOOT-COVERAGE-LOW"] if out["effective_observation_coverage"] < .98 else []
    return out
