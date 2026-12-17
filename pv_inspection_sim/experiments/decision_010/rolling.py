"""Event-triggered suffix replanning for a single resource, with explicit manual holds."""

from __future__ import annotations

import math

from .dispatch import Roads, Weather, summary
from .flight import Rejected
from .layers import Policy
from .site import digest


def replan(engine, old, event, tasks=None):
    site, kind, at = engine.site, event["type"], event["at_s"]
    tasks = list([*site.tasks, *old.get("added_alerts", [])] if tasks is None else tasks)
    if old["site"] != site.key or old["contract"] != digest(tasks):
        raise ValueError("event and plan do not match")
    if not math.isfinite(at) or at < old.get("event_s", 0):
        raise ValueError("invalid event time")
    if old.get("finish_s") is not None and at > old["finish_s"]:
        raise ValueError("event after tour closure, open a new planning window")
    if old["state"] not in ("planned", "partial"):
        raise ValueError("manual intervention required")
    if not site.cfg["switches"]["rolling"]:
        return {"plan": old, "effect": "disabled", "preserved": len(old["visits"]), "unchanged": True}
    visits = old["visits"]
    completed = [v for v in visits if v["end_s"] <= at]
    current = next((v for v in visits if v["start_s"] < at < v["end_s"]), None)
    airborne = (
        next((a for a in current["sorties"] if a["launch_s"] <= at < a["land_s"]), None) if current else None
    )
    keep = len(completed) + int(current is not None)
    hold, resume, mode = None, at, "suffix"
    weather = Weather(**old["weather"])
    blocked = set(old.get("blocked_roads", []))

    if visits and at >= visits[-1]["ready_s"] and old.get("finish_s") and at < old["finish_s"]:
        hold = "vehicle_location_confirmation"
    if kind == "new_alarm":
        alert = event["task"]
        if alert["release_time_s"] != at or alert["alarm_level"] not in ("L1", "L2"):
            raise ValueError("alarm release or level mismatch")
        tasks.append(alert)
    elif kind == "road_closed":
        rid = event["road_id"]
        if rid not in site.roads:
            raise ValueError("unknown closure")
        blocked.add(rid)
        if (
            current
            and at < current["start_s"] + current["road"]["travel_s"]
            and rid in current["road"]["road_ids"]
        ):
            hold = "vehicle_location_confirmation"
        affected = [i for i, v in enumerate(visits) if i >= keep and rid in v["road"]["road_ids"]]
        if not affected and rid not in (old["home"] or {}).get("road_ids", []):
            if not hold:
                return {
                    "plan": {
                        **old,
                        "blocked_roads": sorted(blocked),
                        "event_s": at,
                        "version": old.get("version", 1) + 1,
                    },
                    "effect": "no_route_impact",
                    "preserved": len(visits),
                    "unchanged": True,
                }
        keep = affected[0] if affected else len(visits)
    elif kind in ("weather_changed", "energy_shortage"):
        changed = Weather(**{**old["weather"], **event["update"]})
        try:
            changed.gate(site.uav)
            if airborne:
                original_task = next(t for t in tasks if t["task_id"] == current["task_id"])
                piece = engine.flights.pieces(original_task, airborne["split_grid"])[airborne["piece"] - 1]
                track = engine.flights.trace(site.pads[current["stop"]], piece, airborne["altitude_m"])
                try:
                    updated = track.estimate(site.uav, changed, "directional", engine.flights.cfg)
                    if updated["air_s"] > airborne["air_s"] + 1e-6:
                        hold = "airborne_timing_unconfirmed"
                except Rejected:
                    hold = "airborne_energy_unconfirmed"
        except Rejected:
            if airborne:
                hold = "weather_emergency"
        # An ongoing multi-piece job cannot silently launch additional pieces under stale conditions.
        if current and not hold and (not airborne or at < current["sorties"][-1]["launch_s"]):
            hold = "verify_remaining_pieces"
        if "cleared_s" in event:
            resume = event["cleared_s"]
            if not math.isfinite(resume) or resume <= at:
                raise ValueError("invalid release of hold")
            mode = "pause_then_resume"
        else:
            weather = changed
    elif kind == "return_interrupted":
        if not airborne or at < airborne["land_s"] - airborne["return_s"]:
            raise ValueError("no return leg at event")
        hold = "return_unconfirmed"
    else:
        raise ValueError("unhandled event")

    if hold:
        done = {v["task_id"] for v in completed}
        held = {
            "site": site.key,
            "strategy": old["strategy"],
            "mode": old["mode"],
            "contract": digest(tasks),
            "weather": vars(weather),
            "state": "manual_hold",
            "tasks": [t["task_id"] for t in tasks],
            "visits": completed,
            "home": None,
            "finish_s": None,
            "simulation_only": True,
            "unserved": [
                {"task_id": t["task_id"], "level": t["alarm_level"], "reason": hold}
                for t in tasks
                if t["task_id"] not in done
            ],
        }
        held["interruption"] = {
            "task_id": current["task_id"] if current else None,
            "started_piece": airborne["piece"] if airborne else None,
            "completed_legs": [a for a in current["sorties"] if a["land_s"] <= at] if current else [],
            "at_s": at,
            "reason": hold,
            "return_confirmed": False,
        }
        plan, keep, mode = held, len(completed), hold
    else:
        roads = Roads(site, blocked, Policy(site))
        plan = engine.plan(
            old["strategy"], old["mode"], weather, tasks=tasks, roads=roads, prefix=visits[:keep], now=resume
        )
    plan.update(version=old.get("version", 1) + 1, event_s=at, blocked_roads=sorted(blocked))
    known = {t["task_id"] for t in site.tasks}
    plan["added_alerts"] = [t for t in tasks if t["task_id"] not in known]
    invariant = digest(visits[:keep]) == digest(plan["visits"][:keep])
    if not invariant:
        raise RuntimeError("frozen prefix was changed")
    return {
        "plan": plan,
        "effect": mode,
        "preserved": keep,
        "unchanged": invariant,
        "already_finished": len(completed),
        "active_preserved": bool(current and not hold),
        "old_prefix_hash": digest(visits[:keep]),
        "new_prefix_hash": digest(plan["visits"][:keep]),
    }


def rolling_runs(engine):
    site = engine.site
    opt = site.cfg["events"]
    original = engine.plan("nearest")
    visits = original["visits"]
    if len(visits) < 3:
        yield {
            "experiment": 21,
            "site": site.key,
            "event": "setup",
            "effect": "insufficient_baseline",
            **summary(original),
        }, {"plan": original, "effect": "insufficient_baseline", "unchanged": True}
        return
    current = visits[1]
    a = current["sorties"][0]
    mid = (a["launch_s"] + a["land_s"]) / 2
    alarm = dict(
        next(t for t in site.tasks if t["alarm_level"] == "L2"),
        task_id=f"SYN-L1-{site.key}",
        alarm_level="L1",
        priority=100,
        release_time_s=mid,
        deadline_s=mid + opt["new_alarm_sla_s"],
        alarm_id="SYN-ALERT",
        alarm_ids=["SYN-ALERT"],
        alarm_evidence=[],
        alarm_kinds=["synthetic"],
    )
    next_road = next((r for v in visits[2:] for r in v["road"]["road_ids"]), None)
    used = {r for v in visits for r in v["road"]["road_ids"]} | set(original["home"]["road_ids"])
    unused = sorted(set(site.roads) - used)
    at = current["ready_s"]
    events = [
        {"type": "new_alarm", "at_s": mid, "task": alarm},
        {
            "type": "weather_changed",
            "at_s": at,
            "update": {"wind_mps": opt["wind_mps"]},
            "cleared_s": at + opt["restore_after_s"],
        },
        {"type": "return_interrupted", "at_s": a["land_s"] - a["return_s"] / 2},
        {"type": "energy_shortage", "at_s": at, "update": {"soc": opt["energy_soc"]}},
    ]
    if next_road:
        events.append({"type": "road_closed", "at_s": mid, "road_id": next_road})
    alternative = site.cfg["map"]["synthetic_exclusion_on"][site.key]
    if alternative != next_road and alternative in used:
        events.append({"type": "road_closed", "at_s": mid, "road_id": alternative})
    if unused:
        events.append({"type": "road_closed", "at_s": mid, "road_id": unused[0]})
    for event in events:
        result = replan(engine, original, event)
        meta = {
            "experiment": 21,
            "event": event["type"],
            "road": event.get("road_id", ""),
            "at_s": event["at_s"],
            "effect": result["effect"],
            "prefix": result["preserved"],
            "unchanged": result["unchanged"],
        }
        yield {**meta, **summary(result["plan"])}, {"event": event, "before_hash": digest(original), **result}
