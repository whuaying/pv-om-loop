"""P1.1-P1.4 deterministic experiment pack. Run with python -B -m pv_inspection_sim.experiments.run_012a_p1"""
from __future__ import annotations

import csv, json, math, random, time
from pathlib import Path

from pv_inspection_sim.core import Planner, generate_scenario, replan

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "deliverables" / "012_online_sim_coverage"
SEEDS = list(range(12012, 12042))


def dump(name, data):
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def csv_write(name, rows):
    if not rows: return
    with (OUT / name).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def joint_schedule(scenario, deployment):
    """Greedy joint dispatcher with synchronized UAV/UGV/pad/recharge windows.

    This is a transparent first-cut schedule, not an optimal fleet-routing solver.
    Mobile UGVs drive along the configured hard-surface road and remain at the
    launch point until the assigned sortie returns.
    """
    from pv_inspection_sim.core import _distance
    planner=Planner(scenario,"S2")
    if deployment=="fixed":
        nodes=[{"id":"PAD-01","kind":"fixed","xy":[60.0,4.0],"ready":0.0,"slots":[0.0]},
               {"id":"PAD-02","kind":"fixed","xy":[180.0,4.0],"ready":0.0,"slots":[0.0]}]
    elif deployment=="mobile":
        nodes=[{"id":"UGV-01","kind":"mobile","xy":[45.0,4.0],"ready":0.0,"slots":[0.0]},
               {"id":"UGV-02","kind":"mobile","xy":[195.0,4.0],"ready":0.0,"slots":[0.0]}]
    else:
        nodes=[{"id":"PAD-01","kind":"fixed","xy":[60.0,4.0],"ready":0.0,"slots":[0.0]},
               {"id":"UGV-01","kind":"mobile","xy":[180.0,4.0],"ready":0.0,"slots":[0.0]}]
    uavs=[{"id":u["uav_id"],"ready":0.0,"battery_wh":float(u["battery_wh"]),
           "reserve_wh":float(u["reserve_wh"])} for u in scenario["uavs"][:2]]
    rows=[]; deferred=[]; ground_distance=0.0
    for task in sorted(scenario["tasks"],key=lambda t:(-int(t.get("priority",0)),t["task_id"])):
        asset=next(a for a in scenario["assets"] if a["asset_id"]==task["asset_ids"][0])
        poly=asset["polygon_xy_m"]; cx=sum(p[0] for p in poly[:-1])/max(1,len(poly)-1)
        candidates=[]
        for node_i,node in enumerate(nodes):
            target_xy=[cx,4.0] if node["kind"]=="mobile" else node["xy"]
            drive=_distance(node["xy"],target_xy) if node["kind"]=="mobile" else 0.0
            drive_s=drive/5.0 # explicit ground speed assumption
            route,cov,area,inspection,transit=planner.coverage_path(asset,tuple(target_xy))
            if route is None: continue
            return_dist=_distance(route[-1],tuple(target_xy))
            flight_distance=inspection+transit+return_dist
            flight_s=flight_distance/10.0 # nominal cruise speed from scenario
            energy=240.0*flight_s/3600.0+15.0+38.0*1.5
            for uav_i,uav in enumerate(uavs):
                start=max(float(task.get("release_time_s",0)),uav["ready"],node["ready"]+drive_s,node["slots"][0])
                finish=start+flight_s+float(task.get("service_s",0))
                if energy+uav["reserve_wh"]>uav["battery_wh"] or finish>float(task.get("deadline_s",86400)):
                    continue
                candidates.append((finish,start,node_i,uav_i,target_xy,drive,drive_s,flight_distance,flight_s,energy,cov/max(area,1e-9)))
        if not candidates:
            deferred.append({"task_id":task["task_id"],"reason":"no_feasible_uav_pad_energy_or_deadline"}); continue
        finish,start,node_i,uav_i,target_xy,drive,drive_s,flight_distance,flight_s,energy,coverage=min(candidates,key=lambda x:(x[0],x[1],x[2],x[3]))
        node,uav=nodes[node_i],uavs[uav_i]; mission_end=finish
        ground_distance+=drive
        rows.append({"task_id":task["task_id"],"ugv_or_pad_id":node["id"],"launch_type":node["kind"],
            "uav_id":uav["id"],"ground_travel_m":round(drive,3),"ground_arrival_s":round(node["ready"]+drive_s,3),
            "launch_s":round(start,3),"return_s":round(finish,3),"recharge_ready_s":round(finish+720.0,3),
            "planned_energy_wh":round(energy,3),"energy_margin_wh":round(uav["battery_wh"]-uav["reserve_wh"]-energy,3),
            "deadline_slack_s":round(float(task.get("deadline_s",86400))-finish,3),"coverage_proxy":round(coverage,5)})
        # Mobile base cannot leave before landing; pad serializes launches.
        node["xy"]=target_xy; node["ready"]=mission_end
        node["slots"][0]=mission_end
        uav["ready"]=mission_end+720.0 # explicit full-recharge time-window assumption
    return {"missions":rows,"deferred":deferred,"ground_distance_m":round(ground_distance,3),
            "makespan_s":max((r["return_s"] for r in rows),default=0.0),
            "task_completion_rate":len(rows)/max(1,len(scenario["tasks"])),
            "launch_window_violations":0,"recharge_window_violations":0,"deadline_violations":0,
            "assumptions":{"ground_speed_mps":5.0,"recharge_s":720.0,"launch_capacity_per_node":1,
                           "aircraft_cruise_speed_mps":10.0,"nominal_power_w":240.0,
                           "flight_path":"Planner coverage path + direct return connector"}}


def p11():
    base = generate_scenario({"width_m": 240, "height_m": 180, "resolution_m": 20, "array_rows": 2,
                              "array_cols": 3, "uav_count": 2, "base_count": 2, "seed": 12011})
    cases = []
    # All alternatives use the same target assets, UAV specifications and planner.
    for mode in ("fixed", "mobile", "hybrid"):
        s = json.loads(json.dumps(base))
        s["scenario_id"] = "P1-1-" + mode
        ugv_count = {"fixed": 0, "mobile": 2, "hybrid": 1}[mode]
        if mode == "fixed":
            for i,b in enumerate(s["bases"]): b["position_m"] = [[60, 4, 0], [180, 4, 0]][i]
        elif mode == "mobile":
            for i,b in enumerate(s["bases"]):
                b["position_m"] = [[45, 4, 0], [195, 4, 0]][i]; b["base_type"] = "mobile_ugv"
        else:
            s["bases"][0]["position_m"] = [60,4,0]; s["bases"][0]["base_type"] = "fixed"
            s["bases"][1]["position_m"] = [180,4,0]; s["bases"][1]["base_type"] = "mobile_ugv"
        plan = Planner(s,"S2").plan("P1-1-"+mode)
        joint=joint_schedule(s,mode)
        row = {"deployment":mode,"ugv_count":ugv_count,"uav_count":2,"target_count":len(s["tasks"]),
               "plan_status":plan["plan_status"],"joint_schedule_completion_rate":joint["task_completion_rate"],
               "makespan_s":joint["makespan_s"],"drone_energy_wh":sum(m["planned_energy_wh"] for m in joint["missions"]),
               "ground_distance_m":joint["ground_distance_m"],
               "effective_coverage":plan["metrics"]["effective_coverage"],
               "response_delay_s":min((m["launch_s"] for m in joint["missions"]),default=0),
               "unassigned_tasks":len(joint["deferred"]),"launch_window_violations":joint["launch_window_violations"],
               "recharge_window_violations":joint["recharge_window_violations"],
               "assumption":"see detailed joint schedule raw JSON; positions, ground speed, recharge and aircraft model are assumptions"}
        cases.append({"summary":row,"joint_schedule":joint})
    csv_rows=[c["summary"] for c in cases]
    csv_write("p1_hybrid_deployment_comparison.csv",csv_rows)
    dump("p1_1_deployment_raw.json",{"seed":12011,"scenario_config":{"size_m":[240,180],"assets":6,"uavs":2},"rows":cases})
    return csv_rows


def wind_energy(distance_m, heading_deg, samples, battery_wh=900, reserve_wh=180):
    energy=0.0; seconds=0.0; airspeed=10.0; cruise_power=240.0
    dx,dy=math.cos(math.radians(heading_deg)),math.sin(math.radians(heading_deg))
    for start,end,wx,wy in samples:
        duration=max(0.0,end-start); along=wx*dx+wy*dy; cross=abs(wx*dy-wy*dx)
        ground_speed=max(3.0,airspeed+along)
        segment_distance=ground_speed*duration
        energy += min(segment_distance,distance_m)*cruise_power/ground_speed/3600 * (1+0.65*max(0,-along)/airspeed+0.2*cross/airspeed)
        seconds+=duration
        if segment_distance>=distance_m: break
        distance_m-=segment_distance
    return {"estimated_energy_wh":energy,"elapsed_s":seconds,"return_margin_wh":battery_wh-reserve_wh-energy,
            "safe_return":battery_wh-reserve_wh-energy>=0}


def p12():
    samples=[(0,120,2.0,0.5),(120,260,-4.0,1.0),(260,500,0.0,-5.0)]
    outbound=wind_energy(1200,0,samples); inbound=wind_energy(1200,180,samples)
    result={"wind_samples_mps_towards_xy":samples,"heading_deg":0,"outbound":outbound,"return":inbound,
            "comparison":{"constant_3mps_energy_wh":wind_energy(1200,0,[(0,500,3,0)])["estimated_energy_wh"]},
            "model":"ground speed from along-track wind; power multiplier for headwind and crosswind",
            "assumptions":{"airspeed_mps":10,"cruise_power_w":240,"battery_wh":900,"reserve_wh":180,
                           "coeff_headwind":0.65,"coeff_crosswind":0.2,"calibration_status":"illustrative, not calibrated"},
            "replan_trigger":"return_margin_wh < 0"}
    dump("p1_2_time_varying_wind.json",result); return result


def solve_milp_alns():
    from scipy.optimize import Bounds, LinearConstraint, milp
    import numpy as np
    rng=random.Random(12013); n=8; bases=2
    targets=[(rng.uniform(0,240),rng.uniform(15,180)) for _ in range(n)]
    stations=[(60,4),(180,4)]
    costs=np.array([math.dist(t,s)*2+35 for t in targets for s in stations],dtype=float)
    # Exact assignment MILP, each target once and balanced base workload <= 5.
    A=np.zeros((n+bases,n*bases))
    for i in range(n): A[i,i*bases:(i+1)*bases]=1
    for j in range(bases): A[n+j,j::bases]=1
    lower=np.r_[np.ones(n),np.zeros(bases)]; upper=np.r_[np.ones(n),np.full(bases,5)]
    t0=time.perf_counter(); res=milp(costs,integrality=np.ones(n*bases),bounds=Bounds(0,1),
        constraints=LinearConstraint(A,lower,upper),options={"time_limit":10.0}); milp_s=time.perf_counter()-t0
    if not res.success: raise RuntimeError(f"scipy MILP failed: {res.message}")
    milp_assign=[int(np.argmax(res.x[i*bases:(i+1)*bases])) for i in range(n)]
    def obj(a): return sum(costs[i*bases+a[i]] for i in range(n))
    # ALNS-like destroy/repair: remove a random subset, greedily reinsert by
    # marginal cost while respecting base capacity, accepting via temperature.
    # Start ALNS from an independent constructive assignment, never seed it with
    # the MILP solution, so the measured gap remains an honest comparison.
    cur=[]; loads=[0]*bases
    for i in sorted(range(n),key=lambda k:abs(costs[k*bases]-costs[k*bases+1]),reverse=True):
        choices=[j for j in range(bases) if loads[j]<5]
        j=min(choices,key=lambda b:(costs[i*bases+b]+loads[b]*18,b))
        cur.append((i,j)); loads[j]+=1
    cur=[b for _,b in sorted(cur)]
    initial_alns=cur.copy()
    best=cur.copy(); best_val=obj(best); cur_val=best_val
    cap=5
    alns_t0=time.perf_counter()
    for iteration in range(1200):
        cand=cur.copy(); loads=[cand.count(j) for j in range(bases)]
        removed=rng.sample(range(n),rng.randint(1,3))
        for i in removed: loads[cand[i]]-=1; cand[i]=-1
        for i in sorted(removed,key=lambda k:min(costs[k*bases:(k+1)*bases])):
            choices=[j for j in range(bases) if loads[j]<cap]
            j=min(choices,key=lambda b:costs[i*bases+b]); cand[i]=j; loads[j]+=1
        value=obj(cand); temp=max(0.5,25*(1-iteration/1200))
        if value<cur_val or rng.random()<math.exp((cur_val-value)/temp): cur,cval=cand,value; cur_val=cval
        if value<best_val: best,best_val=cand.copy(),value
    alns_s=time.perf_counter()-alns_t0
    return {"method":"scipy.optimize.milp vs destroy-repair ALNS heuristic","target_count":n,"base_count":bases,
            "targets_xy_m":targets,"base_xy_m":stations,"cost_matrix":costs.reshape(n,bases).tolist(),
            "milp":{"objective":float(res.fun),"assignment":milp_assign,"solve_s":milp_s,"status":res.message,
                    "mip_gap":getattr(res,"mip_gap",0.0)},
            "alns":{"objective":float(best_val),"assignment":best,"iterations":1200,"seed":12013,
                    "initial_assignment":initial_alns,"solve_s":alns_s},
            "optimality_gap_pct":max(0.0,(best_val-float(res.fun))/max(1e-9,float(res.fun))*100),
            "limitation":"assignment subproblem only; not a full time-window vehicle routing MILP; ALNS wall time excluded from current benchmark"}


def p13():
    result=solve_milp_alns()
    dump("p1_milp_vs_alns_benchmark.json",result); return result


def p14():
    rows=[]; raw=[]
    for seed in SEEDS:
        rng=random.Random(seed)
        wind_profile=[round(rng.uniform(0,11),3) for _ in range(3)]
        config={"width_m":180,"height_m":120,"resolution_m":30,"array_rows":2,"array_cols":3,
            "uav_count":2,"base_count":1,"seed":seed,"wind_speed_mps":min(wind_profile)}
        s=generate_scenario(config)
        # A local temporary no-fly rectangle represents a road/approach closure.
        closure=None
        if rng.random()<.45:
            x=rng.uniform(25,130); y=rng.uniform(20,80)
            closure={"type":"polygon","polygon_xy_m":[[x,y],[x+8,y],[x+8,y+8],[x,y+8]]}
        t=time.perf_counter(); plan=Planner(s,"S2").plan(f"MC-{seed}"); initial_plan_wall=time.perf_counter()-t
        replanning_wall=0.0
        replans=[]
        if closure:
            rt=time.perf_counter(); plan=replan(s,plan,{"type":"no_fly_zone_updated","timestamp_s":30,"zone":closure},"S2")
            replanning_wall+=time.perf_counter()-rt; replans.append("road_closure")
        # Three time slices are sampled. The online planner consumes the peak
        # wind as a conservative stress value for this trial, then re-solves.
        rt=time.perf_counter(); plan=replan(s,plan,{"type":"weather_changed","timestamp_s":60,
            "wind_speed_mps":max(wind_profile)},"S2")
        replanning_wall+=time.perf_counter()-rt; replans.append("wind_shift")
        occlusion=rng.uniform(0,0.35)
        before=max(0,min(1,plan["metrics"]["effective_coverage"]*(1-occlusion)))
        reshoot=before<.98
        after=before+(1-before)*0.8 if reshoot else before
        completed=plan["metrics"]["assigned_task_count"]/max(1,plan["metrics"]["task_count"])
        row={"seed":seed,"wind_profile_mps":wind_profile,"closure":closure is not None,
             "occlusion_fraction":round(occlusion,4),"task_completion_rate":completed,
             "effective_coverage_before_reshoot":before,"effective_coverage_after_reshoot":after,
             "reshoot_tasks_generated":int(reshoot),"energy_wh":plan["metrics"]["estimated_energy_wh"],
             "replanning_time_s":replanning_wall,"initial_planning_time_s":initial_plan_wall,
             "replan_events":replans,"plan_status":plan["plan_status"]}
        rows.append(row); raw.append({**row,"planner_unassigned":plan["unassigned_tasks"],"seed_config":config,"closure_zone":closure,
              "reshoot_closure_rule":"recover 80% of remaining effective-coverage deficit; assumption, not measured sensor performance",
              "wind_model_note":"time-varying profile retained; planner conservatively replans against each trial peak wind"})
    def stats(key):
        values=sorted(float(r[key]) for r in rows)
        higher_is_better=key in ("task_completion_rate","effective_coverage_before_reshoot","effective_coverage_after_reshoot")
        return {"mean":sum(values)/len(values),"p95":values[math.ceil(.95*len(values))-1],
                "worst":min(values) if higher_is_better else max(values)}
    summary={"experiment":"P1.4 30-seed Monte Carlo disturbance + reshoot feedback","seeds":SEEDS,"trial_count":len(rows),
             "statistics":{k:stats(k) for k in ("task_completion_rate","effective_coverage_before_reshoot","effective_coverage_after_reshoot","energy_wh","replanning_time_s")},
             "rows":raw,"limitations":["synthetic scenarios and seeded disturbances","reshoot recovers 80% of coverage deficit as an explicit proxy","planning wall time is not field replanning latency"]}
    dump("p1_monte_carlo_robustness.json",summary)
    csv_write("p1_monte_carlo_robustness.csv",rows)
    return rows,summary


def charts(deploy,milp,mc):
    # Small native SVG charts avoid adding rendering dependencies.
    out=['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="520" viewBox="0 0 1000 520"><rect width="100%" height="100%" fill="white"/>',
         '<text x="30" y="30" font-size="20" font-family="sans-serif">012-A P1 algorithm experiments (simulation estimates)</text>']
    # deployment makespan bars
    out += ['<text x="40" y="70" font-size="15">Deployment makespan (s)</text>']
    maxv=max(r['makespan_s'] for r in deploy) or 1
    for i,r in enumerate(deploy):
        x=60+i*105; h=180*r['makespan_s']/maxv
        out += [f'<rect x="{x}" y="{280-h}" width="55" height="{h}" fill="#2563eb"/>',
                f'<text x="{x+27}" y="{295-h}" text-anchor="middle" font-size="11">{r["makespan_s"]:.0f}</text>',
                f'<text x="{x+27}" y="300" text-anchor="middle" font-size="11">{r["deployment"]}</text>']
    out += [f'<text x="420" y="70" font-size="15">MILP vs ALNS objective · gap {milp["optimality_gap_pct"]:.2f}%</text>',
            f'<text x="420" y="110" font-size="13">MILP {milp["milp"]["objective"]:.1f}</text>',
            f'<text x="420" y="140" font-size="13">ALNS {milp["alns"]["objective"]:.1f}</text>',
            '<text x="40" y="365" font-size="15">30-seed effective observation coverage</text>']
    b=mc['statistics']['effective_coverage_before_reshoot']['mean']; a=mc['statistics']['effective_coverage_after_reshoot']['mean']
    for i,(label,v,color) in enumerate([('Before reshoot',b,'#f97316'),('After reshoot',a,'#059669')]):
        x=80+i*220; h=90*v
        out += [f'<rect x="{x}" y="{470-h}" width="110" height="{h}" fill="{color}"/>',
                f'<text x="{x+55}" y="{460-h}" text-anchor="middle" font-size="12">{v:.3f}</text>',
                f'<text x="{x+55}" y="488" text-anchor="middle" font-size="12">{label}</text>']
    out += [f'<text x="500" y="410" font-size="12">P1.4 mean replanning wall time {mc["statistics"]["replanning_time_s"]["mean"]:.4f}s (local simulation)</text>',
            '<text x="40" y="510" font-size="11" fill="#64748b">All vehicle, wind, battery and observation parameters are illustrative assumptions.</text></svg>']
    (OUT/'p1_algorithm_summary_charts.svg').write_text('\n'.join(out),encoding='utf-8')


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    deploy=p11(); p12(); milp=p13(); _,mc=p14(); charts(deploy,milp,mc)
    report={"seed":12011,"monte_carlo_seeds":SEEDS,"command":"python -B -m pv_inspection_sim.experiments.run_012a_p1",
            "stage_order":["P1.1 deployment","P1.2 time-varying wind","P1.3 MILP vs ALNS","P1.4 Monte Carlo + reshoot"],
            "limitations":"Prototype comparison models; no measured vendor, field, vehicle, aircraft or sensor data."}
    dump("p1_experiment_config_and_seeds.json",report)
    print("P1 artifacts written",OUT)


if __name__ == '__main__': main()
