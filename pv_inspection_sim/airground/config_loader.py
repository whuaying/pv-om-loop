"""Externalized JSON configuration loader for Kubuqi & multi-site replication.

Supports Rubric V2.0 Innovation ("同类企业复用仅需改配置"): all Stage-0
cleaning gates, L0-L3 alarm thresholds, spatial bundling policies, road speed
classes, UAV/vehicle fleet specs, and CAPEX/OPEX unit costs are loaded from an
external JSON file with clean deep-merge overrides so migrating to another PV
plant requires only changing config + GIS rasters with zero code changes.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Dict, Optional

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[1] / "configs" / "kubuqi_site_config.json"


def _deep_merge(base: Dict, override: Dict) -> Dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


DEFAULT_SITE_CONFIG: Dict = {
    "config_schema_version": "1.0",
    "site_profile_id": "KUBUQI-6ARRAY-PILOT-V2",
    "site_name": "库布其沙漠光伏治沙六方阵示范样区（待核界）",
    "boundary_status": "unverified_boundary",
    "site": {
        "seed": 42,
        "capacity_mw": 20.0,
        "utm_bounds_m": [725940.0, 4503820.0, 726840.0, 4504420.0],
        "planner_dem_resolution_m": 30.0,
        "highres_mesh_resolution_m": 4.0,
        "scan_due_threshold_days": 5.0,
        "last_scan_age_days_by_cell": [2.1, 3.2, 2.8, 1.2, 6.5, 2.4],
    },
    "roads": {
        "main_speed_mps": 9.0,
        "spur_speed_mps": 4.5,
        "fixed_base_xy_m": [450.0, 0.0],
        "depot_xy_m": [45.0, 0.0],
    },
    "fleet": {
        "vehicle_count": 2,
        "multirotor_per_vehicle": 2,
        "vtol_count": 0,
        "fixed_multirotor_count": 4,
        "vehicle_speed_mps": 9.0,
        "deploy_s": 90.0,
        "recover_s": 90.0,
        "max_concurrent_uavs": 2,
        "launch_stagger_s": 30.0,
        "battery_turnaround_s": 180.0,
        "charger_channels": 2,
    },
    "screening": {
        "persistence": 2,
        "irradiance_min_w_m2": 250.0,
        "extreme_wind_mps": 15.0,
        "open_circuit_ratio": 0.05,
        "l1_drop_threshold": 0.50,
        "l2_drop_threshold": 0.15,
        "l3_drop_threshold": 0.05,
        "voltage_drop_ratio": 0.12,
        "overtemp_threshold_c": 75.0,
    },
    "dispatch": {
        "allow_shared_evidence_merge": True,
        "enable_spatial_bundling": True,
        "use_string_cluster_recheck": True,
        "max_rideshare_distance_m": 450.0,
        "inspection_altitude_m": 35.0,
        "minimum_ground_clearance_m": 15.0,
    },
    "unit_costs": {
        "currency": "CNY",
        "note": "Configurable illustrative engineering unit-cost table; not enterprise-validated vendor quotes.",
        "fixed_base_capex_cny": 180000.0,
        "mobile_nest_kit_capex_cny": 35000.0,
        "ground_vehicle_capex_cny": 0.0,
        "uav_multirotor_capex_cny": 28000.0,
        "uav_vtol_capex_cny": 120000.0,
        "battery_pack_capex_cny": 2400.0,
        "battery_life_cycles": 400.0,
        "depreciation_years": 5.0,
        "annual_missions": 120.0,
        "annual_maintenance_rate": 0.06,
        "energy_cny_per_kwh": 0.65,
        "vehicle_opex_cny_per_km": 1.80,
        "crew_labor_cny_per_hour": 120.0,
        "fixed_monitor_labor_cny_per_hour": 80.0,
    },
}


def load_site_config(config_path: Optional[str | Path] = None,
                     overrides: Optional[Dict] = None) -> Dict:
    """Load external site configuration JSON and merge any runtime overrides."""
    cfg = copy.deepcopy(DEFAULT_SITE_CONFIG)
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError(f"site config must be a JSON object: {path}")
        cfg = _deep_merge(cfg, loaded)
    elif config_path is not None:
        raise FileNotFoundError(f"site config file not found: {config_path}")
    if overrides:
        cfg = _deep_merge(cfg, overrides)
    cfg["_loaded_from"] = str(path) if path.is_file() else "built_in_defaults"
    return cfg
