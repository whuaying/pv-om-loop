# -*- coding: utf-8 -*-
"""
卫星遥感积灰筛查（Sentinel-2 L2A）：统计核心与缓存。

- 数据源：Element84 公开 STAC + AWS Sentinel-2 COG 公开桶（免账号，HTTP Range 只读 AOI 瓦片）。
- 处理：裁剪场地范围 → SCL 掩膜（剔除云/影/雪/无效）→ NDVI=(B08−B04)/(B08+B04)，
  分母近零记无效 → 按方阵统计均值、标准差、有效像元比例与复查标记。
  遥感仅作区域筛查：NDVI 用于植被遮挡风险提示，不得单独判定积灰或熔断（teamkit C 组口径）。
- 结果原子写入 data/remote/ndvi-latest.json 与概览图 data/remote/overview.png，
  并记录产品号、采集日期、云量与处理版本；页面须标注“公开参考区，非企业实测”。
"""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import time
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cog_reader import read_info, read_window

ROOT = Path(__file__).resolve().parents[1]
CACHE_FILE = ROOT / "data" / "remote" / "ndvi-latest.json"
OVERVIEW_FILE = ROOT / "data" / "remote" / "overview.png"
STAC_URL = "https://earth-search.aws.element84.com/v1/search"
PROCESSING_VERSION = "pvom-ndvi-1"
ATTRIBUTION = "Copernicus Sentinel-2 L2A（AWS 公开 COG，经 Element84 STAC 检索）"
VALID_SCL = {4, 5, 6, 7}  # 植被/非植被/水体/未分类为有效；云影(3)、云(8,9,10)、雪(11)、无效(0,1,2)剔除
M_PER_DEG_LAT = 111320.0
REVIEW_FRACTION = 0.3
REVIEW_ZSCORE = 2.0


# ---------------- 坐标 ----------------
def enu_to_lonlat(enu, origin_lonlat):
    lon0, lat0 = origin_lonlat
    e, n = enu
    return [lon0 + e / (M_PER_DEG_LAT * math.cos(math.radians(lat0))), lat0 + n / M_PER_DEG_LAT]


def utm_from_lonlat(lon, lat, zone=49):
    """WGS84 → UTM 北向投影（标准横轴墨卡托级数，演示精度足够）。"""
    a = 6378137.0
    f = 1 / 298.257223563
    k0 = 0.9996
    e2 = f * (2 - f)
    e4 = e2 * e2
    e6 = e4 * e2
    lat_r = math.radians(lat)
    lon_r = math.radians(lon)
    lon0_r = math.radians(zone * 6 - 183)
    n = a / math.sqrt(1 - e2 * math.sin(lat_r) ** 2)
    t = math.tan(lat_r) ** 2
    c = e4 / (1 - e2) * math.cos(lat_r) ** 2
    aa = (lon_r - lon0_r) * math.cos(lat_r)
    m = a * ((1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * lat_r
             - (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * math.sin(2 * lat_r)
             + (15 * e4 / 256 + 45 * e6 / 1024) * math.sin(4 * lat_r)
             - (35 * e6 / 3072) * math.sin(6 * lat_r))
    x = k0 * n * (aa + (1 - t + c) * aa ** 3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * e2) * aa ** 5 / 120) + 500000.0
    y = k0 * (m + n * math.tan(lat_r) * (aa ** 2 / 2 + (5 - t + 9 * c + 4 * c * c) * aa ** 4 / 24
                                         + (61 - 58 * t + t * t + 600 * c - 330 * e2) * aa ** 6 / 720))
    return x, y


# ---------------- 缓存 ----------------
def load_cache():
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        age_days = None
        try:
            obs = datetime.fromisoformat(data.get("datetime", "").replace("Z", "+00:00"))
            age_days = (datetime.now(timezone.utc) - obs).total_seconds() / 86400.0
        except ValueError:
            pass
        data["ageDays"] = round(age_days, 1) if age_days is not None else None
        data["stale"] = bool(age_days is None or not 0 <= age_days <= 30)
        import weather
        lat, lon = weather.site()
        box = data.get("bbox") or []
        match = len(box)==4 and box[0]<=lon<=box[2] and box[1]<=lat<=box[3]
        data["siteMatch"] = match
        data["overlayAllowed"] = bool(match and not data["stale"] and data.get("siteId") == "KQ-SIM"
                                      and data.get("assetMappingVerified") is True)
        data["overlayReason"] = ("异地参考区，已隔离" if not match else "时效或资产映射待核") if not data["overlayAllowed"] else ""
        data["overviewUrl"] = "/api/remote/overview.png" if OVERVIEW_FILE.is_file() else None
        return data
    except Exception:
        return None


def save_cache(result):
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, CACHE_FILE)


# ---------------- STAC ----------------
def search_scenes(bbox, days=90, max_cloud=30, limit=6, stac_url=STAC_URL):
    """按云量升序返回候选场景（部分景在 AOI 处为 nodata 条带，需逐个做覆盖校验）。"""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    payload = {
        "collections": ["sentinel-2-l2a"],
        "bbox": [round(b, 4) for b in bbox],
        "datetime": f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "limit": 20,
        "query": {"eo:cloud_cover": {"lt": max_cloud}},
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    }
    req_data = json.dumps(payload).encode()
    raw = None
    for attempt in range(1, 5):
        try:
            req = urllib.request.Request(stac_url, data=req_data,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read()
            break
        except Exception:
            if attempt == 4:
                raise
            time.sleep(min(15.0, 3.0 * attempt))
    data = json.loads(raw.decode("utf-8"))
    feats = data.get("features") or []
    if not feats:
        raise ValueError("检索窗口内无满足云量条件的 Sentinel-2 场景")
    out = []
    for best in sorted(feats, key=lambda f: f["properties"].get("eo:cloud_cover", 100.0))[:limit]:
        assets = best.get("assets") or {}
        if not all(k in assets for k in ("red", "nir", "scl")):
            continue
        out.append({
            "sceneId": best["id"],
            "datetime": best["properties"].get("datetime", "")[:19] + "Z",
            "cloudCover": round(best["properties"].get("eo:cloud_cover", -1), 2),
            "red": assets["red"]["href"],
            "nir": assets["nir"]["href"],
            "scl": assets["scl"]["href"],
            "bbox": best.get("bbox"),
        })
    if not out:
        raise ValueError("候选场景缺少必要波段资产")
    return out


def search_scene(bbox, days=90, max_cloud=30, stac_url=STAC_URL):
    return search_scenes(bbox, days, max_cloud, limit=1, stac_url=stac_url)[0]


# ---------------- HTTP 范围读取 ----------------
def _http_get(url, headers=None, timeout=25, attempts=4):
    """带间隔重试的 GET：本机到海外源间歇慢/超时（与 GitHub 同症状）。"""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers=headers or {})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: PERF203
            last = exc
            time.sleep(min(15.0, 3.0 * attempt))
    raise last


def http_fetch(url, progress=None):
    def fetch(start, stop):
        data = _http_get(url, headers={"Range": f"bytes={start}-{stop - 1}"})
        if progress:
            progress(stop - start)
        return data
    return fetch


# ---------------- 主流程 ----------------
def run_pipeline(site, search=None, fetch_factory=http_fetch, pad_m=500, decimate_to_m=20.0,
                 cache=True, overview=True, scene_id=None):
    """对 site（teamkit shared/site.json 结构）执行 NDVI 筛查，返回结果字典。"""
    origin = site["originLonLat"]
    lon0, lat0 = origin
    arrays = site["arrays"]
    xs = [a["center"][0] for a in arrays]
    ys = [a["center"][1] for a in arrays]
    # 场地经纬度范围（含外扩）
    lon_min, lat_min = enu_to_lonlat([min(xs) - pad_m, min(ys) - pad_m], origin)
    lon_max, lat_max = enu_to_lonlat([max(xs) + pad_m, max(ys) + pad_m], origin)
    bbox = [lon_min, lat_min, lon_max, lat_max]
    candidates = (search or search_scenes)(bbox)
    if isinstance(candidates, dict):  # 注入单场景（测试/回放）
        candidates = [dict(candidates, sceneId=candidates.get("sceneId", "FIXTURE"),
                           datetime=candidates.get("datetime", "2026-12-11T03:46:58Z"),
                           cloudCover=candidates.get("cloudCover", 0.3))]
    if scene_id:  # 指定场景时跳过候选循环（离线重跑已知可用景）
        pick = next((c for c in candidates if scene_id in c["sceneId"]), None)
        if pick is None:
            raise ValueError(f"检索结果中无指定场景 {scene_id}")
        candidates = [pick]
    # UTM 窗口
    x0u, y0u = utm_from_lonlat(lon_min, lat_min)
    x1u, y1u = utm_from_lonlat(lon_max, lat_max)
    px0, py0 = min(x0u, x1u), min(y0u, y1u)
    px1, py1 = max(x0u, x1u), max(y0u, y1u)

    def read_band(url):
        fetch = fetch_factory(url)
        info = read_info(fetch)
        sx, sy = info.scale or (10.0, 10.0)
        bx0 = int(math.floor((px0 - info.tiepoint[3]) / sx))
        by0 = int(math.floor((info.tiepoint[4] - py1) / sy))
        bx1 = int(math.ceil((px1 - info.tiepoint[3]) / sx))
        by1 = int(math.ceil((info.tiepoint[4] - py0) / sy))
        bx0, by0 = max(0, bx0), max(0, by0)
        bx1, by1 = min(info.width, bx1), min(info.height, by1)
        if bx1 <= bx0 or by1 <= by0:
            raise ValueError("场地不在该瓦片覆盖内")
        return {"rows": read_window(fetch, info, bx0, by0, bx1, by1),
                "scale": sx, "x0": bx0, "y0": by0,
                "tie_x": info.tiepoint[3], "tie_y": info.tiepoint[4]}

    # 逐候选：部分景在 AOI 处为 nodata 条带（SCL 全 0），先用 SCL 覆盖校验再读全波段
    bands, scene, tried = None, None, []
    for cand in candidates:
        try:
            scl_band = read_band(cand["scl"])
            total_px = sum(len(r) for r in scl_band["rows"])
            nonzero = sum(1 for row in scl_band["rows"] for v in row if v not in (0, None))
            if total_px == 0 or nonzero / total_px < 0.05:
                tried.append(f"{cand['sceneId']} AOI 无有效数据")
                continue
            bands, scene = {"scl": scl_band}, cand
            for key in ("red", "nir"):
                bands[key] = read_band(cand[key])
            break
        except ValueError as exc:
            tried.append(f"{cand['sceneId']} {exc}")
    if not bands:
        raise ValueError("候选场景均不可用：" + "；".join(tried))

    scl, red, nir = bands["scl"], bands["red"], bands["nir"]
    # 把红/近红外重采样到 SCL 分辨率（SCL 20m，红/近红 10m → 隔 2 取 1）
    ratio = round(scl["scale"] / red["scale"])
    if ratio < 1:
        ratio = 1
    h = len(scl["rows"])
    w = min(len(scl["rows"][0]) if h else 0, 400)
    ndvi_rows = []
    valid_rows = []
    for j in range(h):
        ndvi_row, valid_row = [], []
        for i in range(w):
            cls = scl["rows"][j][i]
            jr, ir = j * ratio, i * ratio
            if jr >= len(red["rows"]) or ir >= len(red["rows"][jr]):
                ndvi_row.append(None)
                valid_row.append(False)
                continue
            r = red["rows"][jr][ir]
            nv = nir["rows"][jr][ir]
            if cls not in VALID_SCL or r is None or nv is None or (r + nv) <= 0:
                ndvi_row.append(None)
                valid_row.append(False)
            else:
                ndvi_row.append(round((nv - r) / (nv + r), 4))
                valid_row.append(True)
        ndvi_rows.append(ndvi_row)
        valid_rows.append(valid_row)

    def pixel_center_utm(band, j, i):
        return (band["tie_x"] + (band["x0"] + i + 0.5) * band["scale"],
                band["tie_y"] - (band["y0"] + j + 0.5) * band["scale"])

    stats = []
    ndvi_all = [v for row in ndvi_rows for v in row if v is not None]
    median_ndvi = sorted(ndvi_all)[len(ndvi_all) // 2] if ndvi_all else None
    for a in arrays:
        cx, cy = a["center"][0], a["center"][1]
        w_, h_ = a["sizeM"]
        ax0, ay0 = utm_from_lonlat(*enu_to_lonlat([cx - w_ / 2, cy - h_ / 2], origin))
        ax1, ay1 = utm_from_lonlat(*enu_to_lonlat([cx + w_ / 2, cy + h_ / 2], origin))
        vals, total = [], 0
        for j in range(h):
            for i in range(w):
                ux, uy = pixel_center_utm(scl, j, i)
                if ax0 <= ux <= ax1 and ay0 <= uy <= ay1:
                    total += 1
                    if ndvi_rows[j][i] is not None:
                        vals.append(ndvi_rows[j][i])
        fraction = round(len(vals) / total, 3) if total else 0.0
        mean = round(sum(vals) / len(vals), 4) if vals else None
        std = round(math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals)), 4) if vals else None
        review, reason = False, ""
        if fraction < REVIEW_FRACTION:
            review, reason = True, f"有效像元比例仅 {fraction:.0%}"
        elif mean is not None and median_ndvi is not None and std and std > 0 and \
                abs(mean - median_ndvi) > REVIEW_ZSCORE * std:
            review, reason = True, "NDVI 显著偏离全场中位数，建议复核"
        stats.append({"arrayId": a["id"], "ndvi": mean, "ndviStd": std,
                      "validFraction": fraction, "pixelCount": total,
                      "review": review, **({"reason": reason} if reason else {})})

    result = {
        "schemaVersion": 1,
        "source": "satellite",
        "collection": "sentinel-2-l2a",
        "sceneId": scene["sceneId"],
        "datetime": scene["datetime"],
        "cloudCover": scene["cloudCover"],
        "bbox": [round(b, 4) for b in bbox],
        "scaleM": scl["scale"],
        "processingVersion": PROCESSING_VERSION,
        "attribution": ATTRIBUTION + " · CC BY 4.0 / 包含 Copernicus 数据",
        "reference": "公开参考区，非企业实测；NDVI 仅用于区域筛查，不能定位组串",
        "arrays": stats,
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if overview:
        try:
            _write_overview(px0, py0, px1, py1, bands, site)
        except Exception as exc:
            # 概览图是附属产物，失败不阻塞统计缓存，但要可见以便修复
            print(f"概览图生成失败：{exc!r}", file=sys.stderr)
    if cache:
        save_cache(result)
    return result


def _write_overview(px0, py0, px1, py1, bands, site):
    """5 公里级真彩概览（红/绿 20m 重采样），无绿波段时用红/近红伪彩。"""
    scl, red, nir = bands["scl"], bands["red"], bands["nir"]
    # SCL 窗口已是 20m 网格，直接按其行列组织图像
    h = len(scl["rows"])
    w = min((len(scl["rows"][0]) if h else 0), 400)
    if not h or not w:
        return
    ratio = max(1, round(scl["scale"] / red["scale"]))
    rgb = bytearray()
    for j in range(h):
        rgb.append(0)  # PNG filter byte 占位，稍后重组
        rgb.pop()
    rows_png = []
    for j in range(h):
        row = bytearray()
        for i in range(w):
            jr, ir = min(j * ratio, len(red["rows"]) - 1), min(i * ratio, len(red["rows"][jr]) - 1)
            r = (red["rows"][jr][ir] or 0) / 65535.0
            nv = (nir["rows"][jr][ir] or 0) / 65535.0
            cls = scl["rows"][j][i]
            if cls not in VALID_SCL:
                row += bytes((200, 200, 200))
            else:
                # 伪彩：植被越旺越绿，裸地偏黄
                g = int(max(0.0, min(1.0, nv * 1.6)) * 255)
                row += bytes((int(r * 255 * 1.2), g, int((1 - max(r, nv)) * 120)))
        rows_png.append(bytes(row))
    OVERVIEW_FILE.parent.mkdir(parents=True, exist_ok=True)
    OVERVIEW_FILE.write_bytes(_encode_png(w, h, rows_png))


def _encode_png(width, height, rows):
    """最小 PNG 写出器（8bit RGB，zlib 压缩）。"""
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    raw = b"".join(b"\x00" + r for r in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
