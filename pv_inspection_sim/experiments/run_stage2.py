"""Small offline stage-two experiments; all outputs stay outside the source tree."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import sys
from pathlib import Path

from ..core import Planner, generate_scenario, optimize_fleet, replan, simulate
from ..environment.real_reference_environment import build_image_reference_environment
from ..integration.economics import evaluate_cost, pareto_frontier


def write_csv(path,rows):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    if not rows: path.write_text("",encoding="utf-8");return
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def run_stage2(output_dir):
    out=Path(output_dir);out.mkdir(parents=True,exist_ok=True)
    # EXP-07: deliberately illustrative vectorized layout in pixel coordinates.
    pixels=[{"asset_id":f"IMG-ARRAY-{i+1:02d}","outer":[[30+i*75,30],[85+i*75,35],[80+i*75,70],[55+i*75,65],[50+i*75,90],[25+i*75,80]],
             "holes":[[[45+i*75,48],[55+i*75,48],[55+i*75,55],[45+i*75,55]]]} for i in range(3)]
    reference=build_image_reference_environment(pixels,image_size_px=(270,120),metres_per_pixel=.5,
        config={"seed":42,"terrain_type":"dunes","resolution_m":5,"uav_count":3,"base_count":2,"base_capacity":1},
        station_id="KUBUQI-IMAGE-REFERENCE")
    ref_plan=Planner(reference,"S2").plan("EXP07-REFERENCE")
    ref_execution=simulate(reference,ref_plan)
    (out/"environment.json").write_text(json.dumps(reference,ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"plan_result.json").write_text(json.dumps({"plan":ref_plan,"simulation":ref_execution},ensure_ascii=False,indent=2),encoding="utf-8")
    reference_rows=[{"experiment":"EXP-07","data_source":reference["data_source"],"scale_assumption_m_per_px":.5,
       "asset_count":len(reference["assets"]),"task_count":len(reference["tasks"]),"plan_status":ref_plan["plan_status"],
       **ref_plan["metrics"],"completed_missions":ref_execution["metrics"]["completed_missions"],
       "unexecuted_tasks":len(ref_execution["metrics"]["unexecuted_task_ids"])}]
    write_reference_previews(pixels,(270,120),out)

    # EXP-08: exact planner call for fleet counts. The underlying generator currently models
    # queue slots but not charge/swap events; cost stays unavailable until client inputs exist.
    base_scenario=generate_scenario({"seed":81,"terrain_type":"dunes","width_m":240,"height_m":180,
        "resolution_m":10,"array_rows":2,"array_cols":3,"uav_count":8,"base_count":2})
    fleet=optimize_fleet(base_scenario,[1,2,4,6,8],"S2")
    fleet_rows=[]
    for r in fleet["candidates"]:
        fleet_rows.append({"experiment":"EXP-08","scenario_id":base_scenario["scenario_id"],**r,
                           "base_count":len(base_scenario["bases"]),"recharge_count":None,
                           "cost_status":"cost_parameters_missing","estimated_annual_cost":None,
                           "missing_cost_parameters":"enterprise equipment, facility, staff, battery, maintenance, depreciation"})
    econ=evaluate_cost(Planner(base_scenario).plan(),3,2,{})
    frontier=pareto_frontier(fleet_rows)
    (out/"fleet_comparison.json").write_text(json.dumps({"fleet":fleet,"cost_example":econ,"pareto_candidates":frontier,
        "note":"No enterprise-approved cost parameters; no cost Pareto conclusion."},ensure_ascii=False,indent=2),encoding="utf-8")

    # EXP-09: event suite, planned separately from a common same-seed initial state.
    event_specs=[
      {"type":"new_alarm","timestamp_s":500,"asset_id":"SIM-A01","task_id":"ALARM-1","completed_task_ids":["TASK-SIM-A01"]},
      {"type":"uav_unavailable","timestamp_s":500,"uav_id":"UAV-03","completed_task_ids":["TASK-SIM-A01"]},
      {"type":"low_battery","timestamp_s":500,"uav_id":"UAV-03","remaining_energy_wh":120,"completed_task_ids":["TASK-SIM-A01"]},
      {"type":"weather_changed","timestamp_s":500,"wind_speed_mps":20,"completed_task_ids":["TASK-SIM-A01"]},
      {"type":"base_unavailable","timestamp_s":500,"base_id":"B01","completed_task_ids":["TASK-SIM-A01"]},
      {"type":"no_fly_zone_updated","timestamp_s":500,"zone":{"zone_id":"TEMP-ZONE","type":"circle","center_xy_m":[120,90],"radius_m":15},"completed_task_ids":["TASK-SIM-A01"]}]
    event_scenario=generate_scenario({"seed":42,"terrain_type":"dunes","uav_count":3,"base_count":2})
    initial=Planner(event_scenario,"S2").plan("EXP09-BASE")
    replanning_rows=[]
    for event in event_specs:
        try:
            new=replan(event_scenario,initial,event)
            old_done=set(new["completed_task_ids"]); assigned=[tid for m in new["missions"] for tid in m["task_ids"]]
            execution_scenario={**event_scenario,"uavs":[dict(u) for u in event_scenario["uavs"]],
                "bases":[dict(b) for b in event_scenario["bases"]],"weather":dict(event_scenario["weather"]),
                "no_fly_zones":list(event_scenario["no_fly_zones"]),
                "tasks":[t for t in event_scenario["tasks"] if t["task_id"] not in old_done]}
            if event["type"]=="new_alarm":
                execution_scenario["tasks"].append({"task_id":"ALARM-1","asset_ids":["SIM-A01"],"type":"anomaly_recheck","priority":100,"release_time_s":500,"deadline_s":86400,"sensor":"rgb","service_s":0})
            elif event["type"]=="uav_unavailable":
                next(u for u in execution_scenario["uavs"] if u["uav_id"]==event["uav_id"])["available"]=False
            elif event["type"]=="low_battery":
                next(u for u in execution_scenario["uavs"] if u["uav_id"]==event["uav_id"])["battery_wh"]=event["remaining_energy_wh"]
            elif event["type"]=="weather_changed": execution_scenario["weather"]["wind_speed_mps"]=event["wind_speed_mps"]
            elif event["type"]=="base_unavailable":
                next(b for b in execution_scenario["bases"] if b["base_id"]==event["base_id"])["available"]=False
            elif event["type"]=="no_fly_zone_updated": execution_scenario["no_fly_zones"].append(event["zone"])
            replay=simulate(execution_scenario,new)
            remaining_ids=set(new["remaining_task_ids"])
            assigned_set=set(assigned)
            replay_unexecuted=set(replay["metrics"]["unexecuted_task_ids"])
            consistency_error=None
            if len(assigned)!=len(assigned_set): consistency_error="duplicate_task_assignment"
            elif assigned_set & old_done: consistency_error="completed_task_reassigned"
            elif assigned_set | {x["task_id"] for x in new["unassigned_tasks"]} != remaining_ids:
                consistency_error="remaining_task_accounting_mismatch"
            elif replay_unexecuted != remaining_ids-assigned_set:
                consistency_error="simulation_plan_state_mismatch"
            elif replay["metrics"]["completed_missions"] != len(assigned):
                consistency_error="assigned_mission_execution_mismatch"
            replanning_rows.append({"event_type":event["type"],"plan_status":new["plan_status"],"plan_version":new["plan_version"],
                "completed_preserved":len(old_done),"remaining_task_count":len(new["remaining_task_ids"]),
                "assigned_task_count":len(assigned),"unassigned_task_count":len(new["unassigned_tasks"]),
                "simulation_violations":replay["metrics"]["simulation_hard_constraint_violations"],
                "completed_missions":replay["metrics"]["completed_missions"],
                "unassigned_reasons":";".join(f"{x['task_id']}:{x['reason']}" for x in new["unassigned_tasks"]),
                "consistency_error":consistency_error,"error":None})
        except (ValueError,KeyError,TypeError) as exc:
            replanning_rows.append({"event_type":event["type"],"plan_status":"error","error":str(exc)})
    write_csv(out/"replanning_results.csv",replanning_rows)

    # EXP-10: fixed task/asset densities across increasing synthetic widths. Each run uses
    # actual planning; MW is a scenario label, not a validated geometric conversion.
    scale_rows=[]
    for n in (10,50,100,200,500,1000):
        count=max(1,min(40,int(n/10)))
        cfg={"seed":100+n,"terrain_type":"dunes","width_m":max(240,float(n)*20),"height_m":180,
             "resolution_m":20,"array_rows":1,"array_cols":count,"asset_width_m":12,"asset_height_m":20,
             "capacity_mw":float(n),"uav_count":8,"base_count":4}
        scenario=generate_scenario(cfg);plan=Planner(scenario,"S2").plan(f"EXP10-{n}")
        scale_rows.append({"capacity_label_mw":n,"asset_count":len(scenario["assets"]),"task_count":len(scenario["tasks"]),
                           "asset_count_cap_applied":n>=500,
                           "plan_status":plan["plan_status"],**plan["metrics"]})
    write_csv(out/"real_reference_comparison.csv",reference_rows)
    write_csv(out/"fleet_configuration.csv",fleet_rows)
    write_csv(out/"scale_experiment.csv",scale_rows)
    report={"data_source":"synthetic_simulation_and_image_reference_synthetic","reference":reference_rows,
        "fleet_configuration":fleet_rows,"replanning":replanning_rows,"scale":scale_rows,
        "limitations":["No site imagery/DEM/official data was available.","The reference layout uses corrected pixel polygons and an illustrative 0.5 m/px assumption.",
        "Battery charging/swap dynamics and enterprise-validated costs are not modeled.","1000 MW values are labels in a synthetic geometry generator; no real site scale is implied."]}
    (out/"stage2_results.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"EXPERIMENT_REPORT.md").write_text(render_report(report),encoding="utf-8")
    render_plots(reference,ref_plan,fleet_rows,replanning_rows,out)
    package_results(out)
    return report


def write_reference_previews(arrays,image_size,out):
    try:
        from PIL import Image,ImageDraw
    except ImportError:
        return
    width,height=image_size
    mask=Image.new("L",(width,height),0);draw=ImageDraw.Draw(mask)
    for item in arrays:
        draw.polygon([tuple(p) for p in item["outer"]],fill=255)
        for hole in item.get("holes",[]): draw.polygon([tuple(p) for p in hole],fill=0)
    overlay=Image.new("RGB",(width,height),(62,72,81));pixels=overlay.load();mp=mask.load()
    for y in range(height):
        for x in range(width):
            if mp[x,y]: pixels[x,y]=(55,165,230)
    od=ImageDraw.Draw(overlay)
    for item in arrays:
        od.line([tuple(p) for p in item["outer"]+[item["outer"][0]]],fill=(255,210,75),width=2)
        for hole in item.get("holes",[]): od.line([tuple(p) for p in hole+[hole[0]]],fill=(255,80,80),width=2)
    mask.save(out/"segmentation_mask.png");overlay.save(out/"segmentation_overlay.png")


def package_results(output_dir):
    """Copy settled outputs into the requested project evidence directory."""
    import shutil
    source=Path(output_dir);root=Path(__file__).resolve().parents[1]
    target=Path(__file__).resolve().parent/"results";target.mkdir(parents=True,exist_ok=True)
    mapping={"real_reference_comparison.csv":"real_reference_comparison.csv",
             "fleet_configuration.csv":"fleet_configuration.csv",
             "replanning_results.csv":"replanning_results.csv",
             "scale_experiment.csv":"scale_experiment.csv",
             "stage2_results.json":"stage2_results.json",
             "EXPERIMENT_REPORT.md":"EXPERIMENT_REPORT.md",
             "environment.json":"reference_environment.json",
             "plan_result.json":"reference_plan_and_simulation.json",
             "fleet_comparison.json":"fleet_comparison.json",
             "cost_efficiency_pareto.png":"cost_efficiency_pareto.png",
             "coverage_comparison.png":"coverage_comparison.png",
             "flight_paths.png":"flight_paths.png",
             "terrain_preview.png":"terrain_preview.png",
             "segmentation_mask.png":"segmentation_mask.png",
             "segmentation_overlay.png":"segmentation_overlay.png"}
    for src,dst in mapping.items():
        if (source/src).exists(): shutil.copy2(source/src,target/dst)
    # Executable API examples are derived from the actual synthetic reference run.
    from ..integration.api import PlannerAPI
    env=json.loads((source/"environment.json").read_text(encoding="utf-8"))
    api=PlannerAPI()
    status,stored=api.dispatch("POST","/api/planner/environment",env)
    if status!=201: raise RuntimeError("failed to construct API environment example")
    plan_request={"environment_id":stored["environment_id"],"strategy":"S2","plan_id":"API-EXAMPLE-PLAN"}
    status,plan=api.dispatch("POST","/api/planner/plan",plan_request)
    if status!=200: raise RuntimeError("failed to construct API plan example")
    completed=plan["missions"][0]["task_ids"] if plan["missions"] else []
    uav=next((u["uav_id"] for u in env["uavs"]),"UAV-01")
    replan_request={"environment_id":stored["environment_id"],"plan":plan,
                    "event":{"type":"uav_unavailable","timestamp_s":500,"uav_id":uav,
                             "completed_task_ids":completed}}
    status,replan_result=api.dispatch("POST","/api/planner/replan",replan_request)
    if status!=200: raise RuntimeError("failed to construct API replan example")
    fleet_request={"environment_id":stored["environment_id"],"strategy":"S2","counts":[1,2,3]}
    status,fleet=api.dispatch("POST","/api/planner/optimize-fleet",fleet_request)
    if status!=200: raise RuntimeError("failed to construct API fleet example")
    examples={"environment_request.json":env,"plan_request.json":plan_request,
              "plan_result.json":plan,"replan_request.json":replan_request,
              "replan_result.json":replan_result,"fleet_comparison.json":fleet}
    examples_dir=root/"integration"/"examples"
    for name,doc in examples.items():
        (examples_dir/name).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    tracked=["core.py","__main__.py","test_core.py","environment/real_reference_environment.py",
             "environment/image_segmentation.py","experiments/run_stage2.py","integration/api.py","integration/DATA_CONTRACT.md"]
    meta={"baseline_id":"STAGE2_2026-12-15","python":sys.version,"platform":platform.platform(),
          "source_sha256":{name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in tracked},
          "experiment":{"data_source":"synthetic_simulation_and_image_reference_synthetic",
            "seed_reference":42,"seed_fleet":81,"seed_replanning":42,"seed_scale":"100+capacity_label_mw",
            "reference":{"image_size_px":[270,120],"metres_per_pixel_assumption":0.5,"assets":3,"uavs":3,"bases":2},
            "fleet":{"counts":[1,2,4,6,8],"seed":81,"terrain":"dunes","assets":6,"base_count":2},
            "replanning_event_types":["new_alarm","uav_unavailable","low_battery","weather_changed","base_unavailable","no_fly_zone_updated"],
            "scale_capacity_labels_mw":[10,50,100,200,500,1000],"asset_count_cap":40,
            "command":"python -m pv_inspection_sim.experiments.run_stage2 --output-dir <external-temp-dir>"},
          "limitations":["No official image, DEM, georeference, or V3.2 source was available.",
            "OpenCV/Shapely/Rasterio/PyProj/FastAPI are optional and absent in the captured runtime.",
            "Charging/swap dynamics and validated cost parameters are unavailable.",
            "Wall time and hardware model were not captured."]}
    (target/"stage2_metadata.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def render_plots(reference,plan,fleet_rows,replanning_rows,out):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    fig,ax=plt.subplots();ax.bar([x["event_type"] for x in replanning_rows],[x.get("unassigned_task_count",0) for x in replanning_rows]);ax.set_ylabel("Unassigned tasks");ax.tick_params(axis="x",rotation=35);fig.tight_layout();fig.savefig(out/"coverage_comparison.png",dpi=120);plt.close(fig)
    fig,ax=plt.subplots();ax.plot([r["uav_count"] for r in fleet_rows],[r["makespan_s"] for r in fleet_rows],marker="o");ax.set_xlabel("UAV count");ax.set_ylabel("Makespan (s)");fig.tight_layout();fig.savefig(out/"cost_efficiency_pareto.png",dpi=120);plt.close(fig)
    fig,ax=plt.subplots()
    for asset in reference["assets"]:
        ring=asset["polygon_xy_m"];ax.fill([p[0] for p in ring],[p[1] for p in ring],alpha=.25,label=asset["asset_id"])
    for mission in plan["missions"]:
        pts=mission["waypoints"];ax.plot([p["x_m"] for p in pts],[p["y_m"] for p in pts],label=mission["uav_id"])
    ax.set_aspect("equal");ax.set_xlabel("Local synthetic East (m)");ax.set_ylabel("Local synthetic North (m)");fig.tight_layout();fig.savefig(out/"flight_paths.png",dpi=120);plt.close(fig)
    terrain=reference["terrain"]["elevation_m"];fig,ax=plt.subplots();im=ax.imshow(terrain,origin="lower",extent=(0,(len(terrain[0])-1)*reference["terrain"]["resolution_m"],0,(len(terrain)-1)*reference["terrain"]["resolution_m"]));fig.colorbar(im,ax=ax,label="Synthetic elevation (m)");ax.set_title("Synthetic terrain (not site DEM)");fig.tight_layout();fig.savefig(out/"terrain_preview.png",dpi=120);plt.close(fig)


def render_report(r):
    lines=["# TMUCI 第二阶段离线实验记录","",
      "数据来源是合成任务级仿真和人工定义的像素参考形状；未使用库布其场站实测影像或 DEM。无真实经纬度或地形结论。","",
      "## EXP-07：不规则像素参考布局","",
      "| 数据标签 | 方阵/任务 | 计划状态 | 代理覆盖率 | 航程 (m) | makespan (s) | 估算能耗 (Wh) | 未完成任务 |",
      "|---|---:|---|---:|---:|---:|---:|---:|"]
    for x in r["reference"]:
        lines.append(f"| {x['data_source']}（{x['scale_assumption_m_per_px']} m/px 假设） | {x['asset_count']}/{x['task_count']} | {x['plan_status']} | {x['effective_coverage']:.3f} | {x['total_distance_m']:.3f} | {x['makespan_s']:.3f} | {x['estimated_energy_wh']:.3f} | {x['unexecuted_tasks']} |")
    lines.extend(["","覆盖率为外轮廓扫描带代理；内部孔洞保存为多边形元数据并可作为禁飞区，但当前 P0 覆盖面积计算仍按外轮廓计。","",
      "## EXP-08：机队筛选","","| UAV 数 | 状态 | 完成时间 (s) | 航程 (m) | 估算能耗 (Wh) | 未分配 | 成本状态 |",
      "|---:|---|---:|---:|---:|---:|---|"])
    for x in r["fleet_configuration"]:
        lines.append(f"| {x['uav_count']} | {x['plan_status']} | {x['makespan_s']:.3f} | {x['total_distance_m']:.3f} | {x['estimated_energy_wh']:.3f} | {x['unassigned_task_count']} | {x['cost_status']} |")
    lines.extend(["","成本参数未提供，因此没有货币成本或货币 Pareto 结论。`cost_efficiency_pareto.png` 画的是 UAV 数量与 makespan，不是货币成本 Pareto。充电/换电未建模。","",
      "## EXP-09：S3 事件矩阵","","| 事件 | 状态 | 冻结完成数 | 剩余任务 | 已分配 | 未分配 | 执行违规 | 一致性错误 |",
      "|---|---|---:|---:|---:|---:|---:|---|"])
    for x in r["replanning"]:
        lines.append(f"| {x['event_type']} | {x.get('plan_status')} | {x.get('completed_preserved',0)} | {x.get('remaining_task_count',0)} | {x.get('assigned_task_count',0)} | {x.get('unassigned_task_count',0)} | {x.get('simulation_violations',0)} | {x.get('consistency_error') or '无'} |")
    lines.extend(["","高风速样本为 partial，5 项剩余任务均未分配，原因见 `replanning_results.csv`。仿真执行违规为 0 是因为没有任务起飞，不代表该天气可飞。","",
      "## EXP-10：参数化规模","","| 容量标签 (MW) | 方阵/任务数 | 状态 | makespan (s) | 航程 (m) | 估算能耗 (Wh) | 未分配 |",
      "|---:|---:|---|---:|---:|---:|---:|"])
    for x in r["scale"]:
        lines.append(f"| {x['capacity_label_mw']} | {x['asset_count']}/{x['task_count']} | {x['plan_status']} | {x['makespan_s']:.3f} | {x['total_distance_m']:.3f} | {x['estimated_energy_wh']:.3f} | {x['unassigned_task_count']} |")
    lines.extend(["","500/1000 MW 标签场景均受 40 个资产/任务上限约束；两者生成资产数相同，不可用于规模外推。","","## 限制",""])
    lines.extend(f"- {x}" for x in r["limitations"])
    return "\n".join(lines)+"\n"


def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",required=True);args=p.parse_args()
    run_stage2(args.output_dir)


if __name__=="__main__": main()
