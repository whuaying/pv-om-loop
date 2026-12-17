"""Synthetic four-stage observation and non-executable work-order routing."""

from __future__ import annotations

import math

from shapely.geometry import box
from shapely.ops import unary_union

from .dispatch import summary
from .site import ag


def optics(site, case):
    c, u = site.cfg["observation"], site.uav
    risk, conf = case["risk"], case["confidence"]
    if not (
        0 <= risk <= 1
        and 0 <= conf <= 1
        and c["pixels"] > 0
        and c["min_defect_px"] > 0
        and case["defect_m"] > 0
        and case["max_gsd_cm_px"] > 0
    ):
        raise ValueError("invalid observation requirement")
    factor = 2 * math.tan(math.radians(u["camera_fov_deg"]) / 2)
    limit = min(case["defect_m"] / c["min_defect_px"], case["max_gsd_cm_px"] / 100)
    h = min(c["max_altitude_m"], c["pixels"] * limit / factor)
    # More uncertain, high-risk observations use additional image-scale margin.
    h *= 1 - 0.12 * risk * (1 - conf)
    if not site.cfg["switches"]["active"]:
        h = site.cfg["flight"]["altitude_m"]
    gsd = h * factor / c["pixels"]
    ok = site.s["assumptions"]["minimum_ground_clearance_m"] <= h and gsd <= limit + 1e-9
    return {
        "altitude_m": h,
        "gsd_cm_px": gsd * 100,
        "limit_cm_px": limit * 100,
        "max_spacing_m": h * factor * (1 - u["side_overlap"]),
        "priority": round(50 + 30 * risk + 15 * (1 - conf)),
        "allowed": ok,
    }


def draft(site, asset_id, kind, confidence, *, closed=False):
    c = site.cfg["observation"]
    if closed:
        channel = "post_repair_check"
    elif confidence < c["low_confidence"] or kind == "unresolved":
        channel = "human_review"
    elif kind == "soiling":
        channel = "area_cleaning_advice"
    else:
        channel = "repair_order"
    return {
        "schema": "010.draft.1",
        "channel": channel,
        "asset_id": asset_id,
        "site": site.key,
        "status": "human_approval_required",
        "source": "synthetic",
        "inverter_id": None,
        "component_id": None,
        "dispatchable": False,
        "fault_hint": kind,
        "confidence_assumed": confidence,
    }


def active_runs(engine):
    site = engine.site
    c = site.cfg["observation"]
    survey = next(t for t in site.tasks if t["type"] == "routine_coverage")
    review = next(
        t for t in site.tasks if t["type"] == "anomaly_recheck" and t["asset_ids"] == survey["asset_ids"]
    )
    shape = unary_union(ag._task_target_shapely_polygons(site.s, review))
    x, y = shape.representative_point().coords[0]
    r = c["detail_radius_m"]
    area = ag._extract_shapely_polygons(shape.intersection(box(x - r, y - r, x + r, y + r)))
    if not area:
        raise ValueError("empty synthetic detail region")
    detail = ag._subtask_from_shapely_polygons(review, area, "demo", review["service_s"])
    detail.pop("split_parent_task_id")
    detail["target_cluster_ids"] = []
    groups = {"survey": survey, "review": review, "detail": detail, "post_repair": detail}
    if [q["name"] for q in c["stages"]] != list(groups):
        raise ValueError("expected ordered observation stages")
    asset = survey["asset_ids"][0]
    now, halt = 0.0, ""
    for case in c["stages"]:
        name = case["name"]
        obs = optics(site, case)
        if name == "post_repair":
            if not c["repair_ticket_closed"]:
                halt = halt or "awaiting_verified_repair"
            now += c["repair_delay_s"]
        if not obs["allowed"]:
            halt = halt or "manual_gsd_clearance_conflict"
        task = dict(
            groups[name],
            task_id=f"SYN-{site.key}-{name}",
            release_time_s=now,
            priority=obs["priority"],
            altitude_m=obs["altitude_m"],
        )
        # Each stage is separately dispatched from the depot following the previous return.
        p = engine.plan(tasks=[task], now=now) if not halt else None
        if p and p["state"] != "planned":
            halt = p["unserved"][0]["reason"] if p["unserved"] else "return_blocked"
        if p:
            now = p["finish_s"] or now
        a = summary(p) if p else {}
        row = {
            "experiment": 19,
            "site": site.key,
            "asset": asset,
            "source": "synthetic",
            **case,
            **obs,
            "status": halt or "planned",
            "sorties": a.get("sorties", 0),
            "area_m2": unary_union(ag._task_target_shapely_polygons(site.s, task)).area,
            "air_m": a.get("air_m", 0),
            "finish_s": a.get("finish_s"),
            "margin_wh": a.get("min_margin_wh"),
        }
        drafts = []
        if halt:
            drafts.append(draft(site, asset, "unresolved", case["confidence"]))
        elif name == "detail":
            drafts = [
                draft(site, asset, "hotspot", case["confidence"]),
                draft(site, asset, "soiling", case["confidence"]),
                draft(site, asset, "unresolved", 0.2),
            ]
        elif name == "post_repair":
            drafts.append(draft(site, asset, "hotspot", case["confidence"], closed=True))
        yield row, {"case": row, "task": task, "plan": p, "alternative_drafts": drafts}
        if not site.cfg["switches"]["active"]:
            break
        if name == "survey" and case["risk"] == 0 and case["confidence"] >= c["low_confidence"]:
            halt = halt or "no_review_trigger"
        if name == "review" and case["risk"] < c["high_risk"] and case["confidence"] >= c["low_confidence"]:
            halt = halt or "no_detail_trigger"
