"""Build planner-compatible reference environments from explicit source geometry."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path

from ..core import _area, _validate_scenario, generate_scenario
from .coordinate_transform import pixel_to_local_enu


def _closed(ring):
    pts=[list(map(float,p[:2])) for p in ring]
    if len(pts)>1 and pts[0]==pts[-1]: pts.pop()
    if len(pts)<3: raise ValueError("polygon ring needs at least three vertices")
    return pts+[pts[0]]


def build_image_reference_environment(array_polygons_px, *, image_size_px, metres_per_pixel: float,
                                      pixel_origin=None, config=None, station_id="KUBUQI-REFERENCE",
                                      holes_as_no_fly=True):
    """Create a planner-ready synthetic-scale reference from pixel polygons.

    Polygon input shape: {"outer": [[x,y],...], "holes": [[[x,y],...],...]}.
    The scale and local origin are assumptions. No WGS84 or actual terrain is inferred.
    """
    if not array_polygons_px: raise ValueError("at least one array polygon is required")
    width_px,height_px=map(int,image_size_px)
    if width_px<=0 or height_px<=0: raise ValueError("image_size_px must be positive")
    if pixel_origin is None: pixel_origin=(0,height_px)
    width=max(1.0,width_px*metres_per_pixel); height=max(1.0,height_px*metres_per_pixel)
    c={"seed":42,"terrain_type":"dunes","width_m":width,"height_m":height,"resolution_m":max(1.0,metres_per_pixel*5),
       "array_rows":1,"array_cols":1,"asset_width_m":min(width*.5,50),"asset_height_m":min(height*.5,30)}
    c.update(config or {})
    c["width_m"],c["height_m"]=width,height
    scenario=generate_scenario(c)
    assets=[]; zones=[]
    for i,item in enumerate(array_polygons_px,1):
        outer=_closed([pixel_to_local_enu(p,pixel_origin,metres_per_pixel) for p in item["outer"]])
        aid=str(item.get("asset_id",f"IMG-ARRAY-{i:04d}"))
        interior_rings=[]
        for j,hole in enumerate(item.get("holes",[]),1):
            hr=_closed([pixel_to_local_enu(p,pixel_origin,metres_per_pixel) for p in hole])
            interior_rings.append(hr)
            if holes_as_no_fly:
                zones.append({"zone_id":f"{aid}-HOLE-{j:02d}","type":"polygon","polygon_xy_m":hr,
                              "data_source":"image_reference_synthetic","reason":"image polygon interior hole proxy"})
        assets.append({"asset_id":aid,"polygon_xy_m":outer,"interior_rings_xy_m":interior_rings,
                       "capacity_kw":float(item.get("capacity_kw",0)),
                       "asset_ids":list(item.get("asset_ids",[])),"data_source":"image_reference_synthetic"})
    scenario["assets"]=assets
    scenario["tasks"]=[{"task_id":f"TASK-{a['asset_id']}","asset_ids":[a["asset_id"]],"type":"routine_coverage",
                         "priority":50,"release_time_s":0,"deadline_s":86400,"sensor":"rgb","service_s":0,
                         "completion_condition":"coverage_proxy"} for a in assets]
    scenario["no_fly_zones"].extend(zones)
    scenario["scenario_id"]=str(c.get("scenario_id","KUBUQI-IMAGE-REFERENCE"))
    scenario["station_id"]=station_id
    scenario["environment_id"]=scenario["scenario_id"]
    scenario["data_source"]="image_reference_synthetic"
    scenario.setdefault("roads",[])
    scenario["reference_metadata"]={"image_size_px":[width_px,height_px],"pixel_origin":list(pixel_origin),
                                    "metres_per_pixel_assumption":metres_per_pixel,"georeferenced":False,
                                    "terrain_source":"synthetic","warning":"No precise WGS84 coordinates, site scale, or real terrain inferred."}
    scenario["assumptions"]["reference_metres_per_pixel_assumption"]=metres_per_pixel
    _validate_scenario(scenario)
    return scenario


def build_from_segmentation(image_path, *, metres_per_pixel: float, pixel_origin=None, config=None):
    from .image_segmentation import segment_dark_pv
    result=segment_dark_pv(image_path)
    return build_image_reference_environment(result["polygons_px"],image_size_px=(result["image_shape"][1],result["image_shape"][0]),
                                             metres_per_pixel=metres_per_pixel,pixel_origin=pixel_origin,config=config),result


def write_reference_outputs(scenario, segmentation, output_dir):
    """Write required JSON and optional preview PNGs when Pillow is present."""
    out=Path(output_dir); out.mkdir(parents=True,exist_ok=True)
    (out/"array_polygons.json").write_text(json.dumps({"data_source":scenario["data_source"],"assets":scenario["assets"]},ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"terrain_metadata.json").write_text(json.dumps({"terrain":scenario["terrain"],"reference_metadata":scenario["reference_metadata"]},ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"environment.json").write_text(json.dumps(scenario,ensure_ascii=False,indent=2),encoding="utf-8")
    if segmentation is not None:
        try:
            from PIL import Image
            Image.fromarray(segmentation["mask"]).save(out/"segmentation_mask.png")
            Image.fromarray(segmentation["mask"]).convert("RGB").save(out/"segmentation_overlay.png")
        except ImportError: pass
    return out
