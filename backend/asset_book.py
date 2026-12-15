"""Single source of truth for simulated string wiring and derived labels."""
import csv
import hashlib
import io
import json
import re

FIELDS = ("id", "inverter", "mppt", "module")
PATTERNS = {"mppt":r"MPPT[0-9]{2,3}", "inverter":r"INV-[0-9]{2,4}", "module":r"M-[0-9]{3,5}"}
NOTICE = "模拟台账，现场映射待确认"


def sample_mapping(array_id, code):
    number = int(code[1:])
    return {"id": array_id + "-" + code,
            "inverter": f"INV-{int(array_id[1:])+4:02d}",
            "mppt": f"MPPT{(number-1)//4+1:02d}",
            "module": f"M-{number+7:03d}"}


def read_rows(payload):
    if "csv" in payload:
        raw = payload["csv"]
        if not isinstance(raw,str):
            raise ValueError("需要 UTF-8 CSV 文本")
        try:
            reader = csv.DictReader(io.StringIO(raw.lstrip("\ufeff")), strict=True)
            if not reader.fieldnames or sorted(reader.fieldnames) != sorted(FIELDS):
                raise ValueError("CSV 表头应为 id,inverter,mppt,module")
            rows = list(reader)
        except csv.Error as exc:
            raise ValueError("CSV 格式错误") from exc
    else:
        rows = payload.get("rows")
    if not isinstance(rows,list) or not rows:
        raise ValueError("请提供至少一条台账记录")
    return rows


def apply_rows(strings, rows):
    index = {s["id"]:s for s in strings}
    seen = set()
    for n,row in enumerate(rows,1):
        if not isinstance(row,dict) or set(row)!=set(FIELDS) or not all(isinstance(v,str) for v in row.values()):
            raise ValueError(f"第 {n} 条记录字段缺失或多余")
        item = {k:v.strip() for k,v in row.items()}
        key = item["id"]
        if key not in index or key in seen:
            raise ValueError(f"第 {n} 条组串不存在或重复：{key}")
        seen.add(key)
        index[key].update(item)


def derive(item):
    for field,pattern in PATTERNS.items():
        value = item.get(field)
        if not isinstance(value,str) or not re.fullmatch(pattern,value) or not int(re.search(r"[0-9]+$",value).group()):
            raise ValueError(f"{item['id']} 的 {field} 编号无效")
    parts = (item["arrayId"],item["inverter"],item["mppt"],item["code"])
    item["deviceCode"]="PVB-"+"-".join(parts).replace("INV-","INV")
    item["location"]=" / ".join(parts)
    item["moduleLocation"]=item["location"]+" / "+item["module"]


def recommendation(item):
    return f"断电验电后检查 {item['mppt']} 对应熔断器、MC4 连接器和线缆绝缘，更换损坏器件并复测。"


def reconcile(state, target, *, migrate=False):
    rows=state["strings"]
    expected={f"{a['id']}-S{i:02d}" for a in state["arrays"] for i in range(1,a["stringCount"]+1)}
    index={s["id"]:s for s in rows}
    if len(index)!=len(rows) or set(index)!=expected or target not in index:
        raise ValueError("台账组串重复、缺失或不属于当前方阵，请核对数据库")
    corrected=[]
    for s in rows:
        if s["id"]!=s["arrayId"]+"-"+s["code"]:
            raise ValueError("组串与方阵标识不一致："+s["id"])
        if migrate:
            sample = sample_mapping(s["arrayId"], s["code"])
            for field in ("inverter", "module"):
                s.setdefault(field, sample[field])
        before=s.get("deviceCode")
        derive(s)
        if before and before!=s["deviceCode"]:
            corrected.append(s["id"])
    for table in ("alarms","defects","workOrders"):
        for rec in state[table]:
            if rec.get("status")=="已关闭":
                continue
            key=target if rec.get("scenario")=="fuse" else rec.get("stringId")
            if key not in index:
                continue
            item=index[key]
            location=item["location" if table=="alarms" else "moduleLocation"]
            if rec.get("location")!=location or rec.get("deviceCode",item["deviceCode"])!=item["deviceCode"]:
                corrected.append(rec["id"])
            rec.update(stringId=key,deviceCode=item["deviceCode"],location=location)
            if rec.get("thermalKind")=="fuse" or rec.get("kind")=="fuse":
                rec["recommendation"]=recommendation(item)
    data=[[index[key][f] for f in FIELDS] for key in sorted(index)]
    version=hashlib.sha256(json.dumps(data).encode()).hexdigest()[:16]
    state["assetBook"]={"revision":version,"notice":NOTICE,"target":target,"count":len(rows),
                        "corrected":corrected}
    state["gis"]["navigation"]["route"]="运维一班营地 → 砂石主路 → "+index[target]["moduleLocation"]
    return corrected

