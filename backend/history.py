# -*- coding: utf-8 -*-
"""
日级运行历史：发电量、实时 PR、气象日汇总与告警/工单统计。

- 主循环通过 tick()（每 15 个模拟 tick，约 15 秒）采样并累计当日指标；
  本地日期变化时自动结算前一天、归零“今日发电量”，跨月同时归零“月发电量”。
- 首次启用时用气象模型回填过去 30 天的气象与理论发电量（synthetic 标记），
  业务统计（告警、工单、恢复电量）从启用日起如实记录。
- 历史存放在 meta 的 dailyHistory 键，演示重置保留（reset_state 的保留清单需包含它）。

纯累计模块：不 import server，跨天统计通过 rollover(STATE, kpi) 传入。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

_KEY = "dailyHistory"
_MAX_DAYS = 400
_BACKFILL_DAYS = 30
_SAMPLE_SEC = 15
_PR_REFERENCE = 82.6  # 演示基准 PR（与 kpi.pr 种子一致）
_DB = None
_ACC = None
_LAST_RECOVERED = 0.0
_CLOCK_OVERRIDE = None
_TZ = timezone(timedelta(hours=8))


def set_clock_override(fn):
    """闭环演练虚拟时钟：fn 返回 aware UTC；None 恢复系统时钟。"""
    global _CLOCK_OVERRIDE
    _CLOCK_OVERRIDE = fn


def _now_utc():
    return _CLOCK_OVERRIDE() if _CLOCK_OVERRIDE is not None else datetime.now(timezone.utc)


# ---------------- 生命周期 ----------------
def init(db):
    """服务启动时调用：加载历史，必要时用气象模型回填。"""
    global _DB, _RECORDS, _ACC, _LAST_RECOVERED
    _DB = db
    stored = db.get_meta(_KEY, [])
    _RECORDS = stored if isinstance(stored, list) else []
    _LAST_RECOVERED = 0.0
    _ACC = _new_acc(_today())
    if not _RECORDS:
        _RECORDS = _backfill(_now_utc(), _BACKFILL_DAYS)
        _save()


def _today():
    return _now_utc().astimezone(_TZ).strftime("%Y-%m-%d")


def _new_acc(date):
    return {"date": date, "genMwh": 0.0, "prSum": 0.0, "prN": 0, "prMax": None,
            "ghiKwhM2": 0.0, "tminC": None, "tmaxC": None, "windMaxMs": 0.0,
            "rainMm": 0.0, "dustHours": 0.0, "rainHours": 0.0, "flyableHours": 0.0}


def _save():
    if _DB is not None:
        with _DB.conn:  # 事务内提交，避免悬挂写事务阻塞备份/重置
            _DB.set_meta(_KEY, _RECORDS)


# ---------------- 主循环采样 ----------------
def tick(state, kpi, weather_obs, flight_limits=None):
    """主循环每 15 个 tick 调用一次：累计当日指标并检查跨天。"""
    import weather as wx  # 同目录模块，延迟导入避免初始化顺序问题
    rollover(state, kpi)
    a = _ACC
    irr = weather_obs.get("irradiance") or 0.0
    # 发电量口径与原模拟一致：120MW × 辐照系数，改为按采样间隔折算
    gen_delta = 120 * (irr / 1000) * (_SAMPLE_SEC / 3600)
    a["genMwh"] += gen_delta
    kpi["todayGenerationMwh"] = round(kpi.get("todayGenerationMwh", 0.0) + gen_delta, 2)
    kpi["monthGenerationMwh"] = round(kpi.get("monthGenerationMwh", 0.0) + gen_delta, 2)
    a["ghiKwhM2"] += irr * _SAMPLE_SEC / 3600.0 / 1000.0
    t = weather_obs.get("temperature")
    if isinstance(t, (int, float)):
        a["tminC"] = round(min(a["tminC"], t), 1) if a["tminC"] is not None else round(t, 1)
        a["tmaxC"] = round(max(a["tmaxC"], t), 1) if a["tmaxC"] is not None else round(t, 1)
    wind = weather_obs.get("windSpeed") or 0.0
    a["windMaxMs"] = round(max(a["windMaxMs"], wind), 1)
    precip = weather_obs.get("precipRateMmH") or 0.0
    a["rainMm"] = round(a["rainMm"] + precip * _SAMPLE_SEC / 3600.0, 2)
    if precip > 0.1:
        a["rainHours"] = round(a["rainHours"] + _SAMPLE_SEC / 3600.0, 2)
    if weather_obs.get("visibilityKm") is not None and weather_obs["visibilityKm"] < 1:
        a["dustHours"] = round(a["dustHours"] + _SAMPLE_SEC / 3600.0, 2)
    if flight_limits is None:
        flight_limits = (8, 12, 0.1, 1)
    s = {"windSpeed": wind, "gustMs": weather_obs.get("gustMs") or 0,
         "precipRateMmH": precip,
         "visibilityKm": weather_obs.get("visibilityKm") if weather_obs.get("visibilityKm") is not None else 99}
    if not wx._flight_block(s, *flight_limits):
        a["flyableHours"] = round(a["flyableHours"] + _SAMPLE_SEC / 3600.0, 2)
    pr = kpi.get("livePr")
    if isinstance(pr, (int, float)):
        a["prSum"] += pr
        a["prN"] += 1
        a["prMax"] = round(max(a["prMax"], pr), 1) if a["prMax"] is not None else round(pr, 1)


def rollover(state, kpi):
    global _LAST_RECOVERED, _ACC, _RECORDS
    today = _today()
    if _ACC["date"] == today:
        return
    acc = _ACC
    date = acc["date"]
    alarms = {"fuse": 0, "dust": 0, "weather": 0}
    alarm_total = 0
    for a in state.get("alarms", []):
        if (a.get("ts") or "")[:10] == date:
            alarm_total += 1
            kind = a.get("kind") or a.get("scenario")
            if isinstance(kind, str) and kind in alarms:
                alarms[kind] += 1
    orders_closed = sum(1 for w in state.get("workOrders", []) if (w.get("closedAt") or "")[:10] == date)
    recovered_now = float(kpi.get("recoveredKwh", 0.0) or 0.0)
    recovered = max(0.0, round(recovered_now - _LAST_RECOVERED, 1))
    _LAST_RECOVERED = recovered_now
    record = {
        "date": date,
        "generationMwh": round(acc["genMwh"], 1),
        "livePrAvg": round(acc["prSum"] / acc["prN"], 1) if acc["prN"] else None,
        "livePrMax": acc["prMax"],
        "ghiKwhM2": round(acc["ghiKwhM2"], 2),
        "tminC": acc["tminC"], "tmaxC": acc["tmaxC"],
        "windMaxMs": acc["windMaxMs"], "rainMm": acc["rainMm"],
        "dustHours": acc["dustHours"], "rainHours": acc["rainHours"],
        "flyableHours": acc["flyableHours"],
        "alarms": {**alarms, "total": alarm_total},
        "ordersClosed": orders_closed,
        "recoveredKwh": recovered,
        "synthetic": False,
    }
    _RECORDS.append(record)
    _RECORDS = _RECORDS[-_MAX_DAYS:]
    kpi["todayGenerationMwh"] = 0.0
    if today[5:7] != date[5:7]:
        kpi["monthGenerationMwh"] = 0.0
    _ACC = _new_acc(today)
    _save()


# ---------------- 查询 ----------------
def query(days=30):
    """返回最近 N 天已结算历史与今日部分累计。"""
    days = max(1, min(int(days or 30), _MAX_DAYS))
    has_synthetic = any(r.get("synthetic") for r in _RECORDS[-days:])
    today = dict(_ACC)
    today.pop("prSum", None)
    today.pop("prN", None)
    today.update({"generationMwh": round(_ACC["genMwh"], 1),
                  "livePrAvg": round(_ACC["prSum"] / _ACC["prN"], 1) if _ACC["prN"] else None,
                  "livePrMax": _ACC["prMax"],
                  "ghiKwhM2": round(_ACC["ghiKwhM2"], 2)})
    return {
        "days": _RECORDS[-days:],
        "today": today,
        "synthetic": has_synthetic,
        "note": "回填区间为气象模型合成的气象与理论发电量；业务统计（告警、工单）从启用日起如实记录。"
        if has_synthetic else "全部为实测口径的运行统计。",
    }


# ---------------- 合成回填 ----------------
def _backfill(end_utc, days):
    """用气象模型合成过去 N 天：气象为模型值，发电量按容量 × 日辐照 × 基准 PR。"""
    import weather as wx
    recs = []
    wlim, glim, rlim, vlim = 8, 12, 0.1, 1
    for d in range(days, 0, -1):
        day = (end_utc + timedelta(hours=8) - timedelta(days=d)).date()
        base = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - timedelta(hours=8)
        temps, ghi, wind_max, rain, dust_h, rain_h, fly = [], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
        for k in range(12):
            t = base + timedelta(hours=2 * k)
            obs = wx.observe(t)
            temps.append(obs.get("temperature") or 0)
            ghi += (obs.get("irradiance") or 0) * 2 / 1000.0
            wind_max = max(wind_max, obs.get("windSpeed") or 0)
            p = obs.get("precipRateMmH") or 0
            rain += p * 2  # mm/h × 2 h 采样步长 → mm
            if p > 0.1:
                rain_h += 2
            if (obs.get("visibilityKm") if obs.get("visibilityKm") is not None else 99) < 1:
                dust_h += 2
            s = {"windSpeed": obs.get("windSpeed") or 0, "gustMs": obs.get("gustMs") or 0,
                 "precipRateMmH": p,
                 "visibilityKm": obs.get("visibilityKm") if obs.get("visibilityKm") is not None else 99}
            if not wx._flight_block(s, wlim, glim, rlim, vlim):
                fly += 2
        generation = 120 * ghi * (_PR_REFERENCE / 100)
        recs.append({
            "date": day.strftime("%Y-%m-%d"),
            "generationMwh": round(generation, 1),
            "livePrAvg": None, "livePrMax": None,
            "ghiKwhM2": round(ghi, 2),
            "tminC": round(min(temps), 1), "tmaxC": round(max(temps), 1),
            "windMaxMs": round(wind_max, 1), "rainMm": round(rain, 2),
            "dustHours": dust_h, "rainHours": rain_h, "flyableHours": fly,
            "alarms": {"fuse": 0, "dust": 0, "weather": 0, "total": 0},
            "ordersClosed": 0, "recoveredKwh": 0.0,
            "synthetic": True,
        })
    return recs
