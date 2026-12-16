"""Dependency-free structural validators for frozen v1.0 planner & air-ground contracts."""
from __future__ import annotations


FROZEN_SCHEMA_VERSION = "1.0"

AIRGROUND_CONTRACT_V1 = {
    "schema_version": FROZEN_SCHEMA_VERSION,
    "status": "frozen_v1_contract_hold_main_station_merge",
    "coordinate_convention": "local_ENU_m (East +X, North +Y, Up +Z; EPSG:32648 single affine)",
    "required_environment_fields": [
        "schema_version", "scenario_id", "data_source", "coordinate_system",
        "terrain", "assets", "bases", "uavs", "tasks",
    ],
    "required_plan_fields": [
        "schema_version", "plan_id", "plan_version", "scenario_id",
        "plan_status", "missions", "metrics", "unassigned_tasks",
    ],
    "required_airground_fields": [
        "schema_version", "plan_id", "plan_version", "scenario_id", "plan_status",
        "launch_mode", "mobile_bases", "sorties", "missions", "interrupted_sorties",
        "vehicle_segments", "ground_tasks", "evidence", "evidence_rejected",
        "followup_tasks", "closed_loop", "events", "metrics", "unassigned_tasks",
    ],
    "event_sourcing_policy": "append_only_immutable; prior events and takeoffs at timestamp_s <= replan.timestamp_s are never overwritten or deleted; in-flight sorties emit sortie_interrupted",
}


def validate_environment(data):
    if not isinstance(data, dict):
        raise ValueError("environment must be an object")
    required = ("schema_version", "scenario_id", "data_source", "coordinate_system",
                "terrain", "assets", "bases", "uavs", "tasks")
    missing = [key for key in required if key not in data]
    if missing:
        raise ValueError(f"environment missing fields: {', '.join(missing)}")
    if str(data["schema_version"]) != FROZEN_SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version: {data['schema_version']} (expected {FROZEN_SCHEMA_VERSION})")
    if data["coordinate_system"].get("type") != "local_ENU_m":
        raise ValueError("environment must use local_ENU_m")
    data.setdefault("station_id", data["scenario_id"])
    data.setdefault("environment_id", data["scenario_id"])
    data.setdefault("boundary_status", "unverified_boundary")
    data.setdefault("roads", [])
    data.setdefault("obstacles", [])
    data.setdefault("no_fly_zones", [])
    data.setdefault("weather", {"wind_speed_mps": 0})
    data.setdefault("assumptions", {})
    return data


def validate_plan(data):
    if not isinstance(data, dict):
        raise ValueError("plan must be an object")
    for key in ("schema_version", "plan_id", "plan_version", "scenario_id",
                "plan_status", "missions", "metrics", "unassigned_tasks"):
        if key not in data:
            raise ValueError(f"plan missing field: {key}")
    if str(data["schema_version"]) != FROZEN_SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version: {data['schema_version']} (expected {FROZEN_SCHEMA_VERSION})")
    if int(data["plan_version"]) < 1:
        raise ValueError("plan_version must be >= 1")
    if data["plan_status"] not in ("feasible", "partial", "infeasible"):
        raise ValueError("invalid plan_status")
    for mission in data["missions"]:
        if not mission.get("waypoints"):
            raise ValueError("mission has no waypoints")
        for waypoint in mission["waypoints"]:
            for key in ("x_m", "y_m", "z_m", "timestamp_s"):
                if key not in waypoint:
                    raise ValueError(f"waypoint missing {key}")
    return data


def validate_airground_plan(data, *, previous_plan=None):
    """Validate frozen v1.0 air-ground plan contract and immutable event sourcing."""
    validate_plan(data)
    for key in AIRGROUND_CONTRACT_V1["required_airground_fields"]:
        if key not in data:
            raise ValueError(f"air-ground plan missing field: {key}")
    if data["launch_mode"] not in ("mobile", "fixed"):
        raise ValueError("launch_mode must be mobile or fixed")

    # Validate mobile base / carrier vehicle segments
    for seg in data["vehicle_segments"]:
        for field in ("vehicle_id", "stop_id", "start_s", "end_s", "ready_s", "recovered_s"):
            if field not in seg:
                raise ValueError(f"vehicle_segment missing field: {field}")

    # Validate sortie attempt, carrier, and status fields
    for sortie in data["sorties"]:
        for field in ("mission_id", "uav_id", "attempt", "task_ids", "start_time_s", "end_s"):
            if field not in sortie:
                raise ValueError(f"sortie missing field: {field}")
        if int(sortie["attempt"]) < 1:
            raise ValueError("sortie attempt must be >= 1")
        if data["launch_mode"] == "mobile" and not sortie.get("carrier_id"):
            raise ValueError("mobile-mode sortie missing carrier_id")

    # Validate evidence & rejection audit fields
    for item in data["evidence"]:
        for field in ("task_id", "attempt", "captured_s", "accepted", "reasons"):
            if field not in item:
                raise ValueError(f"evidence item missing field: {field}")

    # Validate monotonic append-only event log
    events = data["events"]
    last_ts = -1.0
    for ev in events:
        if "timestamp_s" not in ev or "event" not in ev:
            raise ValueError("event missing timestamp_s or event")
        ts = float(ev["timestamp_s"])
        if ts < last_ts - 1e-9:
            raise ValueError("events must be monotonically ordered by timestamp_s")
        last_ts = ts

    # If a previous plan and replan_event are provided, verify immutable event sourcing
    if previous_plan is not None and data.get("replan_event"):
        ev_s = float(data["replan_event"]["timestamp_s"])
        if int(data["plan_version"]) <= int(previous_plan.get("plan_version", 0)):
            raise ValueError("replanned plan_version must strictly increase")
        old_hist = [e for e in previous_plan.get("events", []) if float(e["timestamp_s"]) <= ev_s]
        new_hist = [e for e in events if float(e["timestamp_s"]) <= ev_s]
        old_takeoffs = [
            (e.get("mission_id"), e.get("uav_id"), e.get("timestamp_s"))
            for e in old_hist if e.get("event") == "takeoff"
        ]
        new_takeoffs = [
            (e.get("mission_id"), e.get("uav_id"), e.get("timestamp_s"))
            for e in new_hist if e.get("event") == "takeoff"
        ]
        for rec in old_takeoffs:
            if rec not in new_takeoffs:
                raise ValueError(f"immutable event sourcing violated: prior takeoff overwritten: {rec}")
    return data
