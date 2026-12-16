"""Load GeoJSON and KML into unprojected feature collections (stdlib only)."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def load_geojson(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if data.get("type") == "FeatureCollection":
        return data
    if data.get("type") == "Feature":
        return {"type": "FeatureCollection", "features": [data]}
    raise ValueError("expected GeoJSON Feature or FeatureCollection")


def load_kml(path: str | Path) -> dict[str, Any]:
    root = ET.parse(path).getroot()
    features = []
    for index, placemark in enumerate(root.iter()):
        if placemark.tag.rsplit("}", 1)[-1] != "Placemark":
            continue
        name = next((e.text for e in placemark.iter() if e.tag.rsplit("}", 1)[-1] == "name" and e.text), f"KML-{index+1}")
        geometries = []
        for element in placemark.iter():
            kind = element.tag.rsplit("}", 1)[-1]
            if kind == "Polygon":
                rings = []
                for coords in element.iter():
                    if coords.tag.rsplit("}", 1)[-1] == "coordinates" and coords.text:
                        rings.append([[float(v) for v in pair.split(",")[:2]] for pair in coords.text.split()])
                if rings:
                    geometries.append({"type": "Polygon", "coordinates": rings})
            elif kind == "Point":
                coords = next((e.text for e in element.iter() if e.tag.rsplit("}", 1)[-1] == "coordinates" and e.text), None)
                if coords:
                    geometries.append({"type": "Point", "coordinates": [float(v) for v in coords.split(",")[:2]]})
        if len(geometries) == 1:
            geom = geometries[0]
        elif geometries:
            geom = {"type": "GeometryCollection", "geometries": geometries}
        else:
            continue
        features.append({"type": "Feature", "id": name, "properties": {"name": name}, "geometry": geom})
    return {"type": "FeatureCollection", "features": features, "coordinate_system": "WGS84_lon_lat"}


def load_vector(path: str | Path) -> dict[str, Any]:
    suffix = Path(path).suffix.lower()
    if suffix in (".json", ".geojson"):
        return load_geojson(path)
    if suffix == ".kml":
        return load_kml(path)
    if suffix == ".kmz":
        raise ValueError("KMZ requires explicit archive extraction before loading")
    raise ValueError(f"unsupported vector format: {suffix}")
