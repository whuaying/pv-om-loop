"""Air-ground cooperative inspection: mobile nest + electrical screening + VTOL.

Independent of the team repository. Reuses ``pv_inspection_sim`` Planner for
terrain-following coverage and energy checks; keeps all new code in this
subpackage. Every output is synthetic task-level simulation evidence.
"""

from .airground import plan_mission, screen_alarms
from .closure import replan_closed_loop, run_closed_loop
from .compare import (compare_event_cases, compare_strategies, cost_drivers,
                      evaluate_alarm_detection)
from .model import evidence_quality, plan_metrics
from .replay import render_replay_html, replay_data, write_replay
from .scenario import build_scenario

__all__ = [
    "build_scenario",
    "screen_alarms",
    "plan_mission",
    "run_closed_loop",
    "replan_closed_loop",
    "compare_strategies",
    "compare_event_cases",
    "cost_drivers",
    "evaluate_alarm_detection",
    "evidence_quality",
    "plan_metrics",
    "replay_data",
    "render_replay_html",
    "write_replay",
    "build_kubuqi_airground",
]


def __getattr__(name):
    # kubuqi_site pulls rasterio/shapely; keep it lazy so the stdlib-only planner API can be
    # imported by the zero-dependency main backend without installing GIS dependencies.
    if name == "build_kubuqi_airground":
        from .kubuqi_site import build_kubuqi_airground
        return build_kubuqi_airground
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
