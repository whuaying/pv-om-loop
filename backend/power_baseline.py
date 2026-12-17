# -*- coding: utf-8 -*-
"""
NASA POWER 历史辐照/气象基线（零第三方依赖，免密钥）。

用途：为气象监测页的辐照度卡片提供"历史基线"对照——NASA POWER 月度和年度
API 的 2015–2024 月度气候态（ALLSKY/CLRSKY 水平面总辐照 kWh/m²/day、2 m 气温、
10 m 风速、降水），按站址坐标查询并缓存。

数据源：NASA POWER（NASA Langley Research Center，MERRA-2 / SYN1DEG / POWER，
公开免密钥）。请求失败或未联网时：
- 有未过期缓存 → 返回缓存；
- 有过期缓存 → 返回过期缓存并标注 stale/fallback；
- 无缓存 → 回退内置离线快照 backend/fixtures/power_baseline_sample.json（真实
  NASA POWER 2015–2024 响应快照）并明确标注非实时。

环境变量：
- PVOM_POWER_MODE=auto（默认，在线优先并缓存）/ sample（只用离线快照）/ off（禁用）
- PVOM_POWER_URL 可替换为企业网关（需返回同构 NASA POWER Monthly JSON）

边界：NASA POWER 为约 0.5°×0.625° 粗分辨率月度气候态，仅作辐照/气象对照参考，
非站内实测，不能替代辐照仪、功率预测或发电结算数据。
"""
from __future__ import annotations

import copy
import hashlib
import http.client
import json
import math
import os
import socket
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_FILE = ROOT / "data" / "power-baseline.json"
SAMPLE_FILE = Path(__file__).resolve().parent / "fixtures" / "power_baseline_sample.json"
DEFAULT_URL = "https://power.larc.nasa.gov/api/temporal/monthly/point"
PARAMETERS = ("ALLSKY_SFC_SW_DWN", "CLRSKY_SFC_SW_DWN", "T2M", "WS10M", "PRECTOTCORR")
PERIOD_START = 2015
PERIOD_END = 2024
CACHE_TTL_SEC = 30 * 24 * 3600
STALE_SEC = 180 * 24 * 3600
TIMEOUT_SEC = 12

REFERENCE = "NASA POWER 月度气候态 2015–2024（MERRA-2 / SYN1DEG，NASA Langley Research Center）"
ATTRIBUTION = "NASA POWER · Monthly & Annual · NASA Langley Research Center"
BOUNDARY = ("NASA POWER 月度气候态为粗分辨率（约 0.5°×0.625°）历史基线，仅作辐照/气象对照参考；"
            "非站内实测，不能替代辐照仪、功率预测或发电结算数据。")
SAMPLE_NOTE = "内置离线快照（NASA POWER 2015–2024 真实月度气候态，非实时）；联网后按站点坐标刷新。"

_LOCK = threading.RLock()
_STATE = {"lastFetchTry": 0.0, "error": ""}


class _IPv4HTTPSConnection(http.client.HTTPSConnection):
    """NASA POWER 的 CloudFront 域名在部分网络 IPv6 会长时间挂起，固定走 IPv4。"""

    def connect(self):
        last = None
        infos = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)
        for family, socktype, proto, _, sockaddr in infos:
            sock = socket.socket(family, socktype, proto)
            sock.settimeout(self.timeout)
            try:
                sock.connect(sockaddr)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
            except OSError as exc:
                last = exc
                try:
                    sock.close()
                except OSError:
                    pass
        raise last or OSError("NASA POWER 域名无可用 IPv4 地址")


def _mode():
    return os.environ.get("PVOM_POWER_MODE", "auto").strip().lower() or "auto"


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


def _url(lat, lon):
    base = os.environ.get("PVOM_POWER_URL", DEFAULT_URL).strip() or DEFAULT_URL
    sep = "&" if "?" in base else "?"
    params = ",".join(PARAMETERS)
    return (f"{base}{sep}parameters={params}&community=RE"
            f"&longitude={lon:.4f}&latitude={lat:.4f}"
            f"&start={PERIOD_START}&end={PERIOD_END}&format=JSON")


def _identity(lat, lon):
    return hashlib.sha256(_url(lat, lon).encode("utf-8")).hexdigest()


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) and f > -900 else None
    except (TypeError, ValueError):
        return None


def _normalize(payload):
    """把 NASA POWER 月度和年度 API 的 GeoJSON 响应归一化为 12 个月气候态。"""
    if not isinstance(payload, dict):
        raise ValueError("NASA POWER 响应格式非法")
    props = payload.get("properties")
    param = props.get("parameter") if isinstance(props, dict) else None
    if not isinstance(param, dict):
        raise ValueError("NASA POWER 响应缺少 properties.parameter")
    years = list(range(PERIOD_START, PERIOD_END + 1))
    data = {}
    for name in PARAMETERS:
        raw = param.get(name)
        if not isinstance(raw, dict):
            raise ValueError(f"NASA POWER 响应缺少参数 {name}")
        data[name] = raw

    def month_avg(name, month):
        vals = [v for y in years if (v := _num(data[name].get(f"{y}{month:02d}"))) is not None]
        if len(vals) < max(1, len(years) // 2):
            raise ValueError(f"NASA POWER 参数 {name} 第 {month} 月有效年份不足")
        return round(sum(vals) / len(vals), 2)

    def annual_avg(name):
        vals = [v for y in years if (v := _num(data[name].get(f"{y}13"))) is not None]
        if len(vals) < max(1, len(years) // 2):
            # 年度汇总键缺失时退化为 12 个月均值的平均
            vals = [month_avg(name, m) for m in range(1, 13)]
        return round(sum(vals) / len(vals), 2)

    monthly = []
    for m in range(1, 13):
        monthly.append({
            "month": m,
            "monthName": f"{m}月",
            "ghiKwhM2Day": month_avg("ALLSKY_SFC_SW_DWN", m),
            "clearSkyKwhM2Day": month_avg("CLRSKY_SFC_SW_DWN", m),
            "tempC": month_avg("T2M", m),
            "windMs": month_avg("WS10M", m),
            "precipMmDay": month_avg("PRECTOTCORR", m),
        })
    annual = {
        "ghiKwhM2Day": annual_avg("ALLSKY_SFC_SW_DWN"),
        "clearSkyKwhM2Day": annual_avg("CLRSKY_SFC_SW_DWN"),
        "tempC": annual_avg("T2M"),
        "windMs": annual_avg("WS10M"),
        "precipMmDay": annual_avg("PRECTOTCORR"),
    }
    grid = {}
    geom = payload.get("geometry")
    coords = geom.get("coordinates") if isinstance(geom, dict) else None
    if isinstance(coords, list) and len(coords) >= 2:
        try:
            grid = {"lon": round(float(coords[0]), 3), "lat": round(float(coords[1]), 3)}
            if len(coords) > 2:
                grid["elevationM"] = round(float(coords[2]), 1)
        except (TypeError, ValueError):
            grid = {}
    return {"monthly": monthly, "annual": annual, "grid": grid}


def _wrap(raw, *, source, status, fetched_at, note="", stale=False, cache=False):
    lat, lon = _site()
    norm = _normalize(raw)
    local_month = (_now() + timedelta(hours=8)).month
    current = dict(norm["monthly"][local_month - 1])
    return {
        "schemaVersion": 1,
        "requestKey": _identity(lat, lon),
        "source": source,
        "status": status,
        "lat": lat,
        "lon": lon,
        "grid": norm["grid"],
        "period": {"start": PERIOD_START, "end": PERIOD_END, "years": PERIOD_END - PERIOD_START + 1},
        "monthly": norm["monthly"],
        "annual": norm["annual"],
        "current": current,
        "fetchedAt": fetched_at,
        "stale": stale,
        "cache": cache,
        "note": note,
        "reference": REFERENCE,
        "attribution": ATTRIBUTION,
        "boundary": BOUNDARY,
    }


def _sample(note=None):
    raw = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    return _wrap(raw, source="sample", status="sample", fetched_at="",
                 note=note or SAMPLE_NOTE, stale=False, cache=False)


def _load_cache():
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("monthly"), list) else None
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


def _fetch_json(url, timeout=TIMEOUT_SEC):
    parts = urllib.parse.urlsplit(url)
    path = parts.path + ("?" + parts.query if parts.query else "")
    headers = {"User-Agent": "pv-om-demo/4.9 power-baseline", "Accept": "application/json"}
    if parts.scheme == "https":
        conn = _IPv4HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout)
    else:
        conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        body = resp.read()
        if resp.status != 200:
            raise ValueError(f"NASA POWER HTTP {resp.status}")
    finally:
        conn.close()
    return json.loads(body.decode("utf-8"))


def _fetch(lat, lon):
    payload = _fetch_json(_url(lat, lon))
    _normalize(payload)  # 先校验，避免把坏报文写入缓存
    return payload


def latest(allow_fetch=True, force=False):
    """返回归一化 NASA POWER 月度基线；allow_fetch=False 时只用缓存/离线快照，不联网。"""
    mode = _mode()
    if mode == "off":
        raw = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
        return _wrap(raw, source="disabled", status="disabled", fetched_at="",
                     note="NASA POWER 基线数据源已禁用（PVOM_POWER_MODE=off）")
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
            fresh = age is not None and 0 <= age <= CACHE_TTL_SEC
            if fresh and not force:
                out = copy.deepcopy(cached)
                out["cache"] = True
                out["stale"] = False
                return out
            if not allow_fetch or (not force and age is not None and age < 60):
                out = copy.deepcopy(cached)
                out["cache"] = True
                out["stale"] = not fresh
                if not fresh:
                    out["note"] = "NASA POWER 缓存已超过刷新周期，正在沿用上次结果"
                return out
        elif not allow_fetch:
            return _sample()
        lat, lon = _site()
        try:
            raw = _fetch(lat, lon)
            if (lat, lon) != _site():
                return _sample("站点已变更，等待更新")
            out = _wrap(raw, source="nasa-power", status="ok", fetched_at=_iso(_now()),
                        note="NASA POWER 2015–2024 月度气候态，仅作历史基线对照")
            grid = out.get("grid") or {}
            if grid and (abs(float(grid.get("lat", lat)) - lat) > 1.0
                         or abs(float(grid.get("lon", lon)) - lon) > 1.0):
                raise ValueError("NASA POWER 格点不符")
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
                           note=f"NASA POWER 接口暂不可用（{exc}），沿用上次缓存，非实时")
                return out
            return _sample(note=f"NASA POWER 接口暂不可用（{exc}），已回退内置离线快照（非实时）")


def summary():
    """轻量摘要，供 /api/state 使用；绝不发起网络请求。"""
    data = latest(allow_fetch=False)
    cur = data.get("current") or {}
    return {
        "source": data.get("source"),
        "status": data.get("status"),
        "stale": bool(data.get("stale")),
        "lat": data.get("lat"),
        "lon": data.get("lon"),
        "period": data.get("period"),
        "current": cur,
        "annual": data.get("annual"),
        "fetchedAt": data.get("fetchedAt"),
        "cache": data.get("cache"),
        "lastFetchTry": _STATE.get("lastFetchTry") or None,
        "lastError": _STATE.get("error") or "",
        "note": data.get("note", ""),
        "reference": data.get("reference"),
        "attribution": data.get("attribution"),
        "boundary": data.get("boundary"),
    }


def reset_runtime():
    """测试辅助：清空进程内错误状态（不删除缓存文件）。"""
    with _LOCK:
        _STATE["error"] = ""
        _STATE["lastFetchTry"] = 0.0