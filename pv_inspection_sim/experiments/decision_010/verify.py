"""Read-only checks of a completed evidence folder. No project state is modified."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

from .site import digest


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def consistent(plan, layer, cfg):
    if plan["strategy"] == "manual":
        return 0
    visits, ids = plan["visits"], plan["tasks"]
    serviced = [v["task_id"] for v in visits]
    outstanding = [t["task_id"] for t in plan["unserved"]]
    check(len(set(ids)) == len(ids) and sorted(ids) == sorted(serviced + outstanding), "parent task mismatch")
    pads = {p["id"]: p for p in layer["Traversability"]["objects"] if p["object"] == "stop"}
    edges = {
        p["id"]: {tuple(x) for x in p["edges"]}
        for p in layer["Traversability"]["objects"]
        if p["object"] == "road"
    }
    elapsed, count = 0.0, 0
    home = next(p["node"] for p in pads.values() if not p["id"].startswith("STOP-"))
    prev = home

    def drive(route, src, dest):
        nodes = route["node_ids"]
        check(
            nodes[0] == src and nodes[-1] == dest and len(route["road_ids"]) + 1 == len(nodes),
            "route discontinuity",
        )
        check(route["peak_deg"] <= cfg["road"]["peak_deg"] + 1e-6, "peak grade exceeded")
        for a, b, rid in zip(nodes, nodes[1:], route["road_ids"]):
            check((a, b) in edges[rid] or (b, a) in edges[rid], "road graph mismatch")

    for v in visits:
        p = pads[v["stop"]]
        check(p["node"] == v["node"] and p["parking_deg"] <= cfg["road"]["park_deg"], "invalid parking")
        drive(v["road"], prev, v["node"])
        check(v["level"] != "L3" and v["start_s"] >= max(elapsed, v["release_s"]), "priority/time")
        check(v["end_s"] <= v["deadline_s"] < math.inf, "deadline exceeded")
        ready = v["start_s"] + v["road"]["travel_s"]
        for idx, a in enumerate(v["sorties"], 1):
            check(a["launch_s"] >= ready and a["piece"] == idx, "overlap or missing split")
            check(math.isclose(a["land_s"] - a["launch_s"], a["air_s"]), "airtime mismatch")
            check(a["budget_wh"] >= a["flight_wh"] >= a["return_leg_wh"] >= 0, "return reserve")
            check(
                math.isclose(a["budget_wh"] - a["flight_wh"], a["margin_wh"], abs_tol=1e-6), "energy accounting"
            )
            check(a["coverage_proxy"] + 1e-8 >= cfg["flight"]["min_coverage"], "coverage proxy below threshold")
            ready = a["land_s"]
            count += 1
        check(ready == v["end_s"] <= v["ready_s"], "invalid recovery")
        elapsed, prev = v["ready_s"], v["node"]
    if plan["home"]:
        drive(plan["home"], prev, home)
        check(plan["finish_s"] >= elapsed + plan["home"]["travel_s"] - 1e-6, "omitted ground return")
    else:
        check(
            plan["finish_s"] is None and plan["state"] in ("manual_hold", "return_blocked"),
            "unconfirmed return",
        )
    return count


def verify(out):
    def read(name):
        return json.loads((out / name).read_text(encoding="utf-8"))

    run = read("run.json")
    cfg = run["config"]
    layers = {s: read(f"layers_{s}.json") for s in cfg["sites"]}
    report = {"rows_by_experiment": {}, "plan_records": 0, "leg_records_including_repeated_cases": 0}
    for num in run["experiments"]:
        data = read(f"exp{num}.json")
        check(data["config_hash"] == digest(cfg), "mixed configuration")
        with (out / f"exp{num}.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        check(len(rows) == len(data["runs"]) and {r["site"] for r in rows} == set(layers), "CSV/JSON mismatch")
        report["rows_by_experiment"][num] = len(rows)
        for row, item in zip(rows, data["runs"]):
            layer = layers[row["site"]]
            plan = item.get("plan")
            if num == 19:
                if row["status"] == "planned":
                    check(float(row["gsd_cm_px"]) <= float(row["limit_cm_px"]) + 1e-6, "GSD requirement")
                check(all(not x["dispatchable"] for x in item["alternative_drafts"]), "live work order")
            if not plan:
                check(
                    num == 19 and row["status"] != "planned" or num == 21 and row["event"] == "setup",
                    "missing plan",
                )
                continue
            check(plan["site"] == layer["site"] and plan["simulation_only"], "site or evidence mismatch")
            if num in (17, 18, 20, 22):
                check(plan["contract"] == layer["Mission"]["contract"], "changed common task set")
            if "planned" in row:
                check(int(row["planned"]) == len(plan["visits"]), "CSV visit count")
            if num in (17, 18) and plan["mode"] == "directional" and plan["visits"]:
                check(item["audit"]["audit_directional_ok"], "admitted a directional reserve violation")
            if num == 20 and row["case"] == "verified_only":
                check(not plan["visits"], "unverified pads dispatched in strict mode")
            if num == 21:
                check(
                    item["unchanged"] and item.get("old_prefix_hash") == item.get("new_prefix_hash"),
                    "prefix changed",
                )
                if item["effect"] == "return_unconfirmed":
                    check(plan["state"] == "manual_hold", "phantom return")
            if num == 22:
                check(
                    digest(plan["weather"]) == row["weather_hash"] == digest(cfg["weather"]), "unequal weather"
                )
                check((row["service_matched"] == "True") == bool(row["lcc_cny"]), "unmatched cost ranking")
            report["leg_records_including_repeated_cases"] += consistent(plan, layer, cfg)
            report["plan_records"] += 1
    return {**report, "status": "pass", "scope": "simulation records only"}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    print(json.dumps(verify(p.parse_args().out), indent=2))
