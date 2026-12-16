"""Polygon simplification and validity helpers with optional Shapely."""
from __future__ import annotations

import math


def _distance_to_line(p,a,b):
    dx,dy=b[0]-a[0],b[1]-a[1]
    if dx==dy==0: return math.hypot(p[0]-a[0],p[1]-a[1])
    t=max(0,min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy)))
    return math.hypot(p[0]-(a[0]+t*dx),p[1]-(a[1]+t*dy))


def simplify_ring(ring, tolerance: float):
    if tolerance < 0: raise ValueError("tolerance must be non-negative")
    pts=[tuple(p[:2]) for p in ring]
    if len(pts)>1 and pts[0]==pts[-1]: pts=pts[:-1]
    if tolerance==0 or len(pts)<=3: return [list(p) for p in pts+[pts[0]]]
    # Closed-ring Douglas-Peucker anchored at farthest pair for stable results.
    i=0; j=max(range(1,len(pts)),key=lambda k:math.hypot(pts[k][0]-pts[i][0],pts[k][1]-pts[i][1]))
    def dp(seq):
        if len(seq)<=2:return seq
        k=max(range(1,len(seq)-1),key=lambda n:_distance_to_line(seq[n],seq[0],seq[-1]))
        if _distance_to_line(seq[k],seq[0],seq[-1])<=tolerance:return [seq[0],seq[-1]]
        return dp(seq[:k+1])[:-1]+dp(seq[k:])
    result=dp(pts[i:j+1])+dp(pts[j:]+pts[:i+1])[1:]
    if len(result)<3: result=pts
    return [list(p) for p in result+[result[0]]]


def validate_polygon(rings):
    try:
        from shapely.geometry import Polygon
    except ImportError:
        # Core planner performs finite-coordinate, area and self-intersection checks.
        return None
    poly=Polygon(rings[0],rings[1:])
    return {"valid":poly.is_valid,"area_m2":poly.area,"reason":None if poly.is_valid else "invalid topology"}


def repair_polygon(rings):
    """Return valid Polygon/MultiPolygon rings; preserve interior rings where possible."""
    try:
        from shapely.geometry import Polygon,MultiPolygon
        from shapely import make_valid
    except ImportError as exc:
        raise RuntimeError("topology repair requires optional dependency shapely") from exc
    geom=Polygon(rings[0],rings[1:])
    if not geom.is_valid: geom=make_valid(geom)
    polygons=list(geom.geoms) if isinstance(geom,MultiPolygon) else [geom]
    result=[]
    for poly in polygons:
        if poly.geom_type!="Polygon" or poly.is_empty: continue
        result.append({"outer":[list(p) for p in poly.exterior.coords],
                       "holes":[[list(p) for p in ring.coords] for ring in poly.interiors],
                       "area_m2":poly.area,"valid":poly.is_valid})
    if not result: raise ValueError("geometry repair produced no polygonal area")
    return result
