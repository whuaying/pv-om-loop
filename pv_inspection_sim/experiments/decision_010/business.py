"""Equal-demand diagnostics. All prices, throughput, production and repair times are assumptions."""

from __future__ import annotations

import math

from shapely.ops import unary_union

from .dispatch import priority, summary
from .flight import Weather, Rejected
from .site import ag, digest


class Business:
    def __init__(self, site):
        self.site = site
        self.c = c = site.cfg["business"]
        self.units = site.s["site_config"]["unit_costs"]
        self.area = {
            t["task_id"]: unary_union(ag._task_target_shapely_polygons(site.s, t)).area for t in site.tasks
        }
        if (
            not 0 < c["charger_efficiency"] <= 1
            or c["discount"] < 0
            or any(
                v <= 0
                for v in [
                    c["manual_sqm_per_person_h"],
                    c["years"],
                    c["manual_crew"],
                    c["drone_operators"],
                    c["packs"],
                    *c["campaigns"],
                ]
            )
            or any(
                v < 0
                for v in [
                    *c["loss_kw"].values(),
                    *c["repair_h"].values(),
                    *c["tracked_chassis_cny"],
                    c["reference_cny_kwh"],
                    c["vehicle_wh_km"],
                    c["manual_gear_cny"],
                ]
            )
        ):
            raise ValueError("invalid business inputs")

    def metrics(self, task, at):
        c, level = self.c, task["alarm_level"]
        wait = max(0.0, at - task["release_time_s"]) / 3600
        loss = c["loss_kw"][level] * c["reference_cny_kwh"]
        cost = c["inspection_cny_ha"] * self.area[task["task_id"]] / 10000
        repair = c["repair_h"][level]
        overdue = max(0.0, wait + repair - c["repair_window_h"])
        # Scores rank low-level jobs only. High-risk precedence remains outside this calculation.
        score = loss * (wait + repair) + c["wait_cny_h"] * (wait + overdue) - cost
        return {
            "wait_h": wait,
            "repair_h": repair,
            "overdue_h": overdue,
            "service_proxy_cny": cost,
            "exposure_cny": loss * (wait + repair),
            "priority_score": score,
        }

    def rank(self, task, now):
        if task["alarm_level"] == "L1":
            return (0, *priority(task))
        return (-self.metrics(task, now)["priority_score"], *priority(task))

    def manual(self, weather):
        """Counterfactual person-hours only. No assertion of field access or sensor equivalence."""
        c, site = self.c, self.site
        try:
            weather.gate(site.uav)
            permitted = True
        except Rejected:
            permitted = False
        elapsed, visits = 0.0, []
        for t in sorted(site.tasks, key=priority):
            if not permitted:
                continue
            start = max(t["release_time_s"], elapsed)
            # Per-target access allowance includes return to a staging point.
            elapsed = (
                start
                + c["manual_transit_s"]
                + 3600 * self.area[t["task_id"]] / (c["manual_sqm_per_person_h"] * c["manual_crew"])
                + t["service_s"]
            )
            visits.append({"task_id": t["task_id"], "end_s": elapsed, "start_s": start})
        return {
            "site": site.key,
            "strategy": "manual",
            "weather": vars(weather),
            "visits": visits,
            "finish_s": elapsed,
            "contract": digest(site.tasks),
            "simulation_only": True,
            "state": "counterfactual" if permitted else "weather_gate",
        }

    def life(self, equipment, labor, energy, spares, sorties, rate):
        u, c = self.units, self.c
        lcc, cycles = equipment, 0
        annual = labor + energy + spares
        for y in range(1, c["years"] + 1):
            # Initial packs are included up front. Replace only when the next sortie needs a pack.
            packs = max(0, math.ceil(y * sorties * rate / u["battery_life_cycles"]) - c["packs"])
            replacement = (packs - cycles) * u["battery_pack_capex_cny"]
            cycles = packs
            lcc += (annual * rate + equipment * u["annual_maintenance_rate"] + replacement) / (
                1 + c["discount"]
            ) ** y
        return lcc

    def evaluate(self, plan):
        c, u = self.c, self.units
        method = plan["strategy"]
        manual, mobile = method == "manual", method in ("nearest", "joint")
        jobs = {t["task_id"]: t for t in self.site.tasks}
        if plan["contract"] != digest(list(jobs.values())):
            raise ValueError("unequal task contract")
        data = []
        for v in plan["visits"]:
            t = jobs[v["task_id"]]
            data.append(
                {
                    "task_id": t["task_id"],
                    "level": t["alarm_level"],
                    "delay_s": max(0.0, v["end_s"] - t["deadline_s"]),
                    **self.metrics(t, v["end_s"]),
                }
            )
        missing = sorted(jobs.keys() - {t["task_id"] for t in data})
        late = [v for v in data if v["delay_s"] > 0]
        a = {} if manual else summary(plan)
        km = a.get("vehicle_m", 0) / 1000
        flights = a.get("sorties", 0)
        hours = (plan["finish_s"] or 0.0) / 3600
        crew = c["manual_crew"] if manual else c["drone_operators"]
        operator_h = hours * crew
        wh = c["manual_sensor_w"] * operator_h if manual else a["flight_wh"] + km * c["vehicle_wh_km"]
        energy = wh / (1000 * c["charger_efficiency"])
        hardware = (
            c["manual_gear_cny"]
            if manual
            else (
                u["uav_multirotor_capex_cny"]
                + c["packs"] * u["battery_pack_capex_cny"]
                + (u["mobile_nest_kit_capex_cny"] if mobile else u["fixed_base_capex_cny"])
            )
        )
        labor = operator_h * u["crew_labor_cny_per_hour"]
        energy_cost = energy * u["energy_cny_per_kwh"]
        spares = km * u["vehicle_opex_cny_per_km"] if c["include_distance_opex"] else 0.0
        optical = {}
        for sensor, spec in c["quality"].items():
            width = (
                2
                * self.site.cfg["flight"]["altitude_m"]
                * math.tan(math.radians(self.site.uav["camera_fov_deg"]) / 2)
            )
            gsd = width * 100 / spec["pixels"]
            optical[sensor] = {"nominal_gsd_cm_px": gsd, "meets_target": gsd <= spec["max_gsd_cm_px"]}
        required = {s for t in jobs.values() for s in t.get("required_sensors", [t["sensor"]])}
        optics_ok = all(optical.get(sensor, {}).get("meets_target") for sensor in required)
        quality = (
            False
            if manual
            else (
                optics_ok
                and a["min_coverage_proxy"] is not None
                and a["min_coverage_proxy"] >= self.site.cfg["flight"]["min_coverage"]
            )
        )
        completed = len(data) - len(late)
        service = bool(quality and not late and not missing and plan["finish_s"] is not None)
        campaigns = c["campaigns"]
        chassis = c["tracked_chassis_cny"]
        base_n, base_price = campaigns[len(campaigns) // 2], chassis[len(chassis) // 2]
        scenarios = []
        for count in campaigns:
            for price in chassis if mobile else [0]:
                equipment = hardware + price
                theoretical = (
                    self.life(equipment, labor, energy_cost, spares, flights, count)
                    if not missing and plan["finish_s"] is not None
                    else None
                )
                capacity_ok = hours * count <= 365 * 24
                lcc = theoretical if service and capacity_ok else None
                scenarios.append(
                    {
                        "site": self.site.key,
                        "method": method,
                        "campaigns_y": count,
                        "assumed_chassis_cny": price,
                        "hardware_cny": equipment,
                        "service_matched": service and capacity_ok,
                        "annual_hours_possible": capacity_ok,
                        "unqualified_cashflow_cny": theoretical if capacity_ok else None,
                        "lcc_cny": lcc,
                    }
                )
        # One-way sensitivity only. Holding the same pad between consecutive jobs
        # removes a setup/recovery pair at most; this is not a second dispatch.
        repeated = (
            sum(v["stop"] == w["stop"] for v, w in zip(plan["visits"], plan["visits"][1:])) if mobile else 0
        )
        saving_h = repeated * (self.site.vehicle["deploy_s"] + self.site.vehicle["recover_s"]) / 3600
        ref = next(
            x
            for x in scenarios
            if x["campaigns_y"] == base_n and x["assumed_chassis_cny"] == (base_price if mobile else 0)
        )
        row = {
            "experiment": 22,
            "site": self.site.key,
            "method": method,
            "effective_method": method,
            "contract": plan["contract"],
            "weather_hash": digest(plan["weather"]),
            "required": len(jobs),
            "on_time": completed,
            "late": len(late),
            "unserved": len(missing),
            "l1_missed": sum(v["level"] == "L1" for v in late)
            + sum(jobs[x]["alarm_level"] == "L1" for x in missing),
            "max_delay_s": max((v["delay_s"] for v in data), default=None),
            "mean_wait_h": sum(x["wait_h"] for x in data) / len(data) if data else None,
            "quality_proxy_met": quality,
            "service_matched": ref["service_matched"],
            "annual_hours_possible": ref["annual_hours_possible"],
            "repeat_pad_pairs": repeated,
            "best_case_reuse_h": max(0.0, hours - saving_h) if not missing else None,
            "within_daylight": plan["finish_s"] is not None and hours <= c["daylight_h"] and not missing,
            "finish_h": hours if plan["finish_s"] is not None else None,
            "crew": crew,
            "staff_h": operator_h,
            "vehicle_km": km,
            "flight_wh": a.get("flight_wh", 0),
            "ground_wh": km * c["vehicle_wh_km"],
            "input_kwh": energy,
            "labor_cny": labor,
            "power_cny": energy_cost,
            "distance_opex_cny": spares,
            "capex_cny": ref["hardware_cny"],
            "lcc_cny": ref["lcc_cny"],
            "unqualified_cashflow_cny": ref["unqualified_cashflow_cny"],
            "loss_exposure_cny": sum(x["exposure_cny"] for x in data) if not missing else None,
            "evidence": "assumptions_simulation_only",
        }
        return row, {
            "summary": row,
            "gsd_proxy": optical if not manual else None,
            "cost_scenarios": scenarios,
            "timing": data,
            "unserved_ids": missing,
            "plan": plan,
        }


def thresholds(rows, cfg):
    """Solve equal present cost vs a single fixed pad. Missing service has no break-even."""
    c = cfg["business"]
    for site in cfg["sites"]:
        cases = [x for p in rows for x in p["cost_scenarios"] if x["site"] == site]
        if not cases:
            continue
        for n in c["campaigns"]:
            base = next(x for x in cases if x["method"] == "fixed" and x["campaigns_y"] == n)
            for method in ("nearest", "joint"):
                group = [x for x in cases if x["method"] == method and x["campaigns_y"] == n]
                threshold = None
                if len(group) >= 2 and base["service_matched"] and all(x["service_matched"] for x in group):
                    a, b = group[0], group[-1]
                    delta = b["assumed_chassis_cny"] - a["assumed_chassis_cny"]
                    if delta:
                        slope = (b["lcc_cny"] - a["lcc_cny"]) / delta
                        threshold = a["assumed_chassis_cny"] + (base["lcc_cny"] - a["lcc_cny"]) / slope
                yield {
                    "site": site,
                    "method": method,
                    "campaigns_y": n,
                    "fixed_lcc_cny": base["lcc_cny"],
                    "equal_cost_chassis_cny": threshold,
                    "evidence": "illustrative_threshold_only",
                }


def business_runs(engine):
    site = engine.site
    weather = Weather(**site.cfg["weather"])
    model = Business(site)
    yield model.evaluate(model.manual(weather))
    for strategy in ("fixed", "nearest", "joint"):
        ranked = (
            model
            if strategy == "joint" and site.cfg["switches"]["economics"] and site.cfg["switches"]["joint"]
            else None
        )
        row, detail = model.evaluate(engine.plan(strategy, weather=weather, business=ranked))
        if strategy != row["method"]:
            # Keep the requested comparison slot distinct from its rollback implementation.
            row["method"] = strategy
            for scenario in detail["cost_scenarios"]:
                scenario["method"] = strategy
        yield row, detail
