"""Event-scoped diagnostic evidence. A missing channel never casts a vote."""
import math
import re

SOURCES = {"electric":"组串电流", "visible":"可见光", "thermal":"红外",
           "iv":"IV 曲线", "remote":"卫星遥感", "weather":"天气预报"}
LABELS = {"fuse":"疑似断路或接触异常", "dust":"疑似积灰或遮挡",
          "normal":"未发现对应异常", "review":"需人工复核"}
KEY = "platform:fusion"


def config(db):
    saved = db.get_meta(KEY, dict(revision=0, enabled=list(SOURCES), extra={}))
    return dict(**saved, sources={**SOURCES, **saved["extra"]})


def select(ids, catalog):
    if (not isinstance(ids, list) or any(not isinstance(k, str) or k not in catalog for k in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("存在未知或重复数据源")
    return ids


def configure(db, payload):
    current = config(db)
    if payload.get("revision") != current["revision"]:
        raise ValueError("配置已变更，请重新载入")
    extra = payload.get("extra", current["extra"])
    if not isinstance(extra, dict) or len(extra)>16:
        raise ValueError("最多扩展 16 个来源")
    for key, name in extra.items():
        if (not re.fullmatch("ext_[a-z][a-z0-9_]{0,23}", key)
                or not isinstance(name,str) or not 1 <= len(name.strip()) <= 24):
            raise ValueError("来源编号或名称不合规")
        if key in current["extra"] and current["extra"][key]!=name:
            raise ValueError("已有来源不可改名，请另建编号")
    names = [*SOURCES.values(), *(v.strip() for v in extra.values())]
    if len(set(names))!=len(names):
        raise ValueError("来源名称重复")
    enabled = select(payload.get("enabled"), {**SOURCES, **extra})
    with db.conn:
        for key in current["extra"].keys()-extra.keys():
            # Avoid reusing an earlier observation if an adapter is re-added later.
            suffix = ":"+key
            db.conn.execute("DELETE FROM meta WHERE k LIKE 'fusion:%' AND substr(k,?)=?",(-len(suffix),suffix))
        db.set_meta(KEY, dict(revision=current["revision"]+1, enabled=enabled, extra=extra))
    return config(db)


def record(db, payload, alarm, actor, stamp):
    cfg = config(db)
    key = payload.get("source")
    ref = payload.get("reference")
    signal = payload.get("signal")
    if not alarm or payload.get("alarmId")!=alarm["id"]:
        raise ValueError("请核对当前告警")
    if not isinstance(key,str) or key not in cfg["extra"] or key not in cfg["enabled"]:
        raise ValueError("请先启用扩展来源")
    if (not isinstance(ref,str) or not 1<=len(ref.strip())<=120 or not isinstance(signal,str)
            or signal not in LABELS):
        raise ValueError("请填写有效判读与证据编号")
    item = dict(signal=signal, reference=ref.strip(), actor=actor, ts=stamp, name=cfg["extra"][key])
    with db.conn:
        db.set_meta("fusion:"+alarm["id"]+":"+key, item)
    return item


def evaluate(cfg, enabled, kind, providers):
    rows = []
    votes = set()
    for key, name in cfg["sources"].items():
        row = dict(id=key, name=name, status="已停用", detail="不参与本次诊断")
        rows.append(row)
        if key not in enabled:
            continue
        try:
            sample = providers[key]()
            if not sample:
                row.update(status="缺数据", detail="本次无有效样本")
                continue
            signal, detail = sample
            if signal not in (*LABELS, "context") or not detail:
                raise ValueError()
            if signal!="context":
                votes.add(signal)
            row.update(status="辅助" if signal=="context" else "已采用", signal=signal, detail=detail)
        except Exception:
            row.update(status="异常", detail="样本不可用，已跳过")
    used = [r["id"] for r in rows if r["status"] in ("已采用","辅助")]
    direct = [r for r in rows if r["status"]=="已采用"]
    if not votes:
        verdict, reason = "review", "缺少直接证据，请补充测量或现场复核"
    elif len(votes)>1 or (votes-{"normal","review",kind}):
        verdict, reason = "review", "证据冲突或与告警不符，请核对采样对象和时间"
    elif "review" in votes:
        verdict, reason = "review", "异常特征不足以区分原因"
    else:
        verdict = next(iter(votes))
        reason = ("单源初筛" if len(direct)==1 else "多源一致") + " · " + "、".join(r["name"] for r in direct)
    return dict(revision=cfg["revision"], enabled=enabled, rows=rows, used=used,
                direct=len(direct), verdict=verdict, title=LABELS[verdict], reason=reason)


def dust_current(strings, areas):
    group = [x for x in strings if x["arrayId"] in areas]
    if not areas or {x["arrayId"] for x in group}!=set(areas):
        return
    for x in group:
        if not all(type(x[k]) in (float,int) and math.isfinite(x[k]) and x[k]>=0
                   for k in ("current","baseCurrent")) or not x["baseCurrent"]:
            return
    n = sum(x["current"]<.8*x["baseCurrent"] for x in group)
    return ("dust" if n==len(group) else "review" if n else "normal",
            f"{n}/{len(group)} 路电流低于各自基准的 80%")


def curve_sample(curve, reference):
    ratio = curve[0][1]/reference[0][1]
    if not math.isfinite(ratio) or ratio<0:
        return
    return ("fuse" if ratio<.5 else "dust" if ratio<.8 else "normal",
            f"模拟短路电流为基准的 {ratio:.1%}，按样例阈值初筛")


def contextual(ctx, key, areas):
    if key=="remote":
        remote = ctx.get("remote")
        if not remote:
            return
        props = [f["properties"] for f in remote["geoJson"]["features"]]
        items = [p for p in props if p["arrayId"] in areas and p["validFraction"]>0]
        if not items:
            return
        return "context", remote["source"]+" · "+ "、".join(
            p["arrayId"]+(" 植被待复查" if p["review"] else " 无植被复查标记") for p in items)
    forecast = ctx.get("forecast")
    if forecast:
        from teamkit.terrain.planner import instant
        window = next((w for w in forecast["windows"] if
                       instant(w["start"])<=instant(ctx["asOf"])<instant(w["end"])), None)
        if window and window["advisory"]!="unknown" and window.get("rainMm") is not None:
            return "context", f'{forecast["source"]} · {window["start"]} 起的预报窗口降水 {window["rainMm"]} mm'


def extension(db, alarm, key, name):
    item = db.get_meta("fusion:"+alarm["id"]+":"+key)
    if item and item["name"]==name:
        return item["signal"], f'{LABELS[item["signal"]]} · {item["reference"]} · {item["ts"]} · {item["actor"]}'

