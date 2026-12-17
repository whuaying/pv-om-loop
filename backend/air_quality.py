# -*- coding: utf-8 -*-
"""
空气质量/沙尘辅助数据源（零第三方依赖）。

用途：为气象监测、积灰清洗决策与融合诊断提供区域 PM10 / PM2.5 / 沙尘浓度
上下文，作为辅助线索展示，不作为设备缺陷或结算收益的直接证据。

数据源：Open-Meteo Air Quality API（CAMS 哥白尼大气监测服务数据，经 Open-Meteo
转发，CC BY 4.0；免密钥）。未配置网络或请求失败时：
- 有未过期缓存 → 返回缓存；
- 有过期缓存 → 返回过期缓存并标注 stale/fallback；
- 无缓存 → 回退内置样例 backend/fixtures/air_quality_sample.json 并明确标注非实时。

环境变量：
- PVOM_AQ_MODE=auto（默认，在线优先并缓存）/ sample（只用样例，不联网）/ off（禁用）
- PVOM_AQ_URL 可替换为企业网关（需返回同构 Open-Meteo Air Quality JSON）

边界：模式网格全球 CAMS 约 45 km 量级，只能说明区域沙尘背景，不能定位到串、不能替代
站内沙尘传感器、积灰实测或 IV/电流证据；沙尘过程不等于组件已积灰。
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_FILE = ROOT / "data" / "air-quality.json"
SAMPLE_FILE = Path(__file__).resolve().parent / "fixtures" / "air_quality_sample.json"
DEFAULT_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
CURRENT_VARS = "pm10,pm2_5,dust,european_aqi"
HOURLY_VARS = "pm10,pm2_5,dust,european_aqi"
CACHE_TTL_SEC = 3600
STALE_SEC = 6 * 3600
TIMEOUT_SEC = 5

REFERENCE = "Open-Meteo Air Quality（CAMS 哥白尼大气监测服务数据，经 Open-Meteo 转发，CC BY 4.0）"
ATTRIBUTION = "Open-Meteo Air Quality · CAMS · CC BY 4.0"
BOUNDARY = ("区域模式数据（全球 CAMS 约 45 km 量级），仅作沙尘/积灰辅助参考；"
            "不能定位到组串，不能替代站内沙尘传感器、组件积灰实测或 IV/电流证据。")
SAMPLE_NOTE = "内置样例数据（非实时），用于离线演示与接口联调；开启在线模式后按站点坐标拉取。"

_LOCK = threading.RLock()
_STATE = {"lastFetchTry": 0.0, "error": ""}


def _mode():
    return os.environ.get("PVOM_AQ_MODE", "auto").strip().lower() or "auto"


def _now():
    return datetime.now(timezone.utc)


def _iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value):
    try:
        v = str(value or "").strip()
        if v.endswith("Z"):
            v = v[:-1] + "+00:00"
        t = datetime.fromisoformat(v)
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return t.astimezone(timezone.utc)
    except Exception:
        return None


def _site():
    try:
        import weather
        return weather.site()
    except Exception:
        return 40.656908, 107.677878


def _num(v):
    try:
        f = float(v)
        return round(f, 2) if f == f and abs(f) < 1e9 else None
    except (TypeError, ValueError):
        return None


def _normalize(payload):
    """把 Open-Meteo Air Quality 原始 JSON 归一化为前端/接口使用的结构。"""
    if not isinstance(payload, dict):
        raise ValueError("空气质量响应格式非法")
    cur = payload.get("current")
    if not isinstance(cur, dict):
        raise ValueError("空气质量响应缺少 current 字段")
    pm10 = _num(cur.get("pm10"))
    pm25 = _num(cur.get("pm2_5"))
    dust = _num(cur.get("dust"))
    aqi = _num(cur.get("european_aqi"))
    if pm10 is None and pm25 is None and dust is None:
        raise ValueError("空气质量响应缺少有效浓度字段")
    hourly_raw = payload.get("hourly") if isinstance(payload.get("hourly"), dict) else {}
    times = hourly_raw.get("time") if isinstance(hourly_raw.get("time"), list) else []
    hourly = []
    for i, t in enumerate(times[:48]):
        row = {"ts": str(t)}
        for key, out in (("pm10", "pm10"), ("pm2_5", "pm2_5"), ("dust", "dust"), ("european_aqi", "europeanAqi")):
            arr = hourly_raw.get(key)
            row[out] = _num(arr[i]) if isinstance(arr, list) and i < len(arr) else None
        hourly.append(row)
    return {
        "current": {
            "ts": cur.get("time") or _iso(_now()),
            "pm10": pm10,
            "pm2_5": pm25,
            "dust": dust,
            "europeanAqi": aqi,
        },
        "hourly": hourly,
    }


def risk_of(current):
    """按浓度给出区域沙尘风险等级（仅辅助提示，不构成缺陷判据）。"""
    cur = current or {}
    pm10 = cur.get("pm10")
    dust = cur.get("dust")
    aqi = cur.get("europeanAqi")
    if pm10 is None and dust is None and aqi is None:
        return {"level": "unknown", "label": "缺测", "reason": "空气质量数据不可用"}
    d = dust if isinstance(dust, (int, float)) else 0
    p = pm10 if isinstance(pm10, (int, float)) else 0
    a = aqi if isinstance(aqi, (int, float)) else 0
    if d >= 500 or p >= 600:
        return {"level": "high", "label": "沙尘偏高", "reason": f"模式沙尘 {d:g} µg/m³、PM10 {p:g} µg/m³"}
    if d >= 200 or p >= 250 or a >= 100:
        return {"level": "elevated", "label": "沙尘关注", "reason": f"模式沙尘 {d:g} µg/m³、PM10 {p:g} µg/m³、AQI {a:g}"}
    return {"level": "normal", "label": "背景正常", "reason": f"模式沙尘 {d:g} µg/m³、PM10 {p:g} µg/m³"}


def _load_cache():
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("current"), dict) else None
    except Exception:
        return None


def _save_cache(data):
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, CACHE_FILE)
    except OSError:
        pass


def _identity(lat, lon):
    import hashlib
    return hashlib.sha256(_url(lat, lon).encode()).hexdigest()


def _wrap(raw, *, source, status, fetched_at, note="", stale=False, cache=False):
    lat, lon = _site()
    norm = _normalize(raw)
    out = {
        "schemaVersion": 1,
        "requestKey": _identity(lat, lon),
        "source": source,
        "status": status,
        "lat": lat,
        "lon": lon,
        "current": norm["current"],
        "hourly": norm["hourly"],
        "risk": risk_of(norm["current"]),
        "fetchedAt": fetched_at,
        "stale": stale,
        "cache": cache,
        "note": note,
        "reference": REFERENCE,
        "attribution": ATTRIBUTION,
        "boundary": BOUNDARY,
    }
    return out


def _sample(note=None):
    raw = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    return _wrap(raw, source="sample", status="sample", fetched_at="",
                 note=note or SAMPLE_NOTE, stale=False, cache=False)


def _url(lat, lon):
    base = os.environ.get("PVOM_AQ_URL", DEFAULT_URL).strip() or DEFAULT_URL
    sep = "&" if "?" in base else "?"
    return (f"{base}{sep}latitude={lat:.4f}&longitude={lon:.4f}"
            f"&current={CURRENT_VARS}&hourly={HOURLY_VARS}&forecast_days=2&timezone=UTC")


def _fetch(lat, lon):
    req = urllib.request.Request(_url(lat, lon), headers={"User-Agent": "pv-om-demo/4.9 air-quality"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    _normalize(payload)  # 先校验，避免把坏报文写入缓存
    return payload


def latest(allow_fetch=True, force=False):
    """返回归一化空气质量数据；allow_fetch=False 时只用缓存/样例，不发起网络请求。"""
    mode = _mode()
    if mode == "off":
        return _wrap(json.loads(SAMPLE_FILE.read_text(encoding="utf-8")), source="disabled",
                     status="disabled", fetched_at="", note="空气质量数据源已禁用（PVOM_AQ_MODE=off）")
    if mode == "sample":
        return _sample()
    with _LOCK:
        cached = _load_cache()
        if cached and cached.get("requestKey") != _identity(*_site()):
            cached = None
        now_ts = time.time()
        if cached:
            fetched = _parse_iso(cached.get("fetchedAt"))
            age = (now_ts - fetched.timestamp()) if fetched else None
            valid = _parse_iso((cached.get("current") or {}).get("ts"))
            expired = not valid or not -3600 <= now_ts-valid.timestamp() <= STALE_SEC
            if not expired and age is not None and 0 <= age <= CACHE_TTL_SEC and not force:
                out = copy.deepcopy(cached)
                out["cache"] = True
                out["stale"] = False
                return out
            if not allow_fetch or (not force and age is not None and age < 60):
                out = copy.deepcopy(cached)
                out["cache"] = True
                out["stale"] = bool(expired or age is None or not 0 <= age <= STALE_SEC)
                return out
        elif not allow_fetch:
            return _sample()
        lat, lon = _site()
        try:
            raw = _fetch(lat, lon)
            if (lat, lon) != _site():
                return _sample("站点已变更，等待更新")
            if not (raw.get("current",{}).get("time") and raw.get("utc_offset_seconds",0)==0
                    and abs(float(raw["latitude"])-lat) <= .5 and abs(float(raw["longitude"])-lon) <= .5):
                raise ValueError("空气质量格点不符")
            out = _wrap(raw, source="open-meteo-air-quality", status="ok",
                        fetched_at=_iso(_now()), note="区域沙尘辅助数据，非站内实测")
            valid = _parse_iso(out["current"].get("ts"))
            if not valid or not -3600 <= now_ts-valid.timestamp() <= STALE_SEC:
                raise ValueError("空气质量有效时段不符")
            _save_cache(out)
            _STATE["error"] = ""
            _STATE["lastFetchTry"] = now_ts
            return out
        except Exception as exc:
            _STATE["error"] = str(exc)
            _STATE["lastFetchTry"] = now_ts
            if cached:
                out = copy.deepcopy(cached)
                out.update(status="fallback", stale=True, cache=True,
                           note=f"空气质量接口暂不可用（{exc}），沿用上次缓存，非实时")
                return out
            return _sample(note=f"空气质量接口暂不可用（{exc}），已回退内置样例（非实时）")


def summary():
    """轻量摘要，供 /api/state 与融合诊断上下文使用；绝不发起网络请求。"""
    data = latest(allow_fetch=False)
    cur = data.get("current") or {}
    return {
        "source": data.get("source"),
        "status": data.get("status"),
        "stale": bool(data.get("stale")),
        "lat": data.get("lat"),
        "lon": data.get("lon"),
        "observedAt": cur.get("ts"),
        "pm10": cur.get("pm10"),
        "pm2_5": cur.get("pm2_5"),
        "dust": cur.get("dust"),
        "europeanAqi": cur.get("europeanAqi"),
        "risk": data.get("risk"),
        "fetchedAt": data.get("fetchedAt"),
        "cache": data.get("cache"),
        "lastFetchTry": _STATE.get("lastFetchTry") or None,
        "lastError": _STATE.get("error") or "",
        "note": data.get("note", ""),
        "reference": data.get("reference"),
        "boundary": data.get("boundary"),
    }


def reset_runtime():
    """测试辅助：清空进程内错误状态（不删除缓存文件）。"""
    with _LOCK:
        _STATE["error"] = ""
        _STATE["lastFetchTry"] = 0.0