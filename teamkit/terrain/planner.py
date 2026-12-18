"""A 组。preview 保留冻结样例，schedule 供主站离线仿真。"""
from datetime import datetime
from itertools import chain, groupby, permutations, product
from math import dist, isfinite

from .inspection import ENDURANCE_SEC, RESERVE, HeightGrid, sortie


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


def _window_seconds(weather, now):
    """只接受当前唯一、可用的预报窗口，不跨窗或穿过预报冲突区间。"""
    if not instant(weather["issuedAt"]) <= instant(weather["fetchedAt"]) <= now:
        return None
    windows = [(instant(w["start"]), instant(w["end"]), w) for w in weather["windows"]]
    active = [(end, w) for start, end, w in windows if start <= now < end]
    if len(active) != 1:
        return None
    end, slot = active[0]
    if slot.get("advisory") != "normal":
        return None
    for key in ("wind10mMs", "rainMm"):
        value = slot.get(key)
        if type(value) not in (float, int) or not isfinite(value) or value < 0:
            return None
    for start, _, _ in windows:
        if now < start < end:
            end = start
    return (end - now).total_seconds()


_PRIORITY = {"fuse": 0, "dust": 1, "survey": 2}


def _orders(ordered):
    """只在主站六方阵规模内枚举同级顺序，最多 6! 次。较大的只读请求保持稳定顺序。"""
    if len(ordered) > 6:
        yield ordered
        return
    groups = groupby(ordered, key=lambda job: job["scenario"])
    for order in product(*(permutations(group) for _, group in groups)):
        yield chain.from_iterable(order)


def _assign(jobs, devices, paths, limit):
    free = dict.fromkeys(devices, 0)
    routes, pending = [], []
    area_free = {}
    missed = [0] * len(_PRIORITY)
    for job in jobs:
        area = job["arrayId"]
        candidates = []
        reason = "BATTERY"
        for drone, ready in free.items():
            path = paths[area, job["scenario"], drone]
            duration = path["points"][-1]["tSec"]
            if duration > ENDURANCE_SEC * (1 - RESERVE):
                continue
            start = max(ready, area_free.get(area, 0))
            end = start + duration
            if end > limit:
                reason = "WINDOW_END"
                continue
            candidates.append((end, start, drone, path))
        if not candidates:
            pending.append(dict(jobId=job["id"], reason=reason))
            missed[_PRIORITY[job["scenario"]]] += 1
            continue
        end, start, drone, path = min(candidates)
        routes.append(dict(jobId=job["id"], arrayId=area, droneId=drone,
                           startSec=start, endSec=end, **path))
        free[drone] = area_free[area] = end
    makespan = max(free.values(), default=0)
    # 先按优先级逐级减少遗漏，覆盖相同时再比较总历时和航程。
    score = (*missed, makespan, round(sum(r["lengthM"] for r in routes), 2))
    return score, dict(routes=routes, pending=pending, makespanSec=makespan)


def schedule(ctx, jobs, devices, as_of):
    """主站预演。相同输入产生相同架次，派发、证据和工单由主站处理。"""
    weather = ctx["forecast"]
    limit = _window_seconds(weather, instant(as_of))
    grid = HeightGrid(ctx["terrain"])
    docks = {d["id"]: d["dock"] for d in ctx["site"]["fleet"]}
    arrays = {a["id"]: a for a in ctx["site"]["arrays"]}
    if len(set(devices)) != len(devices) or not set(devices) <= docks.keys():
        raise ValueError("设备重复或未知")
    if (len({j["id"] for j in jobs}) != len(jobs)
            or any(j["scenario"] not in _PRIORITY or j["arrayId"] not in arrays for j in jobs)):
        raise ValueError("任务重复或场景、方阵无效")

    ordered = sorted(jobs, key=lambda j: _PRIORITY[j["scenario"]])
    if not devices or limit is None or not jobs:
        reason = "NO_DEVICE" if not devices else "WEATHER_REVIEW"
        return dict(routes=[], pending=[dict(jobId=j["id"], reason=reason) for j in ordered],
                    weatherRevision=weather["revision"], makespanSec=0)

    # 候选几何只在本次请求中计算一次，不跨地形、天气、台账版本缓存。
    paths = {}
    for job in ordered:
        for drone in devices:
            key = job["arrayId"], job["scenario"], drone
            if key not in paths:
                paths[key] = sortie(grid, docks[drone], arrays[job["arrayId"]], job["scenario"])
    candidates = (_assign(order, devices, paths, limit) for order in _orders(ordered))
    _, result = min(candidates, key=lambda candidate: candidate[0])
    return dict(result, weatherRevision=weather["revision"])
