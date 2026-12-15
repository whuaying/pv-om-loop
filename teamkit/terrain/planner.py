"""A 组。仅演示字段、分机、排队和取消建议，不下发飞控。"""
from datetime import datetime
from math import dist


def instant(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("时间必须为 UTC，末尾带 Z")
    return datetime.fromisoformat(value[:-1]+"+00:00")


def preview(ctx, request):
    now = instant(request["asOf"])
    forecast = ctx["forecast"]
    slot = next((x for x in forecast["windows"] if instant(x["start"]) <= now < instant(x["end"])), None)
    docks = {d["id"]: d["dock"] for d in ctx["site"]["fleet"]}
    arrays = {a["id"]:a["center"] for a in ctx["site"]["arrays"]}
    free = {key: 0 for key in request["available"]}
    routes, pending = [], []
    for job in sorted(request["jobs"], key=lambda j: j["scenario"] != "fuse"):
        if not free or not slot or slot["advisory"] != "normal" or instant(forecast["fetchedAt"]) > now:
            pending.append(dict(jobId=job["id"], reason="NO_DEVICE" if not free else "WEATHER_REVIEW"))
            continue
        drone = min(free, key=lambda key:(free[key], key))
        start = free[drone]
        end = start + 60
        if end > (instant(slot["end"])-now).total_seconds():
            pending.append(dict(jobId=job["id"], reason="WINDOW_END"))
            continue
        dock = docks[drone]
        x,y,_ = arrays[job["arrayId"]]
        points = [dock, [dock[0],dock[1],30], [x,y,30], [x,y,30], [dock[0],dock[1],30], dock]
        routes.append(dict(jobId=job["id"], droneId=drone, arrayId=job["arrayId"],
                           startSec=start, endSec=end, lengthM=round(sum(map(dist,points,points[1:])),2),
                           points=[dict(tSec=t, enu=p) for t,p in zip((0,5,25,35,55,60),points)]))
        free[drone] = end
    return dict(requestId=request["requestId"], previewOnly=True, source="mock",
                weatherRevision=forecast["revision"], routes=routes, pending=pending)


def schedule(ctx, jobs, devices, as_of):
    """Main station replay. Fixed demo assumptions, no flight control."""
    from math import ceil, isfinite
    now=instant(as_of)
    weather=ctx["forecast"]
    windows=[w for w in weather["windows"] if instant(w["start"])<=now<instant(w["end"])]
    slot=windows[0] if len(windows)==1 else None
    valid=(slot and slot["advisory"]=="normal" and instant(weather["issuedAt"])<=instant(weather["fetchedAt"])<=now
           and all(type(slot.get(k)) in (float,int) and isfinite(slot[k]) and slot[k]>=0 for k in ("wind10mMs","rainMm")))
    docks={d["id"]:d["dock"] for d in ctx["site"]["fleet"]}
    centers={a["id"]:a["center"] for a in ctx["site"]["arrays"]}
    free={d:0 for d in devices}
    routes,pending=[],[]
    height=max(max(row) for row in ctx["terrain"]["heightsM"])+30
    for job in jobs:
        candidates=[]
        reason="NO_DEVICE" if not free else "WEATHER_REVIEW"
        if valid and free:
            reason="BATTERY"
            x,y,_=centers[job["arrayId"]]
            for d,start in free.items():
                dock=docks[d]
                leg=ceil(dist(dock[:2],[x,y])/8)
                hold=45 if job["scenario"]=="fuse" else 75
                duration=20+2*leg+hold
                if duration>1200*0.8:
                    continue
                end=start+duration
                if end>(instant(slot["end"])-now).total_seconds():
                    reason="WINDOW_END"
                    continue
                candidates.append((end,start,d,leg,hold))
        if not candidates:
            pending.append(dict(jobId=job["id"],reason=reason))
            continue
        end,start,d,leg,hold=min(candidates)
        dock=docks[d]
        up=[dock[0],dock[1],height]
        at=[x,y,height]
        points=[dock,up,at,at,up,dock]
        times=[0,10,10+leg,10+leg+hold,end-start-10,end-start]
        routes.append(dict(jobId=job["id"],arrayId=job["arrayId"],droneId=d,startSec=start,endSec=end,
                           lengthM=round(sum(map(dist,points,points[1:])),2),
                           points=[dict(tSec=t,enu=p) for t,p in zip(times,points)]))
        free[d]=end
    return dict(routes=routes,pending=pending,weatherRevision=weather["revision"],
                makespanSec=max(free.values(),default=0))
