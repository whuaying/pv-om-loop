"""V4.9 read-only presentation snapshot. No generated positions for unmapped assets."""
from datetime import datetime, timezone
import weather
import air_quality
import cn_services
import remote_sensing
import cdse

SCENE = "007"
REFERENCE = (40.656908, 107.677878)


def recent(value, seconds=7200):
    ts = weather.parse_utc(value)
    return bool(ts and -300 <= (datetime.now(timezone.utc) - ts).total_seconds() <= seconds)


def snapshot(refresh=False):
    site = weather.site()
    # Network is explicit. Nothing is fetched by the 3D animation loop.
    if refresh and weather.ec_status()["mode"]=="ec":
        weather.kick_ec()
    aq = air_quality.latest(allow_fetch=refresh, force=refresh)
    cn = cn_services.summary(allow_fetch=refresh, force=refresh)
    remote = remote_sensing.load_cache() or {}
    q = cn["providers"]["qweather"]
    met = weather.current()
    op = weather.operational()
    lat, lon = site
    match = (abs(lat-REFERENCE[0]) < .001 and abs(lon-REFERENCE[1]) < .001
             and site == weather.site())
    q_ok = bool(match and q["source"] == "qweather" and q["status"] == "ok"
                and not q["stale"] and recent(q.get("obsTime")) and cn.get("requestedSite") == list(site))
    air_ok = bool(match and aq["source"] == "open-meteo-air-quality"
                  and aq["status"] == "ok" and not aq["stale"]
                  and (aq["lat"], aq["lon"]) == site and recent(aq["current"].get("ts"), 10800))
    ec_ok = bool(match and met["source"] == "ec" and met["status"] == "ok"
                 and recent(met.get("tsUtc"), 3600))
    advisory = "待核" if not match or met.get("status") == "fallback" or (met.get("source")=="ec" and not ec_ok) else (
        "暂缓" if op["flight"]["hold"] else "待现场确认")
    air_hours = []
    if air_ok:
        start = weather.parse_utc(aq["current"]["ts"]).replace(minute=0, second=0, microsecond=0)
        for hour in aq["hourly"]:
            stamp = weather.parse_utc(hour.get("ts"))
            if stamp and 0 <= (stamp-start).total_seconds() < 86400:
                air_hours.append(hour)
    return dict(schema=1, sceneId=SCENE, siteMatch=match, requestedSite=site,
                asOf=weather.fmt_z(datetime.now(timezone.utc)), current=met if match else None,
                observed={k:q.get(k) for k in ("obsTime","temperatureC","condition","windDir",
                          "windSpeedMs","visibilityKm","humidityPct","precipMm")} if q_ok else None,
                air=aq["current"] if air_ok else None, airHours=air_hours[:24],
                source="EC 格点" if ec_ok else ("回退模拟" if met.get("status")=="fallback" else
                       "历史回放" if met.get("source") == "ec" else "模拟气象"),
                ec=weather.ec_status()["usable"] and ec_ok, advisory=advisory,
                limits=op["limits"], reasons=op["flight"]["reasons"] if match else [],
                windows=op["windows24"] if match and advisory!="待核" else [],
                remote={k:remote.get(k) for k in ("sceneId","datetime","cloudCover","siteMatch","overlayReason")},
                services={**{k:v["status"] for k,v in cn["providers"].items()},
                          "air":aq["status"],"cdse":cdse.summary(check=False).get("status","未核验")},
                reference="007 遥感估算中心，未测绘。气象仅作区域参考，不向飞控下发。")

