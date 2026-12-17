# -*- coding: utf-8 -*-
"""
国内需 Key 服务可选适配器（零第三方依赖）：和风天气、天地图、高德天气。

定位：作为免 Key 数据源（Open-Meteo ECMWF/空气质量等）的交叉校验与地址解析补充，
全部为“可选增强”，不影响主链路。未配置 Key、离线或请求失败时：
- 优雅降级到内置样例 backend/fixtures/cn_services_sample.json，并明确标注“非实时”；
- 不进入 CI 外网依赖：单测只用固定样例或 mock，不访问真实服务商。

环境变量：
- PVOM_QWEATHER_KEY / PVOM_QWEATHER_BASE（新控制台必须填专属 API Host；未填时标记缺少配置，不再尝试旧公共地址）
- PVOM_TIANDITU_KEY  / PVOM_TIANDITU_BASE （默认 https://api.tianditu.gov.cn）
- PVOM_AMAP_KEY      / PVOM_AMAP_BASE     （默认 https://restapi.amap.com）
- PVOM_AMAP_ADCODE（默认 150600 鄂尔多斯市；仅用于高德天气查询）
- PVOM_CN_MODE=auto（默认，有 Key 时在线并缓存）/ sample（只用样例）/ off（禁用）

边界：样例数据非实时；和风/高德天气为城市或格点级预报/实况，不替代站内气象站；
天地图返回地址为行政区划级别参考，不构成工程测绘坐标；各服务商数据仅在其许可条款内使用。
"""
from __future__ import annotations

import copy
import gzip
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_FILE = ROOT / "data" / "cn-services.json"
SAMPLE_FILE = Path(__file__).resolve().parent / "fixtures" / "cn_services_sample.json"
DEFAULT_QWEATHER_BASE = "https://devapi.qweather.com"
DEFAULT_TIANDITU_BASE = "https://api.tianditu.gov.cn"
DEFAULT_AMAP_BASE = "https://restapi.amap.com"
DEFAULT_AMAP_ADCODE = "150600"
CACHE_TTL_SEC = 3600
TIMEOUT_SEC = 6

PROVIDERS = ("qweather", "tianditu", "amap")
PROVIDER_META = {
    "qweather": {
        "name": "和风天气",
        "envKey": "PVOM_QWEATHER_KEY",
        "envBase": "PVOM_QWEATHER_BASE",
        "purpose": "站点实况交叉校验（温度/风/湿度/能见度）",
        "attribution": "QWeather 和风天气（开发版需 Key 与署名，商业使用需遵守其许可）",
    },
    "tianditu": {
        "name": "天地图",
        "envKey": "PVOM_TIANDITU_KEY",
        "envBase": "PVOM_TIANDITU_BASE",
        "purpose": "站点坐标反向地址解析（行政区划参考）",
        "attribution": "国家地理信息公共服务平台 天地图（需 Key，按平台服务条款使用）",
    },
    "amap": {
        "name": "高德天气",
        "envKey": "PVOM_AMAP_KEY",
        "envBase": "PVOM_AMAP_BASE",
        "purpose": "城市级天气实况交叉校验",
        "attribution": "高德开放平台 Web 服务 API（需 Key，按平台服务条款使用）",
    },
}

BOUNDARY = ("国内 Key 服务为可选辅助：样例非实时，只用于离线演示与联调；"
            "城市/格点天气不替代站内气象站，行政区划地址不替代工程测绘坐标。")

_LOCK = threading.RLock()
_STATE = {"lastFetchTry": 0.0, "error": ""}


def _mode():
    return os.environ.get("PVOM_CN_MODE", "auto").strip().lower() or "auto"


def _now():
    return datetime.now(timezone.utc)


def _iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _site():
    try:
        import weather
        return weather.site()
    except Exception:
        return 40.656908, 107.677878


def _key(provider):
    return os.environ.get(PROVIDER_META[provider]["envKey"], "").strip()


def _base(provider):
    return (_explicit_base(provider) or {
        "qweather": DEFAULT_QWEATHER_BASE,
        "tianditu": DEFAULT_TIANDITU_BASE,
        "amap": DEFAULT_AMAP_BASE,
    }[provider]).rstrip("/")


def _explicit_base(provider):
    return os.environ.get(PROVIDER_META[provider]["envBase"], "").strip().rstrip("/")


def _adcode():
    return os.environ.get("PVOM_AMAP_ADCODE", DEFAULT_AMAP_ADCODE).strip() or DEFAULT_AMAP_ADCODE


def _sample_payload(provider):
    try:
        raw = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
        return copy.deepcopy(raw[provider])
    except Exception:
        return {}


def _read_cache():
    try:
        raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _cache_identity(provider, lat, lon):
    import hashlib
    key = (provider, round(lat, 5), round(lon, 5), _base(provider), os.getenv("PVOM_AMAP_ADCODE", "150600"))
    return hashlib.sha256(repr(key).encode()).hexdigest()


def _write_cache(provider, payload, identity):
    try:
        data = _read_cache()
        data[provider] = {"identity": identity, "ts": time.time(), "fetchedAt": _iso(_now()), "payload": payload}
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def reset_runtime():
    with _LOCK:
        _STATE["lastFetchTry"] = 0.0
        _STATE["error"] = ""


# ---------------- 响应归一化 ----------------
def normalize(provider, raw):
    """把三家原始 JSON 归一化为统一结构；结构不符则抛 ValueError。"""
    if provider == "qweather":
        if not isinstance(raw, dict) or str(raw.get("code")) != "200" or not isinstance(raw.get("now"), dict):
            raise ValueError("和风天气响应结构不符")
        now = raw["now"]
        wind_speed_kmh = _num(now.get("windSpeed"))
        return {
            "provider": "qweather",
            "providerName": PROVIDER_META["qweather"]["name"],
            "kind": "观测量",
            "obsTime": now.get("obsTime") or raw.get("updateTime"),
            "condition": now.get("text"),
            "temperatureC": _num(now.get("temp")),
            "feelsLikeC": _num(now.get("feelsLike")),
            "windDir": now.get("windDir"),
            "windSpeedMs": None if wind_speed_kmh is None else round(wind_speed_kmh / 3.6, 2),
            "humidityPct": _num(now.get("humidity")),
            "precipMm": _num(now.get("precip")),
            "pressureHpa": _num(now.get("pressure")),
            "visibilityKm": _num(now.get("vis")),
        }
    if provider == "tianditu":
        addr = (((raw or {}).get("result") or {}).get("location") or {}).get("address") if isinstance(raw, dict) else None
        if str((raw or {}).get("status")) != "0" or not isinstance(addr, dict):
            raise ValueError("天地图响应结构不符")
        return {
            "provider": "tianditu",
            "providerName": PROVIDER_META["tianditu"]["name"],
            "kind": "地址解析",
            "level": ((raw.get("result") or {}).get("location") or {}).get("level"),
            "province": addr.get("province") or "",
            "city": addr.get("city") or "",
            "county": addr.get("county") or "",
            "town": addr.get("town") or "",
            "address": "".join(x for x in (addr.get("province"), addr.get("city"), addr.get("county"), addr.get("town")) if x),
            "desc": addr.get("desc") or "",
        }
    if provider == "amap":
        lives = raw.get("lives") if isinstance(raw, dict) else None
        if str((raw or {}).get("status")) != "1" or not isinstance(lives, list) or not lives:
            raise ValueError("高德天气响应结构不符")
        live = lives[0]
        return {
            "provider": "amap",
            "providerName": PROVIDER_META["amap"]["name"],
            "kind": "城市实况",
            "province": live.get("province") or "",
            "city": live.get("city") or "",
            "adcode": live.get("adcode") or "",
            "reportTime": live.get("reporttime"),
            "condition": live.get("weather"),
            "temperatureC": _num(live.get("temperature_float") or live.get("temperature")),
            "windDir": live.get("winddirection"),
            "windPower": live.get("windpower"),
            "humidityPct": _num(live.get("humidity_float") or live.get("humidity")),
        }
    raise ValueError("未知服务商")


def _num(v):
    try:
        f = float(v)
        return round(f, 2) if f == f and abs(f) < 1e9 else None
    except (TypeError, ValueError):
        return None


# ---------------- 请求构造（便于离线测试 URL，不发真实请求） ----------------
def build_url(provider, lat=None, lon=None, adcode=None):
    key = _key(provider)
    if not key:
        raise ValueError("未配置 Key")
    if provider == "qweather":
        if lat is None or lon is None:
            lat, lon = _site()
        query = urllib.parse.urlencode({"location": f"{lon:.4f},{lat:.4f}", "lang": "zh", "unit": "m"})
        return f"{_base('qweather')}/v7/weather/now?{query}"
    if provider == "tianditu":
        if lat is None or lon is None:
            lat, lon = _site()
        post = json.dumps({"lon": round(float(lon), 6), "lat": round(float(lat), 6), "ver": 1},
                          ensure_ascii=False, separators=(",", ":"))
        query = urllib.parse.urlencode({"postStr": post, "type": "geocode", "tk": key})
        return f"{_base('tianditu')}/geocoder?{query}"
    if provider == "amap":
        query = urllib.parse.urlencode({
            "key": key, "city": adcode or _adcode(), "extensions": "base", "output": "JSON"})
        return f"{_base('amap')}/v3/weather/weatherInfo?{query}"
    raise ValueError("未知服务商")


def _decode_body(resp):
    raw = resp.read()
    headers = getattr(resp, "headers", {}) or {}
    encoding = (headers.get("Content-Encoding") if hasattr(headers, "get") else headers.get("content-encoding")) or ""
    encoding = encoding.lower()
    if encoding == "gzip":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))


def _http_json(url, headers=None):
    request_headers = {
        "User-Agent": "pvom-demo/4.8",
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
    }
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, headers=request_headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
            return _decode_body(resp)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        headers = getattr(exc, "headers", {}) or {}
        encoding = (headers.get("Content-Encoding") if hasattr(headers, "get") else headers.get("content-encoding")) or ""
        encoding = encoding.lower()
        if encoding == "gzip":
            raw = gzip.decompress(raw)
        text = raw.decode("utf-8", errors="replace").strip()
        detail = text
        try:
            problem = json.loads(text)
            error = problem.get("error") or problem
            title = error.get("title") or error.get("type") or ""
            detail = error.get("detail") or error.get("message") or text
            if title:
                detail = f"{title}: {detail}"
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {detail[:200]}") from exc


def _fetch(provider, lat=None, lon=None):
    headers = None
    if provider == "qweather":
        headers = {"X-QW-Api-Key": _key(provider)}
    raw = _http_json(build_url(provider, lat, lon), headers)
    return raw


def _decorate(provider, data, source, status, note, configured, fetched_at=None, stale=False, cache="none"):
    return {
        **data,
        "provider": provider,
        "providerName": PROVIDER_META[provider]["name"],
        "purpose": PROVIDER_META[provider]["purpose"],
        "source": source,
        "status": status,
        "configured": configured,
        "note": note,
        "attribution": PROVIDER_META[provider]["attribution"],
        "boundary": BOUNDARY,
        "fetchedAt": fetched_at or _iso(_now()),
        "stale": stale,
        "cache": cache,
    }


def get_provider(provider, allow_fetch=False, force=False, lat=None, lon=None):
    """返回单个服务商数据：live / cache / sample / disabled，失败自动降级样例。"""
    if provider not in PROVIDERS:
        raise ValueError("未知服务商")
    key = _key(provider)
    configured = bool(key)
    mode = _mode()
    if mode == "off":
        return _decorate(provider, normalize(provider, _sample_payload(provider)),
                         "disabled", "disabled", "已通过 PVOM_CN_MODE=off 禁用国内资料源。",
                         configured)
    if not configured:
        return _decorate(provider, normalize(provider, _sample_payload(provider)),
                         "sample", "sample",
                         f"未配置 {PROVIDER_META[provider]['envKey']}，使用内置样例（非实时）。",
                         configured)
    if provider == "qweather" and not _explicit_base(provider):
        return _decorate(provider, normalize(provider, _sample_payload(provider)),
                         "config", "config",
                         "已填和风 API KEY，但缺少控制台“设置”分配的专属 API Host；请将其填入 PVOM_QWEATHER_BASE。旧公共地址会返回 Invalid Host。",
                         configured)
    if lat is None or lon is None:
        lat, lon = _site()
    identity = _cache_identity(provider, lat, lon)
    cached = _read_cache().get(provider)
    if not isinstance(cached, dict) or cached.get("identity") != identity:
        cached = None
    fresh = bool(cached and 0 <= time.time() - float(cached.get("ts", 0)) < CACHE_TTL_SEC)
    if mode == "sample":
        return _decorate(provider, normalize(provider, _sample_payload(provider)),
                         "sample", "sample", "PVOM_CN_MODE=sample：使用内置样例（非实时），不联网。",
                         configured)
    if fresh and not force:
        try:
            data = normalize(provider, cached.get("payload"))
            return _decorate(provider, data, provider, "ok", "来自本地缓存（1 小时内）。", configured,
                             fetched_at=cached.get("fetchedAt"), cache="hit")
        except Exception:
            pass
    if not allow_fetch:
        if cached:
            try:
                data = normalize(provider, cached.get("payload"))
                return _decorate(provider, data, provider, "stale" if not fresh else "ok",
                                 "当前为本地缓存（未触发联网刷新）。", configured,
                                 fetched_at=cached.get("fetchedAt"), stale=not fresh, cache="hit")
            except Exception:
                pass
        return _decorate(provider, normalize(provider, _sample_payload(provider)),
                         "sample", "sample", "未请求在线刷新，使用内置样例（非实时）。", configured)
    try:
        with _LOCK:
            _STATE["lastFetchTry"] = time.time()
        raw = _fetch(provider, lat, lon)
        data = normalize(provider, raw)
        _write_cache(provider, raw, identity)
        with _LOCK:
            _STATE["error"] = ""
        return _decorate(provider, data, provider, "ok", "在线获取成功并已缓存。", configured, cache="miss")
    except Exception as exc:
        with _LOCK:
            _STATE["error"] = str(exc)
        exc_text = str(exc)
        hints = []
        if provider == "qweather" and "Invalid Host" in exc_text:
            hints.append("；请在控制台“设置”复制专属 API Host 到 PVOM_QWEATHER_BASE")
        if provider == "tianditu" and ("浏览器端" in exc_text or "301012" in exc_text or "权限类型错误" in exc_text):
            hints.append("；当前天地图 Key 为浏览器端类型，后端逆地理需在天地图控制台申请服务端 Key，或改由前端浏览器 SDK 调用")
        provider_hint = "".join(hints)
        if cached:
            try:
                data = normalize(provider, cached.get("payload"))
                return _decorate(provider, data, provider, "fallback",
                                 f"在线获取失败（{type(exc).__name__}），回退本地缓存{provider_hint}。", configured,
                                 fetched_at=cached.get("fetchedAt"), stale=True, cache="stale")
            except Exception:
                pass
        return _decorate(provider, normalize(provider, _sample_payload(provider)),
                         "sample", "fallback",
                         f"在线获取失败（{type(exc).__name__}），回退内置样例（非实时）{provider_hint}。", configured)


def summary(allow_fetch=False, force=False):
    """汇总三家服务；默认不联网，只读缓存/样例。"""
    items = {p: get_provider(p, allow_fetch=allow_fetch, force=force) for p in PROVIDERS}
    configured = [p for p in PROVIDERS if _key(p)]
    return {
        "requestedSite": list(_site()),
        "mode": _mode(),
        "providers": items,
        "configuredProviders": configured,
        "configuredCount": len(configured),
        "anyLive": any(items[p]["source"] == p for p in PROVIDERS),
        "boundary": BOUNDARY,
        "note": ("仅对已配置 Key 的服务商联网；未配置或失败的条目回退内置样例并标注非实时。"
                 if configured else "未配置任何国内 Key（PVOM_QWEATHER_KEY / PVOM_TIANDITU_KEY / PVOM_AMAP_KEY），全部使用内置样例（非实时）。"),
        "lastFetchTry": _STATE["lastFetchTry"] or None,
        "error": _STATE["error"],
    }