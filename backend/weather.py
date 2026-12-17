# -*- coding: utf-8 -*-
"""
气象模块（零第三方依赖）：模拟气象站、ECMWF（EC）预报接入、预警与作业门槛。

- 模拟气象：按真实时间的太阳几何与逐月气候态确定性生成辐照、气温、风、湿度、
  气压、能见度等；可用参数 weather.replayNow 或环境变量 PVOM_WEATHER_NOW 固定
  回放时刻（离线测试与夜间路演）。支持注入沙尘暴、大风、降水、高温、寒潮过程，
  过程前后 30 分钟线性过渡。
- EC 预报：独立守护线程经 Open-Meteo 拉取 ECMWF IFS 逐时数据（免费、免密钥、
  JSON），绝不持有主站 LOCK 下载；除水平面总辐照（GHI）外同时拉取法向直射
  （DNI）、散射（DHI）与直射水平分量；成功结果写入 data/weather-ec.json（临时
  文件 + 原子替换）。失败或数据超过 12 小时未更新时显式回退模拟预报并标注原因，禁止
  静默回退为晴天。
- 预警：沙尘暴 / 大风 / 强降水 / 高温 / 寒潮（蓝黄橙红），当前与未来 3 小时取
  最严等级；等级变化由主站原地升级并记事件，条件解除自动关闭。
- 作业门槛：无人机与地面清洗的独立限值（参数设置可调），与预警规则分离；
  夜间与低辐照不作放飞限制，仅提示红外判据灵敏度下降。

数据边界：默认坐标 (107.677878E, 40.656908N) 取 007 公开遥感估算场界中心，
用于主站气象查询与模拟太阳时计算；该坐标未经过工程测绘校准，属于估算位置，
并非企业授权测量坐标。可在参数设置中修改 weather.lat / weather.lon，并同步
维护 weather.coordSource 说明来源。使用 EC 数据的页面须署名
"ECMWF（经 Open-Meteo 转发）· CC BY 4.0"。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE_DIR = ROOT
EC_FILE = BASE_DIR / "data" / "weather-ec.json"

LOCK = threading.RLock()
STATE = {
    "processes": [],
    "ec": {"status": "never", "error": "", "fetchedAt": "", "data": None},
}
_KICK = threading.Event()
_LAST_PUBLISH = {"key": ""}
_EVENT_QUEUE = []
_NOTIFIED_ENDS = set()
_CLOCK_OVERRIDE = None


def set_clock_override(fn):
    """闭环演练使用虚拟时钟；传入返回 aware UTC 的函数，None 恢复正常时钟。"""
    global _CLOCK_OVERRIDE
    _CLOCK_OVERRIDE = fn

PROCESS_KINDS = {
    "sandstorm": "沙尘暴",
    "gale": "大风",
    "rain": "降水",
    "heatwave": "高温热浪",
    "coldwave": "寒潮降温",
}
PROCESS_RAMP_MIN = 30
DEFAULT_PROCESS_HOURS = 2.0

# 月度气候态（库布齐/西北参考）：正午晴空辐照峰值 W/m²、日均气温 ℃、气温半日较差 ℃、湿度基线 %
_CLIMATE = {
    1: (470, -10, 6, 30), 2: (560, -5, 7, 28), 3: (720, 3, 8, 25), 4: (860, 11, 8, 22),
    5: (950, 18, 9, 24), 6: (1000, 23, 8, 28), 7: (1010, 25, 7, 38), 8: (980, 23, 7, 40),
    9: (880, 17, 8, 32), 10: (720, 9, 8, 30), 11: (560, 0, 7, 29), 12: (470, -8, 6, 30),
}
STATION_ELEV_M = 1500
# 007 公开遥感估算场区（utm_bounds_m 725940..726840 / 4503820..4504420，EPSG:32648）中心
DEFAULT_LAT = 40.656908
DEFAULT_LON = 107.677878
DEFAULT_COORD_SOURCE = "007 公开遥感估算场界中心（未测绘校准）"
EC_REFRESH_SEC = 3600
EC_STALE_SEC = 12 * 3600
EC_TIMEOUT_SEC = 8
EC_DEFAULT_URL = "https://api.open-meteo.com/v1/forecast"
EC_DEFAULT_MODEL = "ecmwf_ifs"
HOURLY_VARS = ("temperature_2m,relative_humidity_2m,precipitation,weather_code,surface_pressure,"
               "visibility,wind_speed_10m,wind_direction_10m,wind_gusts_10m,cloud_cover,"
               "shortwave_radiation,direct_normal_irradiance,diffuse_radiation,direct_radiation")
_LEVEL_MAP = {"蓝": "提示", "黄": "重要", "橙": "紧急", "红": "紧急"}
_BFT = [(0.3, "0 级"), (1.6, "1 级"), (3.4, "2 级"), (5.5, "3 级"), (8.0, "4 级"), (10.8, "5 级"),
        (13.9, "6 级"), (17.2, "7 级"), (20.8, "8 级"), (24.5, "9 级"), (28.5, "10 级"),
        (32.7, "11 级"), (1e9, "12 级")]
_WMO = {0: "晴", 1: "基本晴", 2: "局部多云", 3: "阴", 45: "雾", 48: "雾凇", 51: "毛毛雨",
        53: "毛毛雨", 55: "浓毛毛雨", 61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "冻雨",
        71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪", 80: "阵雨", 81: "阵雨", 82: "强阵雨",
        85: "阵雪", 86: "阵雪", 95: "雷暴", 96: "雷暴伴冰雹", 99: "雷暴伴冰雹"}


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _setting(key, default):
    """读取平台参数；平台未初始化（独立测试）时返回默认值。"""
    try:
        import admin
        return admin.setting(key)
    except Exception:
        return default


def site():
    try:
        return float(_setting("weather.lat", DEFAULT_LAT)), float(_setting("weather.lon", DEFAULT_LON))
    except (TypeError, ValueError):
        return DEFAULT_LAT, DEFAULT_LON


def coordinate_source():
    try:
        return str(_setting("weather.coordSource", DEFAULT_COORD_SOURCE) or DEFAULT_COORD_SOURCE)
    except Exception:
        return DEFAULT_COORD_SOURCE


# ---------------- 时间 ----------------
def parse_utc(value):
    v = str(value or "").strip()
    if not v:
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc)


def now_utc():
    if _CLOCK_OVERRIDE is not None:
        return _CLOCK_OVERRIDE()
    fixed = parse_utc(_setting("weather.replayNow", "")) or parse_utc(os.environ.get("PVOM_WEATHER_NOW"))
    if fixed:
        return fixed
    return datetime.now(timezone.utc)


def fmt_z(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_local(t):
    return (t + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")


def bucket(t, minutes=15):
    sec = minutes * 60
    return datetime.fromtimestamp(int(t.timestamp()) // sec * sec, tz=timezone.utc)


# ---------------- 确定性噪声 ----------------
def _noise(*keys):
    digest = hashlib.sha256("|".join(str(k) for k in keys).encode("utf-8")).digest()
    return digest[0] / 255.0


def _smooth_noise(t, tag, slot_min=30):
    sec = slot_min * 60
    base = int(t.timestamp()) // sec
    frac = (t.timestamp() % sec) / sec
    w = frac * frac * (3 - 2 * frac)
    return _noise(tag, base) + (_noise(tag, base + 1) - _noise(tag, base)) * w


# ---------------- 太阳几何与气候基线 ----------------
def _solar(t, lat, lon):
    doy = t.timetuple().tm_yday
    decl = math.radians(23.44) * math.sin(math.radians(360.0 * (284 + doy) / 365.0))
    solar_hour = (t.hour + t.minute / 60.0 + t.second / 3600.0 + lon / 15.0) % 24
    hour_angle = math.radians(15.0 * (solar_hour - 12.0))
    lat_r = math.radians(lat)
    sin_elev = math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(hour_angle)
    return doy, sin_elev, solar_hour


def _climate(t):
    m, mf = t.month, min(1.0, (t.day - 1) / 30.0)
    cur, nxt = _CLIMATE[m], _CLIMATE[m % 12 + 1]
    return tuple(a + (b - a) * mf for a, b in zip(cur, nxt))


def _dir_text(deg):
    names = ["北", "北东北", "东北", "东东北", "东", "东东南", "东南", "南东南",
             "南", "南西南", "西南", "西西南", "西", "西西北", "西北", "北西北"]
    return names[int(((deg % 360) + 11.25) // 22.5) % 16] + "风"


def _beaufort(ms):
    if not isinstance(ms, (int, float)) or not math.isfinite(ms):
        return "—"
    return next(name for lim, name in _BFT if ms < lim)


def baseline(t, lat=None, lon=None):
    """未叠加气象过程的气候基线；确定性纯函数，同一时刻结果一致。"""
    if lat is None or lon is None:
        lat, lon = site()
    doy, sin_elev, solar_hour = _solar(t, lat, lon)
    peak, tmean, tamp, hum0 = _climate(t)
    decl = math.radians(23.44) * math.sin(math.radians(360.0 * (284 + doy) / 365.0))
    noon_sin = max(0.05, math.cos(math.radians(lat) - decl))  # 当日正午太阳高度正弦
    cloud = 0.90 + 0.14 * _smooth_noise(t, f"cloud{lat}{lon}", 45)
    if sin_elev > 0:
        shape = min(1.0, sin_elev / noon_sin) ** 1.15
        ghi = peak * shape * cloud
        day = max(0.0, math.sin(math.pi * clamp((solar_hour - 6.2) / 11.8, 0.0, 1.0)))
    else:
        ghi, day = 0.0, 0.0
    # 模拟源近似拆分：直射法向 DNI 与散射 DHI（仅用于演示曲线，EC 模式取 Open-Meteo 分量）
    diffuse_frac = 0.20 + 0.14 * clamp((1.04 - cloud) / 0.14, 0.0, 1.0)
    dhi = ghi * diffuse_frac if ghi > 0 else 0.0
    dni = clamp((ghi - dhi) / max(0.12, sin_elev), 0.0, 1100.0) if ghi > 0 else 0.0
    temp = tmean + tamp * math.sin(math.pi * (solar_hour - 9.0) / 12.0)
    temp += (_smooth_noise(t, f"temp{lat}{lon}", 60) - 0.5) * 1.6
    wind = (2.4 + 0.9 * max(0.0, math.sin(math.pi * (solar_hour - 8.0) / 12.0))
            + 1.3 * _smooth_noise(t, f"wind{lat}{lon}", 40))
    gust = wind * 1.45 + 0.6
    hum = clamp(hum0 + 16 * (1 - day) - ghi / 90.0 + (_smooth_noise(t, f"hum{lat}{lon}", 50) - 0.5) * 8, 6, 96)
    pressure = 845.6 + (_smooth_noise(t, f"p{lat}{lon}", 90) - 0.5) * 6 + 0.8 * math.sin(2 * math.pi * solar_hour / 24.0)
    vis = 18.0 + 24.0 * _smooth_noise(t, f"vis{lat}{lon}", 60)
    if ghi > 40:
        code = 0 if cloud < 0.94 else (1 if cloud < 1.0 else 2)
    else:
        code = 0 if cloud < 0.97 else 1
    return {
        "irradiance": max(0.0, ghi),
        "dni": max(0.0, dni),
        "dhi": max(0.0, dhi),
        "temperature": temp,
        "moduleTempC": temp + ghi * 0.028 - max(0.0, wind - 2.0) * 0.35,
        "windSpeed": max(0.0, wind),
        "gustMs": max(wind * 1.45 + 0.6, wind),
        "humidity": hum,
        "pressureHPa": pressure,
        "visibilityKm": max(0.05, vis),
        "precipRateMmH": 0.0,
        "windDirDeg": (300 + 60 * math.sin(2 * math.pi * doy / 365.0) + 50 * _smooth_noise(t, f"dir{lat}{lon}", 70)) % 360,
        "code": code,
        "condition": {0: "晴", 1: "晴间多云", 2: "多云"}[code],
    }


# ---------------- 气象过程（演示注入） ----------------
def _active_processes(t):
    out = []
    ramp = timedelta(minutes=PROCESS_RAMP_MIN)
    for p in STATE["processes"]:
        start, end = parse_utc(p.get("start")), parse_utc(p.get("end"))
        if not start or not end or t < start - ramp or t > end + ramp:
            continue
        if t < start:
            w = (t - (start - ramp)).total_seconds() / max(1.0, ramp.total_seconds())
        elif t > end:
            w = 1.0 - (t - end).total_seconds() / max(1.0, ramp.total_seconds())
        else:
            w = 1.0
        out.append((p, clamp(w, 0.0, 1.0)))
    return out


def _apply_process(obs, kind, w):
    if w <= 0:
        return obs

    def mix(key, target):
        obs[key] = obs[key] + (target - obs[key]) * w

    if kind == "sandstorm":
        mix("visibilityKm", 0.4)
        obs["irradiance"] *= 1 - 0.68 * w
        obs["windSpeed"] += 3.5 * w
        obs["gustMs"] += 5.5 * w
        obs["code"] = 30
        obs["condition"] = "沙尘暴"
    elif kind == "gale":
        obs["windSpeed"] += 8.0 * w
        obs["gustMs"] += 11.0 * w
    elif kind == "rain":
        snow = obs["temperature"] < 0.5
        obs["precipRateMmH"] = max(obs["precipRateMmH"], 6.0 * w)
        mix("visibilityKm", 3.5)
        obs["code"] = 73 if snow else 63
        obs["condition"] = "降雪" if snow else "降雨"
    elif kind == "heatwave":
        obs["temperature"] += 12.0 * w
        obs["moduleTempC"] += 13.0 * w
    elif kind == "coldwave":
        obs["temperature"] -= 16.0 * w
        obs["moduleTempC"] -= 15.0 * w
    return obs


def observe(t=None):
    """模拟气象站实况（含注入过程）；确定性，可回放任意时刻。"""
    t = t or now_utc()
    lat, lon = site()
    obs = baseline(t, lat, lon)
    for p, w in _active_processes(t):
        _apply_process(obs, p["kind"], w)
    obs["irradiance"] = round(max(0.0, obs["irradiance"]), 1)
    obs["dni"] = round(max(0.0, obs.get("dni") or 0.0), 1)
    obs["dhi"] = round(max(0.0, obs.get("dhi") or 0.0), 1)
    obs["temperature"] = round(obs["temperature"], 1)
    obs["moduleTempC"] = round(obs["moduleTempC"], 1)
    obs["windSpeed"] = round(max(0.0, obs["windSpeed"]), 1)
    obs["gustMs"] = round(max(obs["gustMs"], obs["windSpeed"]), 1)
    obs["humidity"] = round(obs["humidity"])
    obs["pressureHPa"] = round(obs["pressureHPa"], 1)
    obs["visibilityKm"] = round(max(0.05, obs["visibilityKm"]), 2)
    obs["precipRateMmH"] = round(max(0.0, obs["precipRateMmH"]), 2)
    obs["windDirDeg"] = int(obs["windDirDeg"] % 360)
    obs["windDirText"] = _dir_text(obs["windDirDeg"]) if obs["windDirDeg"] is not None else "—"
    obs["tsUtc"] = fmt_z(t)
    obs["ts"] = fmt_local(t)
    obs["source"] = "sim"
    obs["status"] = "ok"
    return obs


# ---------------- EC（ECMWF IFS，经 Open-Meteo 转发） ----------------
def _ec_mode():
    return str(_setting("weather.source", "sim")).strip() == "ec"


def _ec_age():
    fetched = parse_utc(STATE["ec"].get("fetchedAt"))
    if not fetched:
        return None
    return (datetime.now(timezone.utc) - fetched).total_seconds()


def _ec_guard(data):
    """Match model grid and time range to the active station, including replay."""
    try:
        lat, lon = site()
        grid_lat, grid_lon = float(data['latitude']), float(data['longitude'])
        # Half-cell allowance for a 0.25 degree product plus rounding/terrain selection.
        if not (abs(grid_lat - lat) <= .26 and abs(grid_lon - lon) <= .26):
            return 'EC 格点不在本站范围'
        meta = data.get('pvomMeta') or {}
        if meta and meta.get('requestKey') != _ec_key():
            return 'EC 站点、模型或服务已变更'
        if data.get('utc_offset_seconds', 0) != 0:
            return 'EC 时间基准不符'
        hourly = data['hourly']
        times = hourly['time']
        start, last = parse_utc(times[0]), parse_utc(times[-1])
        t = now_utc()
        if not start <= t < last + timedelta(hours=1):
            return 'EC 序列未覆盖当前时刻'
        i = int((t-start).total_seconds()//3600)
        if parse_utc(times[i]) != start + timedelta(hours=i):
            return 'EC 时间序列不连续'
        if not all(isinstance(hourly[k][i], (float, int)) and math.isfinite(hourly[k][i])
                   for k in ('wind_speed_10m','temperature_2m','shortwave_radiation')):
            return 'EC 当前时段缺测'
    except (TypeError, IndexError, KeyError, ValueError, OverflowError):
        return 'EC 缺少可核对的时空信息'
    return ''


def _ec_key(url=None):
    import hashlib
    return hashlib.sha256((url or _ec_url()[0]).encode()).hexdigest()


def _ec_usable():
    if not isinstance(STATE["ec"].get("data"), dict):
        return False
    age = _ec_age()
    return age is not None and 0 <= age <= EC_STALE_SEC and not _ec_guard(STATE["ec"]["data"])


def _ec_reason():
    return STATE["ec"].get("error") or "无可用 EC 数据"


def _ec_url():
    lat, lon = site()
    base = str(_setting("weather.ecUrl", EC_DEFAULT_URL)).strip() or EC_DEFAULT_URL
    model = str(_setting("weather.model", EC_DEFAULT_MODEL)).strip() or EC_DEFAULT_MODEL
    return (f"{base}?latitude={lat:.4f}&longitude={lon:.4f}&hourly={HOURLY_VARS}"
            f"&models={model}&timezone=UTC&past_days=1&forecast_days=6&wind_speed_unit=ms"), model


def _ec_fetch_once(url):
    req = urllib.request.Request(url, headers={"User-Agent": "pv-om-demo/4.3 weather"})
    with urllib.request.urlopen(req, timeout=EC_TIMEOUT_SEC) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    hourly = payload.get("hourly") if isinstance(payload, dict) else None
    if not isinstance(hourly, dict) or not hourly.get("time") or not isinstance(hourly.get("temperature_2m"), list):
        raise ValueError("EC 响应缺少 hourly 数据")
    n = len(hourly["time"])
    for k, v in hourly.items():
        if isinstance(v, list) and len(v) != n:
            raise ValueError("EC 响应字段长度不一致：%s" % k)
    if n < 96:
        raise ValueError("EC 响应数据点不足")
    return payload


def _ec_issued_at(fetched):
    """按 ECMWF 6 小时发布周期推算起报时次（Open-Meteo 不返回起报时间）。"""
    ref = (fetched - timedelta(hours=6, minutes=10)).replace(minute=0, second=0, microsecond=0)
    return ref - timedelta(hours=ref.hour % 6)


def _save_ec_file(payload):
    tmp = EC_FILE.with_suffix(".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, EC_FILE)


def load_ec_cache():
    """启动时加载最近一次成功的 EC 数据（12 小时内有效）。"""
    try:
        payload = json.loads(EC_FILE.read_text(encoding="utf-8"))
        fetched = (payload.get("pvomMeta") or {}).get("fetchedAt") or ""
        with LOCK:
            age_ok = False
            ft = parse_utc(fetched)
            if ft:
                age_ok = (datetime.now(timezone.utc) - ft).total_seconds() <= EC_STALE_SEC
            reason = _ec_guard(payload) if payload.get("pvomMeta", {}).get("requestKey") else "旧 EC 缓存未绑定本站"
            if reason:
                STATE["ec"] = {"status":"rejected", "error":reason, "fetchedAt":fetched,"data":None}
                return
            STATE["ec"] = {"status": "ok" if age_ok else "stale", "error": "", "fetchedAt": fetched, "data": payload}
    except Exception:
        pass


def refresh_ec():
    """拉取一次 EC 数据；失败自动重试一次。请在独立线程中调用，勿持有主站 LOCK。"""
    url, model = _ec_url()
    err, payload = "", None
    for attempt in (1, 2):
        try:
            candidate = _ec_fetch_once(url)
            candidate["pvomMeta"] = {"requestKey": _ec_key(url)}
            err = _ec_guard(candidate)
            if not err:
                payload = candidate
            break
        except Exception as exc:
            err = repr(exc)
            if attempt == 1:
                time.sleep(3)
    fetched = datetime.now(timezone.utc)
    with LOCK:
        if payload is not None:
            payload["pvomMeta"] = {
                "fetchedAt": fmt_z(fetched),
                "issuedAt": fmt_z(_ec_issued_at(fetched)),
                "issuedAtNote": "按 ECMWF 6 小时发布周期推算（Open-Meteo 不返回起报时间）",
                "requestKey": _ec_key(url),
                "model": model,
            }
            try:
                _save_ec_file(payload)
            except Exception as exc:
                err = f"缓存写入失败：{exc!r}"
            STATE["ec"] = {"status": "ok", "error": "", "fetchedAt": fmt_z(fetched), "data": payload}
        else:
            usable = _ec_usable()
            STATE["ec"]["status"] = "cache" if usable else "error"
            STATE["ec"]["error"] = err
    _publish()
    return ec_status()


def ec_status():
    st = dict(STATE["ec"])
    st.pop("data", None)
    st["usable"] = _ec_usable()
    st["mode"] = "ec" if _ec_mode() else "sim"
    return st


def kick_ec():
    _KICK.set()


def ec_loop():
    """EC 守护线程：模拟源不联网；EC 模式每 60 分钟刷新，配置变更立即触发。"""
    load_ec_cache()
    while True:
        try:
            if _ec_mode():
                refresh_ec()
        except Exception:
            pass
        _KICK.wait(EC_REFRESH_SEC)
        _KICK.clear()


def _ec_index(data, t):
    hourly = (data or {}).get("hourly") or {}
    times = hourly.get("time") or []
    if not times:
        return None
    try:
        start = datetime.fromisoformat(times[0])
    except ValueError:
        return None
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    idx = int(math.floor((t - start).total_seconds() / 3600.0))
    return idx if 0 <= idx < len(times) else None


def _ec_live(t):
    """从 EC 逐时数据插值出实况（格点值，非站内实测）。"""
    data = STATE["ec"].get("data") or {}
    hourly = data.get("hourly") or {}
    idx = _ec_index(data, t)
    if idx is None:
        obs = observe(t)
        obs["source"] = "ec"
        obs["status"] = "fallback"
        obs["note"] = "EC 数据未覆盖当前时刻，已回退模拟值"
        return obs
    pos_frac = (t - datetime.fromisoformat(hourly["time"][idx]).replace(tzinfo=timezone.utc)).total_seconds() / 3600.0

    def val(key, interp=True):
        arr = hourly.get(key) or []
        if not arr:
            return None
        if idx >= len(arr) - 1:
            v = arr[-1]
            return v if isinstance(v, (int, float)) else None
        a, b = arr[idx], arr[idx + 1]
        if not isinstance(a, (int, float)) or not math.isfinite(a):
            return None
        if not isinstance(b, (int, float)) or not math.isfinite(b) or not interp:
            return a
        return a + (b - a) * pos_frac

    temp = val("temperature_2m")
    ghi = val("shortwave_radiation", interp=False)
    dni = val("direct_normal_irradiance")
    dhi = val("diffuse_radiation")
    wind = val("wind_speed_10m")
    gust = val("wind_gusts_10m")
    vis_m = val("visibility")
    code = val("weather_code", interp=False)
    rain = val('precipitation', interp=False)
    obs = {
        "irradiance": round(max(0.0, ghi or 0.0), 1),
        "dni": round(max(0.0, dni), 1) if dni is not None else None,
        "dhi": round(max(0.0, dhi), 1) if dhi is not None else None,
        "temperature": round(temp, 1) if temp is not None else None,
        "moduleTempC": round(temp + (ghi or 0.0) * 0.028 - max(0.0, (wind or 0.0) - 2.0) * 0.35, 1) if temp is not None else None,
        "windSpeed": round(wind, 1) if wind is not None else None,
        "gustMs": round(max(gust, wind), 1) if gust is not None and wind is not None else None,
        "humidity": round(val("relative_humidity_2m")) if val("relative_humidity_2m") is not None else None,
        "pressureHPa": None,
        "visibilityKm": round(max(0.05, vis_m / 1000.0), 2) if isinstance(vis_m, (int, float)) else None,
        "precipRateMmH": round(max(0.0, rain), 2) if rain is not None else None,
        "cloudCoverPct": val("cloud_cover"),
        "windDirDeg": val("wind_direction_10m", interp=False),
        "code": code,
        "condition": _WMO.get(code, "—"),
        "tsUtc": fmt_z(t),
        "ts": fmt_local(t),
        "source": "ec",
        "status": "ok",
    }
    if obs["gustMs"] is not None and obs["windSpeed"] is not None:
        obs["gustMs"] = max(obs["gustMs"], obs["windSpeed"])
    pres = val("surface_pressure")
    if pres is not None:
        obs["pressureHPa"] = round(pres, 1)
    obs["windDirText"] = _dir_text(obs["windDirDeg"]) if obs["windDirDeg"] is not None else "—"
    return obs


def current():
    """当前实况：EC 模式优先用 EC 格点值；EC 不可用时显式回退模拟并标注。"""
    if _ec_mode() and _ec_usable():
        return _ec_live(now_utc())
    obs = observe()
    if _ec_mode():
        obs["status"] = "fallback"
        obs["note"] = f"EC 不可用（{_ec_reason()}），已显式回退模拟预报"
    return obs


# ---------------- 归一化与门槛 ----------------
def normalize(irradiance, module_temp=None):
    """把组串电流折算到标准测试条件：factor = (1000/G) / (1 + 0.0005×(T组件−25))。"""
    irr = irradiance if isinstance(irradiance, (int, float)) and math.isfinite(irradiance) and irradiance > 0 else 0.0
    if irr < 200:
        return {"ok": False, "irradiance": round(irr, 1), "reason": "辐照不足（<200 W/m²）"}
    mt = module_temp if isinstance(module_temp, (int, float)) and math.isfinite(module_temp) else 25.0
    ft = 1 + 0.0005 * (mt - 25.0)
    return {"ok": True, "irradiance": round(irr, 1), "moduleTempC": round(mt, 1),
            "tempFactor": round(ft, 4), "factor": round((1000.0 / irr) / ft, 4)}


def generation_factor(obs=None):
    """组串电流的辐照系数：与原模拟口径一致，低辐照保底 0.25。"""
    obs = obs or observe()
    return clamp(obs["irradiance"] / 850.0, 0.25, 1.15)


def temp_limit(module_temp=None):
    """复飞温度判据的参考上限：组件温度 + 10 K（无异常发热点余量）。"""
    if not isinstance(module_temp, (int, float)) or not math.isfinite(module_temp):
        module_temp = observe()["moduleTempC"]
    return module_temp + 10.0


def _flight_block(s, wlim, glim, rlim, vlim):
    return ((s.get("windSpeed") or 0) > wlim or (s.get("gustMs") or 0) > glim
            or (s.get("precipRateMmH") or 0) > rlim or (s.get("visibilityKm") if s.get("visibilityKm") is not None else 99) < vlim)


def _clean_block(s):
    return ((s.get("precipRateMmH") or 0) > 0.5 or (s.get("visibilityKm") if s.get("visibilityKm") is not None else 99) < 1
            or (s.get("windSpeed") or 0) > 10.8)


def operational(t=None):
    """作业门槛与未来 24 小时逐时窗口；限值来自参数设置，与预警规则分离。"""
    t = t or now_utc()
    cur = _obs_at(t)
    wlim = float(_setting("weather.flightWind", 8))
    glim = float(_setting("weather.flightGust", 12))
    rlim = float(_setting("weather.flightRain", 0.1))
    vlim = float(_setting("weather.flightVis", 1))
    flight, clean = [], []
    if _ec_mode() and (cur.get("source") != "ec" or any(cur.get(k) is None for k in
            ("windSpeed","gustMs","precipRateMmH","visibilityKm"))):
        flight.append("天气缺测或数据已过期，等待复核")
        clean.append("天气缺测或数据已过期，等待复核")
    if (cur.get("windSpeed") or 0) > wlim:
        flight.append(f"平均风速 {cur['windSpeed']} m/s 超上限 {wlim:g}")
    if (cur.get("gustMs") or 0) > glim:
        flight.append(f"阵风 {cur['gustMs']} m/s 超上限 {glim:g}")
    if (cur.get("precipRateMmH") or 0) > rlim:
        flight.append(f"小时降水 {cur['precipRateMmH']} mm 超上限 {rlim:g}")
    if cur.get("visibilityKm") is not None and cur["visibilityKm"] < vlim:
        flight.append(f"能见度 {cur['visibilityKm']} km 低于下限 {vlim:g}")
    if (cur.get("precipRateMmH") or 0) > 0.5:
        clean.append(f"降水 {cur['precipRateMmH']} mm/h，不宜清洁作业")
    if cur.get("visibilityKm") is not None and cur["visibilityKm"] < 1:
        clean.append("沙尘或低能见度，暂停清洁作业")
    if (cur.get("windSpeed") or 0) > 10.8:
        clean.append("平均风达 6 级，暂停清洁作业")
    windows24 = []
    hours120 = []
    for h in range(120):
        ts = t + timedelta(hours=h)
        s = _obs_at(ts)
        f_ok = not _flight_block(s, wlim, glim, rlim, vlim)
        c_ok = not _clean_block(s)
        if _ec_mode() and (s.get("source") != "ec" or s.get("status") != "ok"
                           or any(s.get(k) is None for k in ("windSpeed","gustMs","precipRateMmH","visibilityKm"))):
            f_ok = c_ok = False
        if h < 24:
            windows24.append({"ts": fmt_z(ts), "local": fmt_local(ts)[5:16],
                              "flightOk": f_ok, "cleaningOk": c_ok})
        hours120.append(f_ok and c_ok)
    note = "" if (cur.get("irradiance") or 0) >= 120 else \
        "夜间与低辐照不作放飞限制；红外/可见光判据灵敏度下降，缺陷复核建议移至日照时段。"
    return {"flight": {"hold": bool(flight), "reasons": flight},
            "cleaning": {"hold": bool(clean), "reasons": clean},
            "limits": {"flightWind": wlim, "flightGust": glim, "flightRain": rlim, "flightVis": vlim},
            "note": note, "windows24": windows24, "hours120": hours120}


def hold_reason(mtype):
    """任务气象暂缓原因；None 表示不受限。夜间与低辐照不作放飞限制。"""
    op = operational()
    reasons = op["flight"]["reasons"] if mtype in ("inspect", "verify") else op["cleaning"]["reasons"]
    return "；".join(reasons) if reasons else None


# ---------------- 预警 ----------------
def _mk_alert(key, name, color, detail):
    t = now_utc()
    return {"key": key, "name": name, "color": color, "level": _LEVEL_MAP.get(color, "提示"),
            "title": f"{name}{color}色预警", "detail": detail, "start": fmt_z(t),
            "startLocal": fmt_local(t), "at": fmt_z(t)}


def _evaluate(s):
    """对单一时刻观测评估四类即时预警（寒潮需 24h 对比，另行计算）。

    返回 {key: (name, color, detail)}，可为空。
    """
    out = {}
    vis = s.get("visibilityKm") if s.get("visibilityKm") is not None else 99
    if vis < 1.0:
        color = "橙" if vis < 0.3 else ("黄" if vis < 0.5 else "蓝")
        out["sandstorm"] = ("沙尘暴", color, f"能见度约 {vis:.2f} km，沙尘影响作业与诊断判据")
    wind = s.get("windSpeed") or 0
    gust = s.get("gustMs") or 0
    if wind >= 10.8 or gust >= 13.9:
        if wind >= 20.8 or gust >= 24.5:
            color = "橙"
        elif wind >= 17.2 or gust >= 20.8:
            color = "黄"
        else:
            color = "蓝"
        out["gale"] = ("大风", color, f"平均风 {wind:.1f} m/s（{_beaufort(wind)}），阵风约 {gust:.1f} m/s")
    rain = s.get("precipRateMmH") or 0
    if rain >= 4.0:
        color = "橙" if rain >= 16 else ("黄" if rain >= 8 else "蓝")
        snow = (s.get("temperature") if s.get("temperature") is not None else 5) < 0.5
        name = ("暴雪" if rain >= 8 else "降雪") if snow else "强降水"
        out["rain"] = (name, color, f"小时降水 {rain:.1f} mm" + ("（雪）" if snow else ""))
    hot = s.get("temperature") if s.get("temperature") is not None else -99
    if hot >= 35.0:
        color = "红" if hot >= 40 else ("橙" if hot >= 37 else "黄")
        out["heat"] = ("高温", color, f"气温 {hot:.1f} ℃，组件温度随之抬升")
    return out


def alerts(t=None):
    """当前与未来 3 小时的气象预警（逐类取最严等级）；返回列表可为空。"""
    t = t or now_utc()
    rank = {"蓝": 1, "黄": 2, "橙": 3, "红": 4}
    def sample(offset):
        ts = t + timedelta(hours=offset)
        return _ec_live(ts) if (_ec_mode() and _ec_usable()) else observe(ts)
    samples = [sample(h) for h in (0, 1, 2, 3)]
    # 逐类汇总：取窗口内最严等级与对应的描述
    best = {}
    for s in samples:
        for key, (name, color, detail) in _evaluate(s).items():
            prev = best.get(key)
            if prev is None or rank.get(color, 0) > prev[1]:
                best[key] = ((key, name, color, detail), rank.get(color, 0))
    out = [_mk_alert(*payload[0]) for payload in best.values()]
    ago = _ec_live(t - timedelta(hours=24)) if (_ec_mode() and _ec_usable()) else observe(t - timedelta(hours=24))
    cold_min = min((s.get("temperature") if s.get("temperature") is not None else 99) for s in samples)
    drop = (ago.get("temperature") if ago.get("temperature") is not None else cold_min) - cold_min
    if drop >= 10.0 or cold_min <= -20.0:
        color = "橙" if drop >= 16 else ("黄" if drop >= 10 else "蓝")
        name = "寒潮" if drop >= 10 else "低温"
        out.append(_mk_alert("cold", name, color, f"24 小时降温 {drop:.1f} ℃，最低气温 {cold_min:.1f} ℃"))
    return out


def outlook(hours=120, t=None):
    """未来 N 小时逐时预警展望：把连续同类型同时段的预警合并为事件。"""
    t = bucket(t or now_utc())
    rank = {"蓝": 1, "黄": 2, "橙": 3, "红": 4}
    events, open_ev = [], {}
    for h in range(hours):
        ts_h = t + timedelta(hours=h)
        s = _obs_at(ts_h)
        found = dict(_evaluate(s))
        ago = _obs_at(ts_h - timedelta(hours=24))
        cold_now = s.get("temperature")
        drop = (ago.get("temperature") if ago.get("temperature") is not None else 99) - (cold_now if cold_now is not None else 99)
        if drop >= 10.0 or (cold_now is not None and cold_now <= -20.0):
            color = "橙" if drop >= 16 else ("黄" if drop >= 10 else "蓝")
            found["cold"] = ("寒潮" if drop >= 10 else "低温", color, f"24 小时降温 {drop:.1f} ℃，最低 {cold_now:.1f} ℃")
        for key in set(open_ev) | set(found):
            cur = found.get(key)
            op = open_ev.get(key)
            if cur and not op:
                name, color, detail = cur
                open_ev[key] = {"key": key, "name": name, "color": color, "level": _LEVEL_MAP.get(color, "提示"),
                                "rank": rank.get(color, 0), "title": f"{name}{color}色预警（预计）",
                                "detail": detail, "start": fmt_z(ts_h), "startLocal": fmt_local(ts_h), "hours": 1}
            elif cur and op:
                name, color, detail = cur
                if rank.get(color, 0) > op["rank"]:
                    op.update(color=color, level=_LEVEL_MAP.get(color, "提示"), rank=rank.get(color, 0),
                              title=f"{name}{color}色预警（预计）", detail=detail)
                op["hours"] += 1
            elif op and not cur:
                op["end"] = fmt_z(ts_h)
                op["endLocal"] = fmt_local(ts_h)
                events.append(op)
                del open_ev[key]
    horizon = t + timedelta(hours=hours)
    for op in open_ev.values():
        op["end"] = fmt_z(horizon)
        op["endLocal"] = fmt_local(horizon)
        events.append(op)
    return sorted(events, key=lambda e: e["start"])


# ---------------- 合同窗口（供协同排程与清洗决策） ----------------
def _sim_window(s, e):
    mid = s + timedelta(hours=1, minutes=30)
    a, b = observe(s), observe(mid)
    wind = round((a["windSpeed"] + b["windSpeed"]) / 2, 2)
    gust = round(max(a["gustMs"], b["gustMs"]), 2)
    rain = round(min(99.0, (a["precipRateMmH"] + b["precipRateMmH"]) * 1.5), 2)
    temp = round((a["temperature"] + b["temperature"]) / 2, 1)
    advisory, reason = "normal", ""
    kinds = {p["kind"] for p, w in _active_processes(mid) if w > 0.2}
    if "sandstorm" in kinds:
        advisory, reason = "review", "沙尘过程影响窗口"
    elif wind > 10.8 or gust > 12.0:
        advisory, reason = "review", "窗口内风速超无人机门槛"
    elif rain > 4.0:
        advisory, reason = "review", "窗口内降水超门槛"
    return {"start": fmt_z(s), "end": fmt_z(e), "wind10mMs": wind, "gustMs": gust,
            "rainMm": rain, "temp2mC": temp, "advisory": advisory, "reason": reason or "模拟窗口"}


def _ec_range(data, s, e):
    hourly = (data or {}).get("hourly") or {}
    times = hourly.get("time") or []
    if not times:
        return None, None
    try:
        start = datetime.fromisoformat(times[0]).replace(tzinfo=timezone.utc) \
            if datetime.fromisoformat(times[0]).tzinfo is None else datetime.fromisoformat(times[0])
    except ValueError:
        return None, None
    i = max(0, int(math.floor((s - start).total_seconds() / 3600.0)))
    j = min(len(times), int(math.ceil((e - start).total_seconds() / 3600.0)))
    return (i, j) if j > i else (None, None)


def _ec_window(s, e):
    data = STATE["ec"].get("data") or {}
    i, j = _ec_range(data, s, e)
    unknown = {"start": fmt_z(s), "end": fmt_z(e), "wind10mMs": None, "gustMs": None,
               "rainMm": None, "temp2mC": None, "advisory": "unknown", "reason": "EC 数据未覆盖"}
    if i is None:
        return unknown
    hourly = data["hourly"]

    def seg(key):
        arr = hourly.get(key) or []
        return [v for v in arr[i:j] if isinstance(v, (int, float))]

    winds, gusts, rains, temps = seg("wind_speed_10m"), seg("wind_gusts_10m"), seg("precipitation"), seg("temperature_2m")
    if not winds or not rains:
        return unknown
    wind = round(sum(winds) / len(winds), 2)
    gust = round(max(gusts), 2) if gusts else None
    rain = round(min(99.0, sum(rains)), 2)
    temp = round(sum(temps) / len(temps), 1) if temps else None
    advisory, reason = "normal", "ECMWF 预报窗口"
    if wind > 10.8 or (gust or 0) > 12.0:
        advisory, reason = "review", "EC 预报风速超无人机门槛"
    elif rain > 4.0:
        advisory, reason = "review", "EC 预报降水超门槛"
    return {"start": fmt_z(s), "end": fmt_z(e), "wind10mMs": wind, "gustMs": gust,
            "rainMm": rain, "temp2mC": temp, "advisory": advisory, "reason": reason}


def windows(as_of=None, count=40):
    """3 小时左闭右开合同窗口；asOf 按 15 分钟整刻对齐以保证预演版本稳定。"""
    as_of = as_of or bucket(now_utc())
    use_ec = _ec_mode() and _ec_usable()
    out = []
    for i in range(count):
        s = as_of + timedelta(hours=3 * i)
        e = s + timedelta(hours=3)
        out.append(_ec_window(s, e) if use_ec else _sim_window(s, e))
    return out


def forecast_payload():
    """TeamKit 合同要求的预报对象 + 在线 asOf；进程注入或 EC 刷新会改变 revision。"""
    t = now_utc()
    as_of = bucket(t)
    use_ec = _ec_mode() and _ec_usable()
    wins = windows(as_of)
    if use_ec:
        ecst = STATE["ec"]
        meta = (ecst.get("data") or {}).get("pvomMeta") or {}
        source, model = "forecast", str(meta.get("model") or _setting("weather.model", EC_DEFAULT_MODEL))
        issued, fetched = meta.get("issuedAt"), ecst.get("fetchedAt")
        note = ""
    else:
        source, model = "mock", "fixture"
        issued, fetched = fmt_z(as_of - timedelta(hours=2)), fmt_z(as_of)
        note = f"EC 不可用（{_ec_reason()}），已显式回退模拟预报" if _ec_mode() else ""
    revision = hashlib.sha256(json.dumps(
        [as_of.strftime("%Y%m%d%H%M"), source, model, issued, fetched,
         [(w["advisory"], w["wind10mMs"], w["rainMm"]) for w in wins[:8]]],
        ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:16]
    forecast = {"source": source, "model": model, "issuedAt": issued, "fetchedAt": fetched,
                "revision": revision, "windows": wins}
    if note:
        forecast["note"] = note
    if use_ec:
        forecast["provider"] = "Open-Meteo"
        forecast["issuedAtNote"] = "按 ECMWF 6 小时发布周期推算"
    return {"asOf": fmt_z(as_of), "forecast": forecast}


def _publish():
    """把预报快照注册给 TeamKit 天气适配器（协同排程与清洗决策自动消费）。"""
    try:
        snap = forecast_payload()
        from teamkit.weather import provider as tk
        tk.set_snapshot(snap)
        _LAST_PUBLISH["key"] = snap["asOf"] + snap["forecast"]["revision"]
    except Exception:
        pass


def _publish_key():
    t = now_utc()
    procs = json.dumps([(p["kind"], p["start"], p["end"]) for p in STATE["processes"]])
    return "|".join([bucket(t).strftime("%Y%m%d%H%M"), procs, "ec" if _ec_mode() else "sim",
                     STATE["ec"].get("fetchedAt") or "", str(site()), str(_ec_usable())])


def processes_view():
    return [{"id": p["id"], "kind": p["kind"], "label": p["label"],
             "start": p["start"], "end": p["end"],
             "startLocal": fmt_local(parse_utc(p["start"]) or now_utc()),
             "endLocal": fmt_local(parse_utc(p["end"]) or now_utc())} for p in STATE["processes"]]


def inject(kind, hours=DEFAULT_PROCESS_HOURS):
    """注入气象过程（仅模拟源可用）；同类过程重复注入视为延长。"""
    if kind not in PROCESS_KINDS:
        raise ValueError("未知气象过程")
    if _ec_mode():
        raise ValueError("EC 数据源模式下不可注入模拟气象过程，请先切换为模拟气象站")
    try:
        hours = float(hours)
    except (TypeError, ValueError):
        raise ValueError("时长需为数字")
    if not 0.5 <= hours <= 24:
        raise ValueError("时长需在 0.5—24 小时之间")
    with LOCK:
        start = now_utc() - timedelta(minutes=PROCESS_RAMP_MIN)
        end = now_utc() + timedelta(hours=hours)
        for p in STATE["processes"]:
            if p["kind"] == kind:
                p["start"], p["end"] = fmt_z(start), fmt_z(end)
                break
        else:
            STATE["processes"].append({"id": f"WP-{kind}", "kind": kind, "label": PROCESS_KINDS[kind],
                                       "start": fmt_z(start), "end": fmt_z(end)})
    _publish()
    return processes_view()


def clear():
    with LOCK:
        STATE["processes"] = []
    _publish()
    return processes_view()


def reset():
    """演示重置：清除注入过程与待处理事件（EC 缓存属于环境数据，保留）。"""
    with LOCK:
        STATE["processes"] = []
        _EVENT_QUEUE.clear()
        _NOTIFIED_ENDS.clear()
    _publish()


def tick():
    """主站模拟循环每秒调用：清理过期过程、发送沙尘结束提示并按需发布预报快照。"""
    t = now_utc()
    ramp = timedelta(minutes=PROCESS_RAMP_MIN)
    expired = [p for p in STATE["processes"] if (parse_utc(p.get("end")) or t) + ramp < t]
    if expired:
        # 沙尘过程结束：一次性事件提示积灰风险（主循环取走后可按参数自动注入积灰场景）
        for p in expired:
            key = (p["id"], p["end"])
            if p["kind"] == "sandstorm" and key not in _NOTIFIED_ENDS:
                _NOTIFIED_ENDS.add(key)
                with LOCK:
                    _EVENT_QUEUE.append({
                        "type": "weather",
                        "action": "dust",
                        "text": f"沙尘过程已结束（{p.get('startLocal', '')} ~ {p.get('endLocal', '')}），"
                                "建议关注 A05/A06 积灰风险并评估清洗时机。"
                    })
        STATE["processes"] = [p for p in STATE["processes"] if p not in expired]
    if _publish_key() != _LAST_PUBLISH.get("key"):
        _publish()


def pop_events():
    """取走气象模块产生的待处理事件（沙尘结束提示等）；由主循环在锁内调用。"""
    with LOCK:
        out = list(_EVENT_QUEUE)
        _EVENT_QUEUE.clear()
    return out


def backfill(w):
    """旧库兼容：补齐气象新增字段，缺省取当前实况。"""
    if not isinstance(w, dict):
        return observe()
    obs = observe()
    for key in ("humidity", "gustMs", "windDirDeg", "windDirText", "pressureHPa",
                "visibilityKm", "precipRateMmH", "moduleTempC", "dni", "dhi"):
        w.setdefault(key, obs.get(key))
    w.setdefault("source", "sim")
    w.setdefault("status", "ok")
    w.setdefault("note", "")
    return w


def _point(t, obs):
    return {"ts": fmt_z(t), "local": fmt_local(t)[5:16],
            "tempC": obs.get("temperature"), "rh": obs.get("humidity"),
            "windMs": obs.get("windSpeed"), "gustMs": obs.get("gustMs"),
            "windDir": obs.get("windDirText"), "precipMm": obs.get("precipRateMmH"),
            "visKm": obs.get("visibilityKm"), "ghi": obs.get("irradiance"),
            "dni": obs.get("dni"), "dhi": obs.get("dhi"),
            "moduleTempC": obs.get("moduleTempC"), "code": obs.get("code"),
            "condition": obs.get("condition")}


def _obs_at(t):
    return _ec_live(t) if (_ec_mode() and _ec_usable()) else observe(t)


def history(count=97, step_min=15):
    """过去 24 小时逐点（含过程影响）。"""
    t0 = now_utc()
    return [_point(t0 - timedelta(minutes=step_min * k), _obs_at(t0 - timedelta(minutes=step_min * k)))
            for k in range(count - 1, -1, -1)]


def hourly_forecast(count=120):
    t0 = bucket(now_utc()) + timedelta(minutes=15)
    return [_point(t0 + timedelta(hours=h), _obs_at(t0 + timedelta(hours=h))) for h in range(count)]


def daily(count=5):
    """按北京时间日期汇总的逐日预报：含可飞小时、日辐照量与预警类型。"""
    t0 = now_utc()
    local0 = (t0 + timedelta(hours=8)).date()
    wlim = float(_setting("weather.flightWind", 8))
    glim = float(_setting("weather.flightGust", 12))
    rlim = float(_setting("weather.flightRain", 0.1))
    vlim = float(_setting("weather.flightVis", 1))
    out = []
    for d in range(count):
        day = local0 + timedelta(days=d)
        base = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - timedelta(hours=8)
        temps, rains, winds, conds, alert_keys, flyable, ghi = [], [], [], [], set(), 0.0, 0.0
        for k in range(12):
            t = base + timedelta(hours=2 * k)
            if t > t0 + timedelta(days=count):
                break
            obs = _obs_at(t)
            temps.append(obs.get("temperature") or 0)
            rains.append(obs.get("precipRateMmH") or 0)
            winds.append(obs.get("windSpeed") or 0)
            conds.append(obs.get("condition") or "")
            ghi += (obs.get("irradiance") or 0) * 2 / 1000.0
            if not _flight_block(obs, wlim, glim, rlim, vlim):
                flyable += 2
            alert_keys.update(_evaluate(obs).keys())
        if not temps:
            continue
        out.append({"date": day.strftime("%m-%d"), "weekday": "周" + "一二三四五六日"[day.weekday()],
                    "tminC": round(min(temps), 1), "tmaxC": round(max(temps), 1),
                    "rainMm": round(sum(rains) * 2, 1), "windMaxMs": round(max(winds), 1),
                    "flyableHours": round(flyable, 1), "ghiKwhM2": round(ghi, 2),
                    "alertKinds": sorted(alert_keys),
                    "condition": _dominant(conds)})
    return out


def _dominant(conds):
    for key in ("沙尘暴", "雷暴", "大雪", "中雪", "小雪", "强阵雨", "大雨", "中雨", "小雨",
                "阵雨", "冻雨", "毛毛雨", "雾", "降雨", "降雪", "阴", "局部多云", "多云",
                "晴间多云", "基本晴", "晴"):
        if key in conds:
            return key
    return conds[0] if conds else "—"


def series():
    """/api/weather/series 数据体。"""
    cur = current()
    fp = forecast_payload()
    use_ec = _ec_mode() and _ec_usable()
    live_alerts = alerts()
    level_rank = {"蓝": 1, "黄": 2, "橙": 3, "红": 4}
    alert_level = max((a["color"] for a in live_alerts), key=lambda c: level_rank.get(c, 0), default="")
    return {
        "source": cur.get("source", "sim"),
        "status": cur.get("status", "ok"),
        "note": cur.get("note", ""),
        "asOf": fp["asOf"],
        "model": fp["forecast"].get("model"),
        "issuedAt": fp["forecast"].get("issuedAt"),
        "fetchedAt": fp["forecast"].get("fetchedAt"),
        "revision": fp["forecast"].get("revision"),
        "station": {"lat": site()[0], "lon": site()[1], "elevationM": STATION_ELEV_M,
                    "reference": coordinate_source(), "verified": False},
        "current": cur,
        "history": history(),
        "hourly": hourly_forecast(),
        "windows": fp["forecast"]["windows"],
        "daily": daily(),
        "processes": processes_view(),
        "alerts": live_alerts,
        "alertLevel": alert_level,
        "outlook": outlook(),
        "operational": operational(),
        "normalize": normalize(cur.get("irradiance"), cur.get("moduleTempC")),
        "attribution": "ECMWF IFS（经 Open-Meteo 转发）· CC BY 4.0" if use_ec else "模拟气象站数据，仅用于演示",
    }


def on_config_change(keys):
    """平台参数变更回调：数据源或站点变化时立即刷新 EC 并重新发布预报。"""
    if set(keys or []) & {"weather.source", "weather.lat", "weather.lon", "weather.coordSource", "weather.ecUrl", "weather.model"}:
        kick_ec()
        _publish()
