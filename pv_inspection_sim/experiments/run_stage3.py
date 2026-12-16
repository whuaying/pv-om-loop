"""Reproducible third-stage diagnosis, optimization, scale, economics and API runs.

All generated scenes are synthetic unless a separately supplied source image is
explicitly passed for EXP-11. Artifacts are copied into experiments/results.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import sys
import time
import tracemalloc
from pathlib import Path

from ..core import Planner, generate_scenario, optimize_joint, simulate
from ..integration.api import PlannerAPI
from ..integration.economics import evaluate_cost, pareto_frontier


def write_csv(path,rows):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");writer.writeheader();writer.writerows(rows)


def measured_plan(scenario,strategy,plan_id):
    tracemalloc.start();start=time.perf_counter()
    plan=Planner(scenario,strategy).plan(plan_id)
    planning=time.perf_counter()-start
    start=time.perf_counter();replay=simulate(scenario,plan);simulation=time.perf_counter()-start
    _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    plan["performance"]={"planning_wall_s":round(planning,6),"simulation_wall_s":round(simulation,6),
                         "peak_tracemalloc_bytes":peak,"process_peak_rss_bytes":_rss_bytes()}
    return plan,replay


def _rss_bytes():
    try:
        import psutil
        return int(psutil.Process().memory_info().rss)
    except ImportError:
        return None


def make_layout(task_count,*,seed=401,capacity_mw=10,terrain="dunes",uavs=4):
    # One task per array footprint. Footprint density/shape is declared, not
    # inferred from nameplate MW. Width grows to avoid overlap.
    cols=max(1,min(25,int(task_count**.5)))
    rows=(task_count+cols-1)//cols
    width=max(240.0,cols*24.0+24);height=max(180.0,rows*22.0+24)
    scenario=generate_scenario({"seed":seed,"terrain_type":terrain,"width_m":width,"height_m":height,
        "resolution_m":20,"array_rows":rows,"array_cols":cols,"asset_width_m":12,"asset_height_m":10,
        "capacity_mw":capacity_mw,"uav_count":uavs,"base_count":max(1,min(4,uavs//2)),
        "base_capacity":2,"fault_count":0,"priority_min":1,"priority_max":100})
    scenario["assets"]=scenario["assets"][:task_count]
    scenario["tasks"]=scenario["tasks"][:task_count]
    scenario["fault_ground_truth"]["faults"]=[]
    scenario["assumptions"]["requested_task_count"]=task_count
    scenario["assumptions"]["site_geometry_assumption"]="synthetic fixed array footprint and spacing; independent of capacity label"
    return scenario


def run_stage3(output_dir,real_image=None):
    out=Path(output_dir);out.mkdir(parents=True,exist_ok=True)
    results={"data_source":"synthetic_simulation_with_optional_user_image","seed":401}
    # EXP-11: a real image is only processed if a user-provided source exists.
    exp11={"experiment":"EXP-11","status":"blocked_missing_real_imagery","image_path":real_image,
           "data_source":"none","reason":"No user-provided satellite image/DEM/georeference found in workspace."}
    if real_image:
        from ..environment.image_segmentation import process_satellite_image
        processed_dir=out/"EXP11_processed"
        segmented,image_report=process_satellite_image(real_image,processed_dir)
        exp11={"experiment":"EXP-11","status":"image_processed_candidate_mask","image_path":str(real_image),
               "data_source":"user_provided_image_candidate_segmentation","asset_candidate_count":len(segmented["polygons_px"]),
               "processed_dir":str(processed_dir),"image_report":image_report,
               "warning":segmented["warning"],"georeference":"absent unless supplied separately"}
    results["EXP-11"]=[exp11]

    # EXP-12 strategy ablation on identical deterministic inputs.
    s=make_layout(12,seed=412,capacity_mw=10,terrain="hills",uavs=4)
    ablation=[]
    for strategy in ("S0","S1","S2","S4"):
        plan,replay=measured_plan(s,strategy,f"EXP12-{strategy}")
        ablation.append({"experiment":"EXP-12","strategy":strategy,"scenario_id":s["scenario_id"],
            "task_count":len(s["tasks"]),"plan_status":plan["plan_status"],**plan["metrics"],
            "planning_wall_s":plan["performance"]["planning_wall_s"],"simulation_wall_s":plan["performance"]["simulation_wall_s"],
            "peak_tracemalloc_bytes":plan["performance"]["peak_tracemalloc_bytes"],
            "execution_violations":replay["metrics"]["simulation_hard_constraint_violations"],
            "uav_metrics":plan["uav_metrics"]})
    joint,replay=measured_plan(s,"S4","EXP12-S4-JOINT")
    start=time.perf_counter();joint=optimize_joint(s,max_iterations=1);joint_s=time.perf_counter()-start
    ablation.append({"experiment":"EXP-12","strategy":"S4-JOINT","scenario_id":s["scenario_id"],
        "task_count":len(s["tasks"]),"plan_status":joint["plan_status"],**joint["metrics"],
        "planning_wall_s":round(joint_s,6),"simulation_wall_s":None,
        "peak_tracemalloc_bytes":None,"execution_violations":simulate(s,joint)["metrics"]["simulation_hard_constraint_violations"],
        "objective":joint["optimization"],"uav_metrics":joint["uav_metrics"]})
    results["EXP-12"]=ablation

    # EXP-13 nonuniform priority and complex terrain stress.
    stress=[]
    for terrain in ("hills","subsidence"):
        q=make_layout(30,seed=413,capacity_mw=20,terrain=terrain,uavs=4)
        for i,t in enumerate(q["tasks"]):
            t["priority"]=[100,80,60,40,20][i%5]
            t["deadline_s"]=1500+(i%4)*500
        plan,replay=measured_plan(q,"S4",f"EXP13-{terrain}")
        stress.append({"experiment":"EXP-13","terrain":terrain,"scenario_id":q["scenario_id"],
            "task_count":len(q["tasks"]),"plan_status":plan["plan_status"],**plan["metrics"],
            "planning_wall_s":plan["performance"]["planning_wall_s"],"simulation_wall_s":plan["performance"]["simulation_wall_s"],
            "execution_violations":replay["metrics"]["simulation_hard_constraint_violations"],
            "unassigned_reasons":plan["unassigned_tasks"],"uav_metrics":plan["uav_metrics"]})
    results["EXP-13"]=stress

    # EXP-14 uncapped task count matrix; wall/memory observations are retained
    # even for partial plans. Capacity is independently declared as a label and
    # is not converted to task count here.
    scale=[]
    for task_count,uav_count in zip((20,50,100,200,500,1000),(1,2,4,8,16,16)):
        q=make_layout(task_count,seed=500+task_count,capacity_mw=10,terrain="dunes",uavs=uav_count)
        p,r=measured_plan(q,"S2",f"EXP14-N{task_count}-U{uav_count}")
        scale.append({"experiment":"EXP-14","requested_tasks":task_count,"actual_tasks":len(q["tasks"]),
            "uav_count":uav_count,"capacity_mw":None,"capacity_mapping":"not applied to task-count sweep",
            "site_width_m":q["assumptions"].get("synthetic_width_m",None) or (len(q["terrain"]["elevation_m"][0])-1)*q["terrain"]["resolution_m"],
            "site_height_m":(len(q["terrain"]["elevation_m"])-1)*q["terrain"]["resolution_m"],
            "plan_status":p["plan_status"],**p["metrics"],"planning_wall_s":p["performance"]["planning_wall_s"],
            "simulation_wall_s":p["performance"]["simulation_wall_s"],"peak_tracemalloc_bytes":p["performance"]["peak_tracemalloc_bytes"],
            "process_peak_rss_bytes":p["performance"]["process_peak_rss_bytes"],"failed_tasks":p["unassigned_tasks"]})
    results["EXP-14"]=scale
    capacity_rows=[]
    for capacity,arrays in zip((10,50,100,200,500,1000),(1,5,10,20,50,100)):
        q=make_layout(arrays,seed=600+capacity,capacity_mw=capacity,terrain="dunes",uavs=8)
        p,r=measured_plan(q,"S2",f"EXP14-C{capacity}")
        capacity_rows.append({"experiment":"EXP-14-CAPACITY","capacity_label_mw":capacity,
            "assumed_nominal_mw_per_array":10,"asset_count":len(q["assets"]),"task_count":len(q["tasks"]),
            "capacity_to_layout_mapping":"explicit synthetic assumption: 10 MW per array; not a measured site conversion",
            "plan_status":p["plan_status"],**p["metrics"],"planning_wall_s":p["performance"]["planning_wall_s"],
            "simulation_wall_s":p["performance"]["simulation_wall_s"],"peak_tracemalloc_bytes":p["performance"]["peak_tracemalloc_bytes"],
            "failed_tasks":p["unassigned_tasks"]})
    results["EXP-14-capacity"]=capacity_rows

    # EXP-15 simulated cost sensitivity with explicit illustrative USD inputs.
    cost_rows=[]
    cost_params={"currency":"USD","uav_purchase_cost":12000,"base_facility_cost":5000,
        "staff_hour_cost":35,"battery_replacement_cost":180,"maintenance_cost_per_year":1200,
        "depreciation_years":5,"annual_missions":250,
        "energy_cost_per_kwh":0.18,"battery_cycles_per_sortie":0.01,"charging_time_s":3600,
        "swap_time_s":180,"spare_batteries_per_uav":2,"charger_capacity":2}
    for count in (1,2,4,8,16):
        q=make_layout(50,seed=515,capacity_mw=50,terrain="dunes",uavs=count)
        p,r=measured_plan(q,"S4",f"EXP15-U{count}")
        cost=evaluate_cost(p,count,len(q["bases"]),cost_params)
        # Add explicit electricity estimate and battery replacement proxy.
        mission_energy_kwh=p["metrics"]["estimated_energy_wh"]/1000
        mission_cost=cost["estimated_mission_cost"]
        annual_cost=cost["estimated_annual_cost"]
        cost_rows.append({"experiment":"EXP-15","uav_count":count,"base_count":len(q["bases"]),
            "plan_status":p["plan_status"],"makespan_s":p["metrics"]["makespan_s"],
            "effective_coverage":p["metrics"]["effective_coverage"],"total_distance_m":p["metrics"]["total_distance_m"],
            "estimated_energy_wh":p["metrics"]["estimated_energy_wh"],"sorties":len(p["missions"]),
            "battery_utilization_mean":sum(x["battery_utilization"] for x in p["uav_metrics"])/max(1,len(p["uav_metrics"])),
            "annual_cost_currency":cost["currency"],"estimated_annual_cost":round(annual_cost,2),
            "estimated_mission_cost":round(mission_cost,2),"cost_parameter_source":"simulation_assumption_not_enterprise_data",
            "cost_parameters":cost_params,"charging_time_s":cost_params["charging_time_s"],"swap_time_s":cost_params["swap_time_s"],
            "spare_batteries_per_uav":cost_params["spare_batteries_per_uav"],"charger_capacity":cost_params["charger_capacity"],
            "charging_queue_model":"reported availability assumptions only; planner turnaround queue not yet battery-charge simulation"})
    results["EXP-15"]=cost_rows
    frontier=pareto_frontier([{"status":"estimated","plan_status":x["plan_status"],
        "estimated_annual_cost":x["estimated_annual_cost"],"makespan_s":x["makespan_s"],**x} for x in cost_rows])

    # EXP-16 complete offline endpoint chain using exactly the service adapter.
    api=PlannerAPI();environment=s
    status,stored=api.dispatch("POST","/api/planner/environment",environment)
    plan_req={"environment_id":stored["environment_id"],"strategy":"S4","plan_id":"EXP16-PLAN"}
    plan_status,plan=api.dispatch("POST","/api/planner/plan",plan_req)
    get_status,get_result=api.dispatch("GET",f"/api/planner/result/{plan['plan_id']}")
    done=plan["missions"][0]["task_ids"] if plan["missions"] else []
    replan_req={"environment_id":stored["environment_id"],"plan":plan,
        "event":{"type":"uav_unavailable","timestamp_s":300,"uav_id":environment["uavs"][0]["uav_id"],"completed_task_ids":done}}
    replan_status,replan_result=api.dispatch("POST","/api/planner/replan",replan_req)
    fleet_status,fleet=api.dispatch("POST","/api/planner/optimize-fleet",{"environment_id":stored["environment_id"],"counts":[1,2,4]})
    end_to_end={"experiment":"EXP-16","environment_status":status,"plan_status_code":plan_status,
        "result_status":get_status,"replan_status":replan_status,"fleet_status":fleet_status,
        "plan_id":plan["plan_id"],"plan_version":plan["plan_version"],"replan_plan_id":replan_result["plan_id"],
        "replan_plan_version":replan_result["plan_version"],"simulation":simulate(environment,replan_result)["metrics"],
        "data_source":environment["data_source"]}
    results["EXP-16"]=[end_to_end]
    results["cost_pareto"]=frontier
    results["limitations"]=["EXP-11 is blocked unless the caller supplies an actual imagery path.",
       "EXP-14 scales task count and geometry only; it does not establish real plant MW conversion.",
       "EXP-15 costs are illustrative USD assumptions; charging duration and queue are reported but not yet coupled to mission scheduling.",
       "All simulations remain task-level and are not field or flight safety evidence."]
    (out/"stage3_results.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"EXP-11_16_REPORT.md").write_text(render_report(results),encoding="utf-8")
    write_csv(out/"EXP12_ablation.csv",[{k:v for k,v in r.items() if k!="uav_metrics" and k!="objective"} for r in ablation])
    write_csv(out/"EXP13_stress.csv",[{k:v for k,v in r.items() if k not in ("uav_metrics","unassigned_reasons")} for r in stress])
    write_csv(out/"EXP14_scale.csv",[{k:v for k,v in r.items() if k!="failed_tasks"} for r in scale])
    write_csv(out/"EXP14_capacity.csv",[{k:v for k,v in r.items() if k!="failed_tasks"} for r in capacity_rows])
    write_csv(out/"EXP15_economics.csv",[{k:v for k,v in r.items() if k!="cost_parameters"} for r in cost_rows])
    write_csv(out/"EXP16_api_e2e.csv",results["EXP-16"])
    write_csv(out/"uav_metrics.csv",[
       {"experiment":exp,"strategy":r.get("strategy",r.get("terrain","S4")),**u}
       for exp in ("EXP-12","EXP-13") for r in results[exp] for u in r.get("uav_metrics",[])])
    write_csv(out/"EXP11_imagery.csv",results["EXP-11"])
    render_plots(results,out)
    persist(out)
    return results


def render_report(r):
    lines=["# 第三阶段 EXP-11 至 EXP-16 运行结果","","所有未注明真实输入的场景均为合成仿真。",
      "","## EXP-11 真实影像接入",str(r["EXP-11"]),"",
      "## EXP-12 联合优化消融","|策略|任务|状态|代理覆盖|makespan s|距离 m|能耗 Wh|规划耗时 s|","|---|---:|---|---:|---:|---:|---:|---:|"]
    for x in r["EXP-12"]:
        lines.append(f"|{x['strategy']}|{x['task_count']}|{x['plan_status']}|{x['effective_coverage']}|{x['makespan_s']}|{x['total_distance_m']}|{x['estimated_energy_wh']}|{x['planning_wall_s']}|")
    lines.extend(["","## EXP-13 压力测试",str([{k:v for k,v in x.items() if k not in ('uav_metrics','unassigned_reasons')} for x in r['EXP-13']]),
      "","## EXP-14 规模测试","|请求任务|实际任务|UAV|状态|规划耗时 s|峰值内存 B|未分配|","|---:|---:|---|---|---:|---:|---:|"])
    for x in r["EXP-14"]:
        lines.append(f"|{x['requested_tasks']}|{x['actual_tasks']}|{x['uav_count']}|{x['plan_status']}|{x['planning_wall_s']}|{x['peak_tracemalloc_bytes']}|{x['unassigned_task_count']}|")
    lines.extend(["","## EXP-15 经济性（模拟 USD）",str([{k:v for k,v in x.items() if k!='cost_parameters'} for x in r['EXP-15']]),
      "","Pareto 候选：",str(r["cost_pareto"]),"","## EXP-16 API 端到端",str(r["EXP-16"]),"","## 限制"])
    lines.extend(f"- {x}" for x in r["limitations"])
    return "\n".join(lines)+"\n"


def render_plots(r,out):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:return
    exp12=r["EXP-12"]
    fig,ax=plt.subplots();ax.bar([x["strategy"] for x in exp12],[x["makespan_s"] for x in exp12]);ax.set_ylabel("Makespan (s)");fig.tight_layout();fig.savefig(out/"optimization_cycle_comparison.png",dpi=130);plt.close(fig)
    fig,ax=plt.subplots()
    for x in exp12:
        for u in x.get("uav_metrics",[]): ax.scatter(x["strategy"],u["task_count"],label=u["uav_id"] if x["strategy"]=="S0" else None)
    ax.set_ylabel("Tasks per UAV");fig.tight_layout();fig.savefig(out/"uav_load_comparison.png",dpi=130);plt.close(fig)
    scale=r["EXP-14"];fig,ax=plt.subplots();ax.plot([x["actual_tasks"] for x in scale],[x["planning_wall_s"] for x in scale],marker="o");ax.set_xlabel("Tasks");ax.set_ylabel("Planning wall time (s)");fig.tight_layout();fig.savefig(out/"scale_performance.png",dpi=130);plt.close(fig)
    costs=r["EXP-15"];fig,ax=plt.subplots();ax.scatter([x["makespan_s"] for x in costs],[x["estimated_annual_cost"] for x in costs]);ax.set_xlabel("Makespan (s)");ax.set_ylabel("Estimated annual cost (USD; assumed inputs)");fig.tight_layout();fig.savefig(out/"equipment_cost_pareto.png",dpi=130);plt.close(fig)
    fig,ax=plt.subplots();ax.plot([x["uav_count"] for x in costs],[x["estimated_energy_wh"] for x in costs],marker="o");ax.set_xlabel("UAV count");ax.set_ylabel("Estimated energy (Wh)");fig.tight_layout();fig.savefig(out/"cycle_energy_comparison.png",dpi=130);plt.close(fig)


def persist(output):
    import shutil
    target=Path(__file__).resolve().parent/"results";target.mkdir(exist_ok=True)
    for p in Path(output).iterdir():
        if p.is_file():shutil.copy2(p,target/p.name)
    (target/"stage3_metadata.json").write_text(json.dumps({"python":sys.version,"platform":platform.platform(),
        "command":"python -m pv_inspection_sim.experiments.run_stage3 --output-dir <external-temp-dir>",
        "data_source":"synthetic_simulation; EXP-11 uses caller image only when supplied"},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir",required=True);p.add_argument("--real-image");a=p.parse_args()
    run_stage3(a.output_dir,a.real_image)


if __name__=="__main__":main()
