"""Explicit coordinate conversions; no guessed CRS or vertical datum."""
from __future__ import annotations

import math


def pixel_to_local_enu(point_px, origin_px, metres_per_pixel: float, *, y_axis: str = "down"):
    """Map image pixel coordinates to synthetic local ENU using declared scale."""
    if not math.isfinite(metres_per_pixel) or metres_per_pixel <= 0:
        raise ValueError("metres_per_pixel must be finite and positive")
    dx = (float(point_px[0]) - float(origin_px[0])) * metres_per_pixel
    dy = (float(point_px[1]) - float(origin_px[1])) * metres_per_pixel
    if y_axis == "down":
        dy = -dy
    elif y_axis != "up":
        raise ValueError("y_axis must be 'up' or 'down'")
    return [dx, dy]


def wgs84_to_local_enu(lon_lat, origin_lon_lat, *, vertical_datum: str):
    if not vertical_datum or vertical_datum == "unknown":
        raise ValueError("a declared vertical datum is required")
    try:
        from pyproj import Transformer
    except ImportError as exc:
        raise RuntimeError("WGS84 conversion requires optional dependency pyproj") from exc
    lon, lat = map(float, lon_lat)
    lon0, lat0 = map(float, origin_lon_lat)
    pipeline=("+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=rad "
              "+step +proj=cart +ellps=WGS84 "
              f"+step +proj=topocentric +ellps=WGS84 +lon_0={lon0} +lat_0={lat0} +h_0=0")
    local = Transformer.from_pipeline(pipeline)
    x,y,_=local.transform(lon,lat,0)
    return [x,y]
