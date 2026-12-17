"""V4 single-site simulation adapter. No network calls or flight commands."""
import hashlib
import importlib
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
SHARED = ROOT/"teamkit"/"shared"
FLEET = {"U01":"1号机巢 / 大疆机场","U02":"2号机巢 / 自动巡检无人机"}


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def context(state, only=None):
    modules = {}
    ctx = dict(schemaVersion=1, modules=modules, assetRevision=state["assetBook"]["revision"])
    try:
        bundle={}
        if os.getenv("PVOM_CONTEXT"):
            bundle=json.loads(Path(os.environ["PVOM_CONTEXT"]).read_text(encoding="utf-8-sig"))
            bundle=bundle.get("data",bundle)
            if bundle["siteRevision"]!=bundle["site"]["siteRevision"] or bundle["siteId"]!=bundle["site"]["siteId"]:
                raise ValueError()
        site = bundle["site"] if bundle else json.loads((SHARED/"site.json").read_text(encoding="utf-8-sig"))
        ids = [a["id"] for a in site["arrays"]]
        devices = [d["id"] for d in site["fleet"]]
        lon,lat = site["originLonLat"]
        if (site["schemaVersion"] != 1 or site["frame"] != "ENU-m"
                or not (-180<=lon<=180 and -90<=lat<=90)
                or sorted(ids)!=sorted(a["id"] for a in state["arrays"])
                or sorted(devices)!=sorted(FLEET)):
            raise ValueError()
        for a in site["arrays"]:
            if len(a["sizeM"])!=2 or any(type(n) not in (float,int) or not math.isfinite(n) or n<=0 for n in a["sizeM"]):
                raise ValueError()
        for p in [a["center"] for a in site["arrays"]]+[d["dock"] for d in site["fleet"]]:
            if len(p)!=3 or not all(type(n) in (float,int) and math.isfinite(n) for n in p):
                raise ValueError()
        try:
            from teamkit.weather import provider as _wp
            live_as_of = _wp.as_of()
        except Exception:
            live_as_of = None
        # 在线模式由服务器提供当前 UTC（快照按 15 分钟整刻对齐）；烘焙快照/独立脚手架回退 request.asOf
        fallback_as_of = bundle["asOf"] if bundle else json.loads((SHARED/"request.json").read_text(encoding="utf-8-sig"))["asOf"]
        ctx.update(asOf=live_as_of or fallback_as_of,site=site,siteId=site["siteId"],siteRevision=site["siteRevision"])
        modules["场地"]=site["source"]
    except Exception:
        modules["场地"]="配置异常，暂停排程"
        return ctx
    for name,key,label in [("terrain","terrain","地形"),("gis","remote","遥感"),
                           ("scene","scene","三维"),("weather","forecast","天气")]:
        if only is not None and key not in only:
            continue
        try:
            data=bundle[key] if bundle else importlib.import_module("teamkit."+name+".provider").build(site)
            digest(data)
            if key=="remote" and sorted(f["properties"]["arrayId"] for f in data["geoJson"]["features"])!=sorted(ids):
                raise ValueError()
            if key=="terrain":
                grid=data["heightsM"]
                if not 2<=len(grid)<=100 or not 2<=len(grid[0])<=100 or len(data["originXY"])!=2 or not data["stepM"]>0:
                    raise ValueError()
                if any(len(row)!=len(grid[0]) or any(not math.isfinite(x) for x in row) for row in grid):
                    raise ValueError()
                if not all(math.isfinite(n) for n in data["originXY"]):
                    raise ValueError()
            if key=="forecast":
                from teamkit.terrain.planner import instant
                if not isinstance(data["windows"],list) or not data["windows"] or not data["revision"]:
                    raise ValueError()
                if instant(data["issuedAt"])>instant(data["fetchedAt"]):
                    raise ValueError()
                for w in data["windows"]:
                    if instant(w["start"])>=instant(w["end"]) or w["advisory"] not in ("normal","review","unknown"):
                        raise ValueError()
                    if w["advisory"]=="normal" and any(type(w.get(k)) not in (float,int) or w[k]<0 for k in ("wind10mMs","rainMm")):
                        raise ValueError()
            modules[label]="无模型，二维显示" if key=="scene" and not data.get("modelUrl") else data["source"]
            ctx[key]=data
        except Exception:
            modules[label]="不可用，暂停排程" if key in ("forecast","terrain") else "不可用，保留二维"
    return ctx


def jobs(state):
    tasks=[]
    for alarm in state["alarms"]:
        kind=alarm.get("scenario")
        if kind not in ("dust","fuse") or alarm["status"]!="活动" or not state["scenario"][kind]:
            continue
        if any(m.get("alarmId")==alarm["id"] and m["status"]!="completed" for m in state["missions"]):
            continue
        for area in (["A03"] if kind=="fuse" else state["scenario"].get("dirty",state["dustAreas"])):
            tasks.append(dict(id=alarm["id"]+"-"+area,alarmId=alarm["id"],arrayId=area,scenario=kind,
                              priority=1 if kind=="fuse" else 2,
                              reason="紧急低电流告警，优先定位" if kind=="fuse" else "积灰告警，分区复核"))
    return sorted(tasks,key=lambda j:(j["priority"],j["arrayId"]))


def version(state,ctx):
    return digest([ctx,jobs(state),sorted([m["id"],m["status"]=="completed"] for m in state["missions"])])


def preview(state,ctx,payload):
    if not all(k in ctx for k in ("terrain","site","forecast")):
        raise ValueError("场地、地形或预报不可用，请检查模块状态")
    for k in ("schemaVersion","siteId","siteRevision","assetRevision"):
        if payload.get(k,ctx[k])!=ctx[k]:
            raise ValueError("场地或台账版本不匹配")
    available=payload.get("available",list(FLEET))
    if not isinstance(available,list) or any(not isinstance(d,str) or d not in FLEET for d in available) or len(set(available))!=len(available):
        raise ValueError("设备编号无效")
    busy={m["drone"] for m in state["missions"] if m["status"]!="completed"}
    tasks=jobs(state)
    road=payload.get("road",0)
    if type(road) is not int or road not in (0,1,2):
        raise ValueError("道路状态无效")
    required=[a["id"] for a in ctx["site"]["arrays"]]
    if payload.get("survey") is True:
        tasks.extend(dict(id="survey-"+a,arrayId=a,scenario="survey",priority=3,reason="周期普查")
                     for a in required if a not in {j["arrayId"] for j in tasks})
    # Contract fixture requests are read-only. They can never authorize a commit.
    if "jobs" in payload:
        tasks=payload["jobs"]
        if not isinstance(tasks,list) or not 1<=len(tasks)<=100:
            raise ValueError("请提供 1 到 100 个模拟任务")
        seen=set()
        for j in tasks:
            if (not isinstance(j,dict) or not isinstance(j.get("id"),str) or not j["id"] or j["id"] in seen
                    or j.get("scenario") not in ("fuse","dust") or j.get("arrayId") not in [a["id"] for a in state["arrays"]]):
                raise ValueError("任务或方阵无效")
            if j["scenario"]=="fuse" and not any(x["id"]==j.get("stringId") and x["arrayId"]==j["arrayId"] for x in state["strings"]):
                raise ValueError("组串与方阵不匹配")
            seen.add(j["id"])
        tasks=sorted(tasks,key=lambda j:j["scenario"]!="fuse")
    try:
        from teamkit.terrain.planner import schedule
        ref=ctx.get("asOf")
        if "jobs" in payload:
            ref=payload["asOf"]
        devices=[d for d in available if FLEET[d] not in busy]
        result=schedule(ctx,tasks,devices,ref)
        if "jobs" not in payload:
            result.update(required=required,road=road,comparison=compare(ctx,tasks,devices,ref,road))
    except Exception as exc:
        raise ValueError("调度或预报格式异常，暂停派发") from exc
    return dict(schemaVersion=1,siteId=ctx["siteId"],siteRevision=ctx["siteRevision"],
                requestId=payload.get("requestId"),inputRevision=version(state,ctx),previewOnly=True,jobs=tasks,asOf=ref,
                source="mock",available=available,**result)


def compare(ctx,tasks,devices,ref,road):
    """Three budgets on identical required areas. Ground trips return to the depot."""
    from teamkit.terrain.planner import schedule
    required=[a["id"] for a in ctx["site"]["arrays"]]
    centers={a["id"]:a["center"] for a in ctx["site"]["arrays"]}
    origin=ctx["site"].get("groundOrigin",ctx["site"].get("groundOriginXY",[0,0]))
    if not isinstance(origin,list) or len(origin)<2 or not all(type(v) in (int,float) and math.isfinite(v) for v in origin[:2]):
        raise ValueError("地面班组出发点坐标无效")
    alerts={j["arrayId"] for j in tasks if j["scenario"]!="survey"}
    all_jobs=tasks+[dict(id="survey-"+a,arrayId=a,scenario="survey",priority=3,reason="周期普查")
                    for a in required if a not in {t["arrayId"] for t in tasks}]
    result=[]
    for mode in ("人工全检","无人机全检","分区协同"):
        air=[] if mode=="人工全检" else [j for j in all_jobs if mode=="无人机全检" or j["arrayId"] in alerts]
        flight=schedule(ctx,air,devices,ref)
        if mode=="分区协同" and road==2:
            air=all_jobs
            flight=schedule(ctx,air,devices,ref)
        ground=[a for a in required if a not in {j["arrayId"] for j in air}]
        driven=[] if road==2 else ground
        km=sum(2*(abs(centers[a][0]-origin[0])+abs(centers[a][1]-origin[1])+ (920 if road==1 else 0))/1000 for a in driven)
        ground_hours=km/20+len(driven)*.5
        routes=flight["routes"]
        covered=set(driven)|{r["arrayId"] for r in routes}
        # Ground-only mandatory work remains blocked when roads are closed.
        mandatory={j["arrayId"] for j in all_jobs if j.get("groundRequired")}
        missed=sorted((set(required)-covered)|mandatory)
        comparable_areas=sorted(covered)
        quality_ok=not (mode!="人工全检" and air and any(j.get("qualityRequired",False) for j in air))
        result.append(dict(mode=mode,km=round(km,3),ground=driven,missed=missed,workAreas=comparable_areas,qualityComparable=quality_ok,
                           feasible=not missed and not flight["pending"],pending=flight["pending"],
                           flights=len(routes),minutes=round(sum(r["endSec"]-r["startSec"] for r in routes)/60,2),
                           hours=round(ground_hours*2+flight["makespanSec"]/3600,3),
                           elapsed=round(max(ground_hours*60,flight["makespanSec"]/60),2)))
    return result
