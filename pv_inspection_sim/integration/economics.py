"""Scenario economics as explicit configurable estimates, not observed costs."""
from __future__ import annotations

import math


REQUIRED=("uav_purchase_cost","base_facility_cost","staff_hour_cost","battery_replacement_cost",
          "maintenance_cost_per_year","depreciation_years","annual_missions")


def evaluate_cost(plan, fleet_count: int, base_count: int, parameters: dict):
    missing=[k for k in REQUIRED if k not in parameters or parameters[k] is None]
    if missing: return {"status":"cost_parameters_missing","missing_parameters":missing,"data_source":"simulation_economic_estimate"}
    values={k:float(parameters[k]) for k in REQUIRED}
    if any(not math.isfinite(v) or v<0 for v in values.values()) or values["depreciation_years"]<=0:
        raise ValueError("cost parameters must be finite and non-negative; depreciation_years must be positive")
    metrics=plan["metrics"]
    duration_h=float(metrics.get("makespan_s",0))/3600
    purchase=fleet_count*values["uav_purchase_cost"]+base_count*values["base_facility_cost"]
    annual_capital=purchase/values["depreciation_years"]
    sorties=int(metrics.get("sorties",len(plan.get("missions",[]))))
    energy_kwh=float(metrics.get("estimated_energy_wh",0))/1000
    labor=duration_h*values["staff_hour_cost"]
    cycle_count=max(0.0,float(parameters.get("battery_cycles_per_sortie",1.0)))*sorties
    battery_life=max(1.0,float(parameters.get("battery_life_cycles",500)))
    battery_per_mission=values["battery_replacement_cost"]*cycle_count/battery_life
    energy_per_mission=energy_kwh*max(0.0,float(parameters.get("energy_cost_per_kwh",0.0)))
    variable=battery_per_mission+energy_per_mission
    annual=annual_capital+values["maintenance_cost_per_year"]+values["annual_missions"]*(labor+variable)
    return {"status":"estimated","data_source":"simulation_economic_estimate","currency":parameters.get("currency","unspecified"),
            "purchase_cost":round(purchase,2),"estimated_annual_cost":round(annual,2),
            "estimated_mission_cost":round(labor+variable,2),"labor_cost_per_mission":round(labor,2),
            "battery_cost_per_mission":round(battery_per_mission,2),"energy_cost_per_mission":round(energy_per_mission,2),
            "estimated_energy_kwh":round(energy_kwh,6),"sorties_per_mission":sorties,
            "makespan_s":metrics.get("makespan_s"),
            "effective_coverage":metrics.get("effective_coverage"),"uav_count":fleet_count,"base_count":base_count,
            "assumptions":"Illustrative parameter model; not a vendor quote or enterprise-validated cost."}


def pareto_frontier(rows, *, cost_key="estimated_annual_cost", cycle_key="makespan_s"):
    candidates=[r for r in rows if r.get("cost_status",r.get("status")) in ("estimated","feasible") and
                r.get(cost_key) is not None and r.get(cycle_key) is not None and r.get("plan_status","feasible")=="feasible"]
    out=[]
    for row in candidates:
        if not any(other is not row and other[cost_key]<=row[cost_key] and other[cycle_key]<=row[cycle_key] and
                   (other[cost_key]<row[cost_key] or other[cycle_key]<row[cycle_key]) for other in candidates):
            out.append(row)
    return sorted(out,key=lambda r:(r[cost_key],r[cycle_key]))
