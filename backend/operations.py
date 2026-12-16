"""Validated inputs for one zone-specific cleaning batch and field evidence."""
from math import isfinite



def number(data,key,limit=1e8):
    v=data.get(key)
    if type(v) not in (int,float) or not isfinite(v) or v<0 or v>limit:
        raise ValueError("无效参数 "+key)
    return v


def check_batch(state,p,alarm,context):
    if not alarm or alarm["id"]!=p.get("alarmId") or p.get("assetRevision")!=state["assetBook"]["revision"]:
        raise ValueError("告警或台账已变化，请刷新")
    if not context.get("site") or p.get("siteRevision")!=context["siteRevision"]:
        raise ValueError("场地版本已变化")
    if not context.get("forecast"):
        raise ValueError("缺少天气数据，暂缓生成分区工单")
    if p.get("weatherRevision")!=context.get("forecast",{}).get("revision"):
        raise ValueError("预报版本已变化")
    selected=p.get("selected")
    if not isinstance(selected,list) or not selected or any(not isinstance(x,dict) for x in selected):
        raise ValueError("请选择方阵")
    areas=[x.get("id") for x in selected]
    dirty=state["scenario"].get("dirty",state["dustAreas"]) if state["scenario"]["dust"] else []
    if any(a not in dirty for a in areas) or len(set(areas))!=len(areas):
        raise ValueError("方阵已恢复、重复或不在告警范围")
    for order in state["workOrders"]:
        if order.get("alarmId")==alarm["id"] and (not order.get("zone") or order["zone"] in areas):
            raise ValueError("请先核对已有工单，不可重复创建")
    params=p.get("params")
    if not isinstance(params,dict):
        raise ValueError("缺少参数")
    method=params.get("method","wet")
    if method not in ("wet","mechanical_wet","robot_dry","rain"):
        raise ValueError("清洁方式无效")
    for k in ("water","waterLimit","labor","equipment","power","waterPrice","transport","price","minSun","heat","minutes","shift","crews","machines","days"):
        number(params,k,1e6)
    if any(type(params[k]) is not int for k in ("crews","machines","days")) or not 1<=params["days"]<=30:
        raise ValueError("资源数量与天数必须为有效整数")
    for k in ("mechanicalWater","robotDepreciation","robotLabor","mechanicalEquipment","maintenance"):
        if k in params:
            number(params,k,1e6)
    if method=="rain":
        raise ValueError("等待降雨是气象情景，不能生成现场清洁工单")
    if p.get("road") not in (0,1) or params["minutes"]<=0:
        raise ValueError("道路不可达或工时无效")
    prior=[o for o in state["workOrders"] if o.get("zone") and o.get("alarmId")==alarm["id"]]
    used_water=sum(o.get("actual",{}).get("water",o["estimate"]["water"]) for o in prior)
    used_minutes=sum(o["snapshot"]["params"]["minutes"] for o in prior)
    capacity=min(params["crews"],params["machines"])*int(params["shift"]//params["minutes"])
    # Reserve earlier batches under this alarm even after a page reload.
    capacity-=int((used_minutes+params["minutes"]-1)//params["minutes"])
    water_per_area=params["water"] if method=="wet" else params.get("mechanicalWater",params["water"]*.6) if method=="mechanical_wet" else 0
    if len(areas)>capacity or used_water+len(areas)*water_per_area>params["waterLimit"]+1e-8:
        raise ValueError("超出供水、班组或设备容量")
    if state["station"]["weather"]["irradiance"]<params["minSun"]:
        raise ValueError("辐照不足")
    travel=params["transport"]*(1.84 if p["road"]==1 else 1)
    water_per_area=params["water"] if method=="wet" else params.get("mechanicalWater",params["water"]*.6) if method=="mechanical_wet" else 0
    equipment=params["robotDepreciation"] if method=="robot_dry" else params.get("mechanicalEquipment",params["equipment"]*1.35) if method=="mechanical_wet" else params["equipment"]
    labor=params.get("robotLabor",params["labor"]*.25) if method=="robot_dry" else params["labor"]
    each=labor+equipment+params["power"]+water_per_area*params["waterPrice"]+params.get("maintenance",0)
    total=0
    for row in selected:
        group=[x for x in state["strings"] if x["arrayId"]==row["id"]]
        if not group or any(x["status"]=="fault" or x["temperature"]>=params["heat"] for x in group):
            raise ValueError("该方阵需先排查故障或高温")
        kwh=number(row,"kwh",1e9)
        maximum=number(params,"energy",1e6)*params["days"]*number(row,"loss",1)*number(row,"eff",1)
        if kwh>maximum+1e-6:
            raise ValueError("预计恢复电量超过可回收上限")
        gain=kwh*params["price"]
        if gain<=each:
            raise ValueError("清洗收益不足")
        total+=gain-each
    if total<=travel or p.get("day")!=0:
        raise ValueError("仅支持当日正收益批次")
    return each+travel/len(areas)


def record(order,p,actor,ts):
    if not order or not order.get("zone"):
        raise ValueError("需要分区工单")
    if order.get("settlement"):
        raise ValueError("该单已核验")
    if p.get("mode")=="actual":
        if order["status"] not in ("处理中","待复核","已关闭"):
            raise ValueError("请先开始处理")
        order["actual"]={k:number(p,k) for k in ("personHours","water","km","cost")}
        order["actual"].update(actor=actor,ts=ts)
        order["actual"].setdefault("operationId",p.get("operationId"))
        return
    if p.get("mode")!="verify" or order["status"]!="已关闭" or not order.get("actual"):
        raise ValueError("需关闭工单并记录实际投入")
    source=p.get("source")
    if not isinstance(source,str) or not source.strip() or len(source)>160 or p.get("comparable") is not True:
        raise ValueError("缺少对照证据或不具备可比性")
    observed=number(p,"observed")
    baseline=number(p,"baseline")
    price=number(p,"price")
    if not baseline or not price:
        raise ValueError("请核对基线电量与结算单价")
    delta=observed-baseline
    order["settlement"]=dict(actor=actor,ts=ts,source=source,observed=observed,baseline=baseline,price=price,
                             delta=round(delta,3),net=round(delta*price-order["actual"]["cost"],2))
