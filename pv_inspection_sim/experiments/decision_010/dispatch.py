"""Single-pad, one-UAV reference scheduling with explicit feasibility and score traces."""

from __future__ import annotations

from collections import Counter
import math
from typing import Protocol

from .flight import Flights, Rejected, Weather
from pv_inspection_sim.airground.model import distance
from .site import Roads, digest
from .layers import Policy


class CandidateSelector(Protocol):
    """Extension point for a later ALNS solver. Only validated candidates are eligible."""

    def __call__(self, candidates: list[dict]) -> int: ...


def greedy(candidates):
    return min(
        range(len(candidates)),
        key=lambda i: (candidates[i]["score"], candidates[i]["end_s"], candidates[i]["stop"]),
    )


def effective(site, strategy, mode):
    flags = site.cfg["switches"]
    if strategy not in ("fixed", "nearest", "joint"):
        raise ValueError("unknown dispatch strategy")
    if strategy == "joint" and not flags["joint"]:
        strategy = "nearest"
    if not flags["wind"]:
        mode = "calm"
    return strategy, mode


def priority(t):
    return (t["alarm_level"] != "L1", t["deadline_s"], -t["priority"], t["task_id"])


def eligibility(t):
    if t["alarm_level"] == "L3":
        return "rideshare_only"
    if t["alarm_level"] not in ("L1", "L2", "L0"):
        return "unknown_alarm_level"
    return None


class Dispatch:
    def __init__(self, site, cap=None):
        self.site = site
        self.flights = Flights(site, cap)

    def _visit(self, roads, weather, mode, mobile, task, pad, node, now):
        site = self.site
        if not roads.pad_ok(pad):
            raise Rejected("parking_or_exclusion")
        route = roads.route(node, pad["node"])
        if route is None or roads.route(pad["node"], site.home) is None:
            raise Rejected("road_or_return_blocked")
        start = max(now, task["release_time_s"])
        deploy = site.vehicle["deploy_s"] if mobile else 0.0
        recover = site.vehicle["recover_s"] if mobile else 0.0
        launch = start + route["travel_s"] + deploy
        if launch >= task["deadline_s"]:
            raise Rejected("late_before_launch")
        service = self.flights.choose(pad, task, weather, mode)
        turn = site.vehicle["battery_turnaround_s"]
        sorties = []
        for leg in service:
            land = launch + leg["air_s"]
            if land > task["deadline_s"]:
                raise Rejected("deadline")
            sorties.append({**leg, "launch_s": launch, "land_s": land})
            launch = land + turn
        return {
            "task_id": task["task_id"],
            "level": task["alarm_level"],
            "stop": pad["stop_id"],
            "node": pad["node"],
            "road": route,
            "start_s": start,
            "end_s": land,
            "ready_s": launch + recover,
            "deadline_s": task["deadline_s"],
            "release_s": task["release_time_s"],
            "air_m": sum(a["air_m"] for a in sorties),
            "flight_wh": sum(a["flight_wh"] for a in sorties),
            "min_margin_wh": min(a["margin_wh"] for a in sorties),
            "sorties": sorties,
        }

    def _score(self, v, remaining, roads, weather, mode):
        site, w = self.site, self.site.cfg["joint"]
        pad = site.pads[v["stop"]]
        # Marginal detour includes the change in cost to get the vehicle back home.
        r = v["road"]
        before = roads.route(r["node_ids"][0], site.home)
        after = roads.route(v["node"], site.home)
        km = (r["distance_m"] + after["distance_m"] - before["distance_m"]) / 1000
        extra = []
        for t in remaining:
            if eligibility(t) or distance(pad["position_m"], site.center(t)) > w["nearby_m"]:
                continue
            try:
                self._visit(roads, weather, mode, True, t, pad, v["node"], v["ready_s"])
                extra.append(t["task_id"])
            except Rejected:
                continue
        pad_s = roads.policy.pad_penalty(v["stop"]) if roads.policy else 0.0
        ratio = (v["end_s"] - v["release_s"]) / (v["deadline_s"] - v["release_s"])
        components = {
            "drive": w["drive_per_km"] * km,
            "air": w["flight_per_km"] * v["air_m"] / 1000,
            "time": w["finish_per_h"] * (v["end_s"] - v["start_s"]) / 3600,
            "risk": w["finish_per_h"] * (r["risk_penalty_s"] + r["slope_penalty_s"] + pad_s) / 3600,
            "deadline": w["deadline"] * ratio,
            "battery": w["battery"] * max(a["flight_wh"] / a["budget_wh"] for a in v["sorties"]),
            "coverage": -w["additional_target_credit"] * len(extra),
        }
        v.update(score=sum(components.values()), components=components, other_possible_task_ids=extra)

    def select(self, strategy, mode, roads, weather, task, rest, node, now, selector):
        pads = [self.site.depot] if strategy == "fixed" else list(self.site.pads.values())
        pads.sort(key=lambda p: (distance(p["position_m"], self.site.center(task)), p["stop_id"]))
        feasible, rejected = [], Counter()
        for p in pads:
            try:
                v = self._visit(roads, weather, mode, strategy != "fixed", task, p, node, now)
                if strategy != "joint":
                    v.update(rejected=dict(rejected))
                    return v
                self._score(v, rest, roads, weather, mode)
                feasible.append(v)
            except Rejected as ex:
                rejected[str(ex)] += 1
        if not feasible:
            raise Rejected("|".join(sorted(rejected)) or "no_candidate")
        winner = feasible[selector(feasible)]
        winner.update(
            rejected=dict(rejected),
            alternatives=[
                {
                    "stop": v["stop"],
                    "score": v["score"],
                    "end_s": v["end_s"],
                    "min_margin_wh": v["min_margin_wh"],
                }
                for v in feasible
                if v is not winner
            ],
        )
        return winner

    def plan(
        self,
        strategy="joint",
        mode="directional",
        weather=None,
        *,
        tasks=None,
        roads=None,
        prefix=(),
        now=0.0,
        selector: CandidateSelector = greedy,
        business=None,
    ):
        site = self.site
        strategy, mode = effective(site, strategy, mode)
        weather = weather or Weather(**site.cfg["weather"])
        roads = roads or Roads(site, policy=Policy(site))
        jobs = list(site.tasks if tasks is None else tasks)
        if not math.isfinite(now) or now < 0:
            raise ValueError("invalid simulation time")
        if any(
            not 0 <= t["release_time_s"] < t["deadline_s"]
            or t["service_s"] < 0
            or not all(math.isfinite(t[f]) for f in ("deadline_s", "release_time_s", "service_s"))
            for t in jobs
        ):
            raise ValueError("invalid task timing")
        ids = [t["task_id"] for t in jobs]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate task_id")
        visits, refused = list(prefix), []
        finished = {v["task_id"] for v in visits}
        if not finished <= set(ids) or len(finished) != len(visits):
            raise ValueError("inconsistent frozen prefix")
        queue = [t for t in jobs if t["task_id"] not in finished]
        node = visits[-1]["node"] if visits else site.home
        now = max(now, visits[-1]["ready_s"] if visits else 0.0)
        while queue:
            now = max(now, min(t["release_time_s"] for t in queue))
            released = [t for t in queue if t["release_time_s"] <= now]
            ranking = (lambda t: business.rank(t, now)) if business else priority
            task = min(
                released,
                key=lambda t: (
                    t["alarm_level"] != "L1",
                    t["deadline_s"] if t["alarm_level"] == "L1" else 0.0,
                    ranking(t),
                ),
            )
            queue.remove(task)
            try:
                reason = eligibility(task)
                if reason:
                    raise Rejected(reason)
                visit = self.select(strategy, mode, roads, weather, task, queue, node, now, selector)
                if task["alarm_level"] != "L1":
                    urgent = [t["release_time_s"] for t in queue if t["alarm_level"] == "L1"]
                    if urgent and min(urgent) < visit["ready_s"]:
                        queue.append(task)
                        now = min(urgent)
                        continue
                visits.append(visit)
                node, now = visit["node"], visit["ready_s"]
            except Rejected as ex:
                refused.append({"task_id": task["task_id"], "level": task["alarm_level"], "reason": str(ex)})
        home = roads.route(node, site.home)
        return {
            "site": site.key,
            "strategy": strategy,
            "mode": mode,
            "weather": vars(weather),
            "contract": digest(jobs),
            "tasks": ids,
            "visits": visits,
            "unserved": refused,
            "home": home,
            "state": "return_blocked" if home is None else "partial" if refused else "planned",
            "finish_s": now + home["travel_s"] if home else None,
            "simulation_only": True,
        }


def summary(plan):
    visits = plan["visits"]
    legs = [leg for v in visits for leg in v["sorties"]]
    routes = [v["road"] for v in visits] + ([plan["home"]] if plan["home"] else [])
    n = len(plan["tasks"])
    return {
        "site": plan["site"],
        "strategy": plan["strategy"],
        "model": plan["mode"],
        "contract": plan["contract"],
        "status": plan["state"],
        "requested": n,
        "planned": len(visits),
        "l1_unserved": sum(t["level"] == "L1" for t in plan["unserved"]),
        "sorties": len(legs),
        "split_parents": sum(len(v["sorties"]) > 1 for v in visits),
        "vehicle_m": sum(r["distance_m"] for r in routes),
        "low_confidence_m": sum(r["low_confidence_m"] for r in routes),
        "peak_deg": max((r["peak_deg"] for r in routes), default=None),
        "air_m": sum(v["air_m"] for v in visits),
        "flight_wh": sum(v["flight_wh"] for v in visits),
        "finish_s": plan["finish_s"],
        "min_margin_wh": min((a["margin_wh"] for a in legs), default=None),
        "min_coverage_proxy": min((a["coverage_proxy"] for a in legs), default=None),
        "max_response_s": max((v["end_s"] - v["release_s"] for v in visits), default=None),
        "unserved": ";".join(t["task_id"] + "=" + t["reason"] for t in plan["unserved"]),
    }
