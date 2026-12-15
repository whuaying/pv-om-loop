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
