"""Read-only evidence gateway. Never dispatches equipment commands."""
from datetime import datetime
from statistics import median
import math


def _normalize(irradiance, module_temp):
    """按辐照与组件温度折算到标准测试条件；与 backend/weather.py 同口径。

    返回 None 表示样本未携带气象字段（保持原判据行为）；ok=False 表示辐照不足。
    """
    if not (isinstance(irradiance, (int, float)) and math.isfinite(irradiance) and irradiance > 0):
        return None
    if irradiance < 200:
        return {"ok": False, "factor": None, "reason": "辐照不足"}
    mt = module_temp if isinstance(module_temp, (int, float)) and math.isfinite(module_temp) else 25.0
    return {"ok": True, "factor": (1000.0 / irradiance) / (1 + 0.0005 * (mt - 25.0)), "reason": ""}


def diagnose(payload):
    rows = payload.get("samples")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 5000:
        raise ValueError("需要 1 至 5000 个样本")
    def valid(x):
        return type(x) in (int,float) and math.isfinite(x) and 0 <= x <= 1000
    results = []
    previous = None
    run = 0
    last = None
    for row in rows:
        if not isinstance(row,dict):
            raise ValueError("样本应为对象")
        t = datetime.fromisoformat(str(row.get("ts","")).replace("Z","+00:00"))
        if previous is not None:
            if t.tzinfo != previous.tzinfo or t <= previous:
                raise ValueError("时间必须递增且时区一致")
            if (t-previous).total_seconds()>60:
                run=0
        previous=t
        value=row.get("current")
        peers=row.get("peers")
        nf=_normalize(row.get("irradiance"), row.get("moduleTemp"))
        factor=nf["factor"] if nf and nf["ok"] else None
        base=median(peers) if isinstance(peers,list) and len(peers)>=2 and all(valid(x) for x in peers) else None
        if base is not None:
            base=base*factor if factor else base
        reference=row.get("cleanCurrent")
        if reference is not None and valid(reference) and factor:
            reference=reference*factor
        norm_value = value * factor if factor and valid(value) else None
        cmp_value = norm_value if norm_value is not None else value
        if nf and not nf["ok"]:
            label="辐照不足"
        elif not valid(value) or not base or base<1:
            label="数据不足"
        elif cmp_value < .2*base:
            label="疑似断路"
        elif valid(reference) and reference>1 and max(base,cmp_value)<.8*reference:
            label="疑似积灰"
        elif cmp_value < .8*base:
            label="偏低待核"
        else:
            label="正常"
        run=run+1 if label==last else 1
        last=label
        results.append(dict(ts=row["ts"],current=value if valid(value) else None,baseline=round(base,3) if base else None,
                            irradiance=row.get("irradiance") if valid(row.get("irradiance")) else None,
                            normFactor=round(factor,4) if factor else None,normCurrent=norm_value,
                            label=label,run=run,decision=label if run>=3 and label not in ("数据不足","辐照不足") else "人工复核"))
    return {"asset":str(payload.get("asset") or "未标识")[:120],"count":len(rows),
            "model":str(payload.get("modelResult","未提供"))[:300],"results":results}
