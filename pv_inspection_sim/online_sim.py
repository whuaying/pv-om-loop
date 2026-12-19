"""P0.2 online simulation adapter.

This is a deterministic, local adapter around the existing planner. It keeps the
007 replay path untouched and exposes an explicit clock, event log, frozen history,
and safe degradation result for online mode.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from .core import Planner, replan
from .environment.coverage import (CameraModel, CameraPose, _validate_polygon,
                                   evaluate_coverage, frustum_ground_polygon)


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
    completed_task_ids: list = field(default_factory=list)
    events: list = field(default_factory=list)

    def start(self, plan_id="ONLINE-PLAN-V1"):
        self.plan = Planner(copy.deepcopy(self.scenario), self.strategy).plan(plan_id)
        self.plan["mode"] = "online_sim"
        return copy.deepcopy(self.plan)

    def apply_event(self, event: dict):
        if self.plan is None:
            self.start()
        event = copy.deepcopy(event)
        try:
            event["timestamp_s"] = float(event.get("timestamp_s", self.clock.timestamp_s))
        except (TypeError, ValueError) as exc:
            raise ValueError("event timestamp_s must be finite") from exc
        if not math.isfinite(event["timestamp_s"]):
            raise ValueError("event timestamp_s must be finite")
        if event["timestamp_s"] < self.clock.timestamp_s:
            raise ValueError("simulation clock cannot move backwards")
        raw_completed = event.get("completed_task_ids", [])
        if not isinstance(raw_completed, (list, tuple)):
            raise ValueError("completed_task_ids must be a list")
        completed = list(raw_completed)
        if len(completed) != len(set(completed)):
            raise ValueError("completed_task_ids must not contain duplicates")
        previously_completed = set(self.completed_task_ids)
        newly_completed = sorted(set(completed) - previously_completed)
        if not set(completed).issubset({task["task_id"] for task in self.scenario.get("tasks", [])} |
                                      {event.get("task_id")}):
            raise ValueError("completed_task_ids contains unknown task")
        if self.plan is None:
            raise ValueError("simulation plan is unavailable")
        assigned_before = {tid for mission in self.plan.get("missions", []) for tid in mission.get("task_ids", [])}
        assigned_before.update(previously_completed)
        if not set(newly_completed).issubset(assigned_before):
            raise ValueError("completed_task_ids must reference a task assigned in the current simulation")
        original_type = event.get("type")
        normalized = self._normalize_event(event)
        self.clock.advance_to(event["timestamp_s"])
        completed = newly_completed
        self.frozen_missions.extend(copy.deepcopy(m) for m in self.plan.get("missions", [])
                                     if set(m.get("task_ids", [])) & (set(completed) - previously_completed))
        active_scenario = copy.deepcopy(self.scenario)
        active_scenario["tasks"] = [task for task in active_scenario.get("tasks", [])
                                     if task["task_id"] not in previously_completed]
        next_plan = replan(active_scenario, self.plan, normalized, self.strategy)
        next_plan["mode"] = "online_sim"
        all_completed = sorted(previously_completed | set(completed))
        next_plan["completed_task_ids"] = all_completed
        next_plan["frozen_history"] = copy.deepcopy(self.frozen_missions)
        assigned_after = {tid for mission in next_plan.get("missions", [])
                          for tid in mission.get("task_ids", [])}
        known_after = {task.get("task_id") for task in self.scenario.get("tasks", [])
                       if task.get("task_id") not in set(all_completed)}
        if original_type == "urgent_task" and event.get("task_id"):
            known_after.add(event["task_id"])
        # The planner does not expose a return reserve in every strategy. Keep
        # this field numeric and traceable by falling back to the mission energy
        # reserve that is available in the current plan.
        metrics = next_plan.get("metrics", {})
        margin = metrics.get("min_return_margin_wh")
        if margin is None:
            margin = metrics.get("min_return_reserve_margin_wh")
        if margin is None:
            battery_by_id = {u.get("uav_id"): float(u.get("battery_wh", 0.0)) -
                             float(u.get("reserve_wh", 0.0)) for u in self.scenario.get("uavs", [])}
            if original_type == "energy_shortage" and event.get("uav_id") in battery_by_id:
                reserve = next((float(u.get("reserve_wh", 0.0)) for u in self.scenario.get("uavs", [])
                                if u.get("uav_id") == event["uav_id"]), 0.0)
                battery_by_id[event["uav_id"]] = float(event.get("remaining_energy_wh", 0.0)) - reserve
            margins = [battery_by_id.get(u.get("uav_id"), 0.0) - float(u.get("energy_wh", 0.0))
                       for u in next_plan.get("uav_metrics", [])]
            margin = min(margins) if margins else 0.0
        margin = float(margin or 0.0)
        task_status = {tid: "frozen" for tid in previously_completed}
        task_status.update({tid: "completed" for tid in completed})
        task_status.update({tid: "replanned" for tid in assigned_after if tid not in all_completed})
        task_status.update({tid: "deferred" for tid in known_after
                            if tid not in assigned_after})
        next_plan["event_diff"] = {
            "plan_version": next_plan["plan_version"],
            "path": "replanned_suffix_only",
            "energy_margin_wh": margin,
            "task_status": task_status,
            "frozen_task_ids": all_completed,
            "change_reason": original_type,
        }
        low_energy = (original_type == "energy_shortage" and
                      float(event.get("remaining_energy_wh", 0.0)) < 256.0)
        extreme_wind = (original_type == "wind_shift" and
                        float(event.get("wind_speed_mps", 0.0)) >= 18.0)
        if next_plan.get("plan_status") == "infeasible" or low_energy or extreme_wind:
            next_plan["safe_degradation"] = {"active": True, "action": "hold_and_request_human_review",
                                                "fake_trajectory_rendered": False,
                                                "reason": ("insufficient_return_energy" if low_energy else
                                                           "extreme_wind" if extreme_wind else
                                                           "planner_infeasible"),
                                                "human_review_required": True}
        self.plan = next_plan
        self.completed_task_ids = all_completed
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
        elif event.get("type") == "wind_shift":
            event["type"] = "weather_changed"
        return event


def multiwaypoint_coverage(panel_polygon, waypoints, camera: CameraModel, *, grid=40,
                           occluded_fraction=0.0, max_reshoot_tasks=12):
    """Evaluate union coverage on a deterministic panel grid.

    The grid gives a reproducible overlap estimate without claiming pixel-level
    photogrammetry. Waypoints are ENU x/y/z where z is panel-relative height.
    """
    if isinstance(grid, bool) or not isinstance(grid, int) or grid < 1:
        raise ValueError("grid must be a positive integer")
    if isinstance(max_reshoot_tasks, bool) or not isinstance(max_reshoot_tasks, int) or max_reshoot_tasks < 0:
        raise ValueError("max_reshoot_tasks must be a non-negative integer")
    if not math.isfinite(float(occluded_fraction)) or not 0 <= occluded_fraction <= 1:
        raise ValueError("occluded_fraction must be between 0 and 1")
    _validate_polygon(panel_polygon)
    if not waypoints:
        return {"geometric_coverage": 0.0, "effective_observation_coverage": 0.0,
                "overlap_rate": 0.0, "missed_or_low_quality_zones": 1.0,
                "grid_samples": 0,
                "re_shoot_tasks": (["RESHOOT-EMPTY"] if max_reshoot_tasks else [])}
    xs=[p[0] for p in panel_polygon]; ys=[p[1] for p in panel_polygon]
    minx,maxx,miny,maxy=min(xs),max(xs),min(ys),max(ys)
    if maxx - minx <= 0 or maxy - miny <= 0 or grid < 2:
        raise ValueError("panel_polygon and grid must produce interior coverage samples")
    points=[]
    for iy in range(grid):
        for ix in range(grid):
            x=minx+(ix+.5)*(maxx-minx)/grid; y=miny+(iy+.5)*(maxy-miny)/grid
            if _point_in_polygon((x,y),panel_polygon): points.append((x,y))
    frustums=[]
    for wp in waypoints:
        pose=(CameraPose(wp["x_m"],wp["y_m"],wp["z_m"],wp.get("yaw_deg",0),
                         wp.get("pitch_from_nadir_deg",0),wp.get("roll_deg",0))
              if isinstance(wp,dict) else CameraPose(wp[0],wp[1],wp[2]))
        result = evaluate_coverage(panel_polygon, camera, pose, occluded_fraction=occluded_fraction)
        quality_factor = result["quality_factor"]
        frustums.append((frustum_ground_polygon(camera,pose),
                          quality_factor))
    hits=[]; quality=[]; uncovered=[]
    for x,y in points:
        count=0; best=0.0
        for footprint,quality_factor in frustums:
            if footprint and _point_in_polygon((x,y),footprint): count+=1; best=max(best,quality_factor)
        hits.append(count); quality.append(best)
        if best < .98: uncovered.append((x,y,best))
    total=len(points)
    if not total:
        raise ValueError("panel_polygon and grid must produce interior coverage samples")
    covered=sum(h>0 for h in hits); effective=sum(q>=.98 for q in quality)
    overlap=sum(max(0,h-1) for h in hits)/max(1,sum(h for h in hits))
    missed=1-effective/max(1,total)
    out={"geometric_coverage":covered/max(1,total),"effective_observation_coverage":effective/max(1,total),
         "overlap_rate":overlap,"missed_or_low_quality_zones":missed,
         "waypoint_count":len(waypoints),"grid_samples":total,
         "simulation_assumption":not camera.calibrated}
    # Group missed grid points into a small number of deterministic directional
    # reshoot targets. Coordinates are local ENU metres and remain simulation-only.
    if uncovered and max_reshoot_tasks:
        cells={}
        cell_w=max((maxx-minx)/8,1.0); cell_h=max((maxy-miny)/8,1.0)
        for x,y,q in uncovered:
            key=(int((x-minx)/cell_w),int((y-miny)/cell_h))
            row=cells.setdefault(key,[0.0,0.0,0,0.0])
            row[0]+=x; row[1]+=y; row[2]+=1; row[3]+=q
        ranked=sorted(cells.items(),key=lambda kv:(-kv[1][2],kv[0]))[:max_reshoot_tasks]
        out["re_shoot_tasks"]=[{"task_id":f"RESHOOT-{i:02d}","x_m":round(v[0]/v[2],2),
            "y_m":round(v[1]/v[2],2),"priority":max(1,100-i*5),
            "missed_grid_samples":v[2],"reason":"low_or_missing_observation"}
            for i,(_,v) in enumerate(ranked,1)]
    else: out["re_shoot_tasks"]=[]
    return out
