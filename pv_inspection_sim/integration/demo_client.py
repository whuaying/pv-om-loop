"""Call the planner API (main station /api/planner/* or standalone mock) using checked-in JSON examples."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.request import Request,urlopen


def call(base_url,method,path,body=None):
    payload=None if body is None else json.dumps(body,ensure_ascii=False).encode("utf-8")
    req=Request(base_url.rstrip("/")+path,data=payload,method=method,
                headers={"Content-Type":"application/json; charset=utf-8"})
    with urlopen(req,timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--base-url",default="http://127.0.0.1:8765");parser.add_argument("--output-dir",required=True)
    args=parser.parse_args();examples=Path(__file__).parent/"examples";out=Path(args.output_dir);out.mkdir(parents=True,exist_ok=True)
    health=call(args.base_url,"GET","/api/planner/health")
    env=json.loads((examples/"environment_request.json").read_text(encoding="utf-8"))
    stored=call(args.base_url,"POST","/api/planner/environment",env)
    plan_req=json.loads((examples/"plan_request.json").read_text(encoding="utf-8"));plan_req["environment_id"]=stored["environment_id"]
    plan=call(args.base_url,"POST","/api/planner/plan",plan_req)
    result=call(args.base_url,"GET",f"/api/planner/result/{plan['plan_id']}")
    event={"type":"uav_unavailable","timestamp_s":300,"uav_id":env["uavs"][0]["uav_id"],
           "completed_task_ids":plan["missions"][0]["task_ids"] if plan["missions"] else []}
    replanned=call(args.base_url,"POST","/api/planner/replan",{"environment_id":stored["environment_id"],"plan":plan,"event":event})
    fleet=call(args.base_url,"POST","/api/planner/optimize-fleet",{"environment_id":stored["environment_id"],"counts":[1,2,4]})
    docs={"health.json":health,"environment.json":env,"plan_request.json":plan_req,"plan_result.json":result,
          "replan_request.json":{"environment_id":stored["environment_id"],"plan":plan,"event":event},
          "replan_result.json":replanned,"fleet_comparison.json":fleet}
    for name,doc in docs.items():(out/name).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"health":health,"plan_version":plan["plan_version"],"replan_version":replanned["plan_version"],
                      "fleet_candidates":len(fleet["candidates"])},ensure_ascii=False))


if __name__=="__main__":main()
