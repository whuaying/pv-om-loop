"""Run only explicitly enabled 010 experiments in a separate output directory."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from .dispatch import Dispatch, Weather, summary
from .flight import Rejected
from .site import CONFIG, ROOT, Site, config, digest


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8", newline="\n")


def write_table(path, rows):
    if not rows:
        raise ValueError("no rows for " + str(path))
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        out = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        out.writeheader()
        for row in rows:
            out.writerow({k: round(v, 6) if isinstance(v, float) else v for k, v in row.items()})


def evaluate_as_flown(engine, plan):
    """Counterfactual replay under one directional model, never an execution claim."""
    site = engine.site
    weather = Weather(**plan["weather"])
    jobs = {t["task_id"]: t for t in site.tasks}
    margins, late, unavailable, elapsed = [], [], [], 0.
    for v in plan["visits"]:
        t = jobs[v["task_id"]]
        launch = max(elapsed, v["start_s"]) + v["sorties"][0]["launch_s"] - v["start_s"]
        for a in v["sorties"]:
            part = engine.flights.pieces(t, a["split_grid"])[a["piece"] - 1]
            geom = engine.flights.trace(site.pads[v["stop"]], part, a["altitude_m"])
            try:
                est = geom.estimate(site.uav, weather, "directional", engine.flights.cfg, audit_only=True)
            except Rejected:
                unavailable.append(a["part_id"])
                continue
            margins.append(est["margin_wh"])
            end = launch + est["air_s"]
            launch = end + site.vehicle["battery_turnaround_s"]
        if unavailable:
            break
        if end > v["deadline_s"]:
            late.append(t["task_id"])
        elapsed = end + v["ready_s"] - v["end_s"]
    return {"audit_directional_ok": not (unavailable or late or any(x < 0 for x in margins)),
            "audit_min_margin_wh": min(margins, default=None), "audit_negative_legs": sum(x < 0 for x in margins),
            "audit_late_tasks": len(late), "audit_infeasible": "|".join(unavailable)}


def compare(engine, number, cfg):
    if number == 17:
        cases = [("weather", method, "directional") for method in ("fixed", "nearest", "joint")]
    elif number == 18:
        cases = [(condition, "joint", model) for condition in ("weather", "stress")
                 for model in ("calm", "fixed_factor", "directional")]
    else:
        raise ValueError("unsupported experiment")
    if number == 18:
        cases.append(("stress_capped", "joint", "directional"))
    for condition, method, model in cases:
        cap = cfg["flight"]["ablation_limit"] if condition == "stress_capped" else None
        runner = engine if cap is None else Dispatch(engine.site, cap)
        w = Weather(**cfg["stress" if cap else condition])
        plan = runner.plan(method, model, w)
        audit = evaluate_as_flown(runner, plan)
        meta = {"experiment": number, "condition": condition, "requested_strategy": method,
                "requested_model": model, "max_grid": cap or max(cfg["flight"]["max_parts"]),
                "evidence": "simulation_only"}
        yield dict(meta, **summary(plan), **audit), dict(meta, plan=plan, audit=audit)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--run", type=int, nargs="+", required=True, help="experiment numbers")
    parser.add_argument("--out", type=Path, default=Path("outputs/010"))
    args = parser.parse_args(argv)
    cfg = config(args.config)
    out = args.out.resolve()
    repo = ROOT.parent
    if out == repo or any(out.is_relative_to(repo / folder) for folder in
                          ("pv_inspection_sim", "web", "frontend", "backend", "deliverables/007_kubuqi_real_station_layout",
                           "deliverables/008_kubuqi_south", "deliverables/009_kubuqi_north_south")):
        parser.error("choose a separate experiment output directory")
    if not all(str(i) in cfg["experiments"] for i in args.run):
        parser.error("unknown experiment")
    runs = sorted({i for i in args.run if cfg["experiments"][str(i)]})
    if not runs:
        print("All requested experiments are disabled. No work performed.")
        return
    out.mkdir(exist_ok=True, parents=True)
    results = {i: [] for i in runs}
    for key in cfg["sites"]:
        engine = Dispatch(Site(key, cfg))
        for i in runs:
            print(f"EXP-{i} / {key}", flush=True)
            results[i].extend(compare(engine, i, cfg))
    for i, pairs in results.items():
        rows, plans = zip(*pairs)
        write_table(out / f"exp{i}.csv", rows)
        write_json(out / f"exp{i}.json", {"evidence": "simulation_only", "config_hash": digest(cfg), "runs": plans})
    write_json(out / "run.json", {"experiments": runs, "config": cfg, "evidence": "simulation_only"})


if __name__ == "__main__":
    main()
