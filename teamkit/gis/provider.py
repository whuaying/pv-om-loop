"""C 组。小范围近似仅用于生成示意图，不可用于测绘、导航。"""
from math import cos, radians


def build(site):
    lon, lat = site["originLonLat"]
    features = []
    for a in site["arrays"]:
        x, y, _ = a["center"]
        w, h = a["sizeM"]
        ring = [[lon+(x+i*w/2)/(111320*cos(radians(lat))), lat+(y+j*h/2)/111320]
                for i,j in ((-1,-1),(1,-1),(1,1),(-1,1),(-1,-1))]
        features.append(dict(type="Feature", geometry=dict(type="Polygon", coordinates=[ring]),
                             properties=dict(arrayId=a["id"], validFraction=0.9,
                                             ndvi=0.16 if a["id"]=="A06" else 0.09,
                                             review=a["id"]=="A06")))
    return dict(source="mock", observedAt="2026-12-12T03:00:00Z", revision="G1",
                geoJson=dict(type="FeatureCollection", features=features))
