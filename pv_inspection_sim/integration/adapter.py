"""Pure adapter helpers; platform-owned identifiers stay explicit."""
from __future__ import annotations


def map_assets(environment, asset_id_map):
    """Apply an explicit SIM/reference asset -> platform asset ID mapping."""
    result={**environment,"assets":[]}
    for asset in environment.get("assets",[]):
        if asset["asset_id"] not in asset_id_map:
            raise ValueError(f"no platform mapping for asset {asset['asset_id']}")
        result["assets"].append({**asset,"platform_asset_id":asset_id_map[asset["asset_id"]]})
    return result


def plan_to_mission_requests(plan):
    return [{"mission_id":m["mission_id"],"uav_id":m["uav_id"],"task_ids":m["task_ids"],
             "asset_ids":m["asset_ids"],"waypoints":m["waypoints"],"plan_version":plan["plan_version"]}
            for m in plan.get("missions",[])]
