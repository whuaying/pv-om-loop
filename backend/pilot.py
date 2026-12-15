"""Read-only evidence gateway. Never dispatches equipment commands."""
from datetime import datetime
from statistics import median
import math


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
        base=median(peers) if isinstance(peers,list) and len(peers)>=2 and all(valid(x) for x in peers) else None
        reference=row.get("cleanCurrent")
        if not valid(value) or not base or base<1:
            label="数据不足"
        elif value < .2*base:
            label="疑似断路"
        elif valid(reference) and reference>1 and max(base,value)<.8*reference:
            label="疑似积灰"
        elif value < .8*base:
            label="偏低待核"
        else:
            label="正常"
        run=run+1 if label==last else 1
        last=label
        results.append(dict(ts=row["ts"],current=value if valid(value) else None,baseline=base,
                            label=label,run=run,decision=label if run>=3 and label!="数据不足" else "人工复核"))
    return {"asset":str(payload.get("asset") or "未标识")[:120],"count":len(rows),
            "model":str(payload.get("modelResult","未提供"))[:300],"results":results}
