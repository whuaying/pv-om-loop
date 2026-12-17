"""C 组。主站离线处理后有真实 NDVI 缓存则用卫星结果，否则保留样例（数据不可用时退回）。"""
from __future__ import annotations
from json import loads as _json_loads
from math import cos, radians
from pathlib import Path

_CACHE = Path(__file__).resolve().parents[2] / "data" / "remote" / "ndvi-latest.json"


def _load_cache(site):
    try:
        data = _json_loads(_CACHE.read_text(encoding="utf-8"))
        from datetime import datetime, timezone
        age = (datetime.now(timezone.utc)-datetime.fromisoformat(data["datetime"].replace('Z','+00:00'))).total_seconds()
        if not (0 <= age <= 30*86400 and site.get('siteId') and data.get('siteId')==site['siteId']
                and data.get('assetMappingVerified') is True):
            return None
        lon,lat=site["originLonLat"]
        west,south,east,north=data["bbox"]
        if not west<=lon<=east or not south<=lat<=north:
            return None
        if data.get("source") == "satellite" and isinstance(data.get("arrays"), list):
            return data
    except Exception:
        pass
    return None


def build(site):
    lon, lat = site["originLonLat"]
    cache = _load_cache(site)
    stats = {a["arrayId"]: a for a in (cache or {}).get("arrays", [])}
    features = []
    for a in site["arrays"]:
        x, y, _ = a["center"]
        w, h = a["sizeM"]
        ring = [[lon+(x+i*w/2)/(111320*cos(radians(lat))), lat+(y+j*h/2)/111320]
                for i,j in ((-1,-1),(1,-1),(1,1),(-1,1),(-1,-1))]
        if stats:
            s = stats.get(a["id"], {})
            props = dict(arrayId=a["id"], validFraction=s.get("validFraction", 0.0),
                         ndvi=s.get("ndvi"), review=bool(s.get("review")))
            if s.get("reason"):
                props["reason"] = s["reason"]
        else:
            props = dict(arrayId=a["id"], validFraction=0.9,
                         ndvi=0.16 if a["id"]=="A06" else 0.09,
                         review=a["id"]=="A06")
        features.append(dict(type="Feature", geometry=dict(type="Polygon", coordinates=[ring]),
                             properties=props))
    if cache:
        return dict(source="satellite", observedAt=cache["datetime"], revision=cache.get("processingVersion", "sat"),
                    sceneId=cache.get("sceneId"), cloudCover=cache.get("cloudCover"),
                    attribution=cache.get("attribution"),
                    geoJson=dict(type="FeatureCollection", features=features))
    return dict(source="mock", observedAt="2026-12-12T03:00:00Z", revision="G1",
                geoJson=dict(type="FeatureCollection", features=features))
